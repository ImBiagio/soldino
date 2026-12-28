"""Il widget Android dei budget (ADR 0031).

Il telefono non ha la sessione dell'app: si collega con un codice usa e getta
creato dall'Account e riceve un token suo, che apre solo questi endpoint. Si
revoca dall'Account senza toccare il resto.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.money import money_str
from apps.core.permissions import WRITE_ROLES
from apps.trackers.models import Membership

from .models import Budget, QuickSpend, WidgetDevice
from .serializers import QuickSpendSerializer
from .services.status import budgets_status
from .views import add_spend

CODE_SECONDS = 10 * 60
CODE_LENGTH = 8
# Senza 0/O e 1/I/L: il codice si puo' anche ricopiare a mano.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _code_key(code: str) -> str:
    return f"widget-code:{hash_token(code)}"


class WidgetAuthentication(BaseAuthentication):
    keyword = "Widget"

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if len(parts) != 2 or parts[0].decode("latin1") != self.keyword:
            return None
        device = (
            WidgetDevice.objects.select_related("user")
            .filter(token_hash=hash_token(parts[1].decode("latin1")), user__is_active=True)
            .first()
        )
        if device is None:
            raise AuthenticationFailed(_("Widget scollegato."))
        now = timezone.now()
        if device.last_used_at is None or now - device.last_used_at > timedelta(hours=1):
            WidgetDevice.objects.filter(pk=device.pk).update(last_used_at=now)
        return device.user, device

    def authenticate_header(self, request):
        return self.keyword


class DeviceSerializer(serializers.ModelSerializer):
    class Meta:
        model = WidgetDevice
        fields = ["id", "name", "created_at", "last_used_at"]


class WidgetDevicesView(APIView):
    """I telefoni collegati e il codice per collegarne uno (dall'app, con la sessione)."""

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: DeviceSerializer(many=True)})
    def get(self, request):
        return Response(DeviceSerializer(request.user.widget_devices.all(), many=True).data)

    @extend_schema(request=None, responses={201: dict})
    def post(self, request):
        code = "".join(secrets.choice(ALPHABET) for _i in range(CODE_LENGTH))
        cache.set(_code_key(code), str(request.user.pk), CODE_SECONDS)
        return Response(
            {"code": code, "expires_in": CODE_SECONDS}, status=status.HTTP_201_CREATED
        )


class WidgetDeviceView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        request.user.widget_devices.filter(pk=pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class LinkSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=20)
    name = serializers.CharField(max_length=80, required=False, allow_blank=True)


class WidgetLinkView(APIView):
    """Dal telefono: il codice diventa un token, una volta sola."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_scope = "auth"

    @extend_schema(request=LinkSerializer, responses={201: dict})
    def post(self, request):
        payload = LinkSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        code = payload.validated_data["code"].strip().upper().replace("-", "").replace(" ", "")
        user_id = cache.get(_code_key(code))
        # ``delete`` dice se c'era: due richieste insieme, una sola passa.
        if user_id is None or not cache.delete(_code_key(code)):
            raise ValidationError({"code": [_("Codice non valido o scaduto.")]})
        token = secrets.token_urlsafe(32)
        WidgetDevice.objects.create(
            user_id=user_id,
            name=payload.validated_data.get("name") or "Android",
            token_hash=hash_token(token),
        )
        return Response({"token": token}, status=status.HTTP_201_CREATED)


def _memberships(user):
    return (
        Membership.objects.filter(
            user=user,
            status=Membership.Status.ACTIVE,
            tracker__archived_at__isnull=True,
            tracker__deleted_at__isnull=True,
        )
        .select_related("tracker")
        .order_by("tracker__name")
    )


class WidgetView(APIView):
    authentication_classes = [WidgetAuthentication]
    permission_classes = [IsAuthenticated]


class WidgetBudgetsView(WidgetView):
    @extend_schema(responses={200: dict})
    def get(self, request):
        """I budget del mese di tutti i tracker: quelli comuni e i propri."""
        today = timezone.localdate()
        rows = []
        with translation.override(request.user.language):
            for membership in _memberships(request.user):
                tracker = membership.tracker
                for item in budgets_status(tracker, today):
                    budget = item.budget
                    if budget.user_id not in (None, request.user.pk):
                        continue
                    rows.append(
                        {
                            "id": str(budget.pk),
                            "tracker": str(tracker.pk),
                            "tracker_name": tracker.name,
                            "name": budget.category.localized_name(),
                            # Conta solo la quota di chi guarda: due budget della
                            # stessa categoria si devono distinguere.
                            "personal": budget.user_id is not None,
                            "color": budget.category.color,
                            "currency": tracker.currency,
                            "limit": money_str(budget.amount),
                            "spent": money_str(item.spent),
                            "quick_amounts": budget.quick_amounts,
                            "can_spend": membership.role in WRITE_ROLES,
                        }
                    )
        return Response({"month": f"{today:%Y-%m}", "budgets": rows})


class WidgetSpendSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    budget = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    spent_at = serializers.DateTimeField()


class WidgetSpendsView(WidgetView):
    @extend_schema(request=WidgetSpendSerializer, responses={201: QuickSpendSerializer})
    def post(self, request):
        payload = WidgetSpendSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        trackers = [
            m.tracker_id for m in _memberships(request.user) if m.role in WRITE_ROLES
        ]
        budget = Budget.objects.filter(
            pk=payload.validated_data["budget"], tracker_id__in=trackers
        ).first()
        if budget is None:
            return Response(
                {"detail": _("Budget non trovato.")}, status=status.HTTP_404_NOT_FOUND
            )
        spend, created = add_spend(budget, request.user, request.data)
        return Response(
            QuickSpendSerializer(spend).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class WidgetSpendView(WidgetView):
    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        for spend in QuickSpend.objects.filter(pk=pk, user=request.user):
            spend.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
