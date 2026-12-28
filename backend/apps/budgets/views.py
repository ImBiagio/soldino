from __future__ import annotations

from datetime import date

from django.db import IntegrityError
from django.db import transaction as db_transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.permissions import IsTrackerMember
from apps.core.scoping import TrackerScopedMixin

from .models import Budget, BudgetAlert, QuickSpend
from .serializers import BudgetSerializer, QuickSpendSerializer, status_dict
from .services.status import budgets_status


def parse_month(raw: str | None) -> date:
    """``YYYY-MM``; senza, il mese in corso."""
    if not raw:
        return timezone.localdate().replace(day=1)
    try:
        return date.fromisoformat(f"{raw}-01")
    except ValueError as exc:
        raise ValidationError({"month": [_("Mese non valido.")]}) from exc


def add_spend(budget: Budget, user, data) -> tuple[QuickSpend, bool]:
    """Segna una spesa al volo; dice se e' nuova o un invio ripetuto."""
    if budget.user_id and budget.user_id != user.pk:
        raise PermissionDenied(_("E' il budget di un'altra persona."))
    serializer = QuickSpendSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    values = dict(serializer.validated_data)
    pk = values.pop("id", None)
    if pk is None:
        return QuickSpend.objects.create(budget=budget, user=user, **values), True
    try:
        with db_transaction.atomic():
            spend, created = QuickSpend.all_objects.get_or_create(
                pk=pk, defaults={"budget": budget, "user": user, **values}
            )
    except IntegrityError:
        spend, created = QuickSpend.all_objects.get(pk=pk), False
    if spend.user_id != user.pk or spend.budget_id != budget.pk:
        raise ValidationError({"id": [_("Identificativo gia' usato.")]})
    return spend, created


class BudgetViewSet(TrackerScopedMixin, viewsets.ModelViewSet):
    serializer_class = BudgetSerializer
    permission_classes = [IsAuthenticated, IsTrackerMember]
    queryset = Budget.objects.select_related("category", "user")
    pagination_class = None

    @extend_schema(parameters=[OpenApiParameter("month", str, description="YYYY-MM")])
    def list(self, request, *args, **kwargs):
        """Ogni budget con speso e rimasto nel mese (di default quello in corso)."""
        month = parse_month(request.query_params.get("month"))
        context = self.get_serializer_context()
        return Response(
            {
                "month": f"{month:%Y-%m}",
                "budgets": [
                    status_dict(s, context) for s in budgets_status(self.get_tracker(), month)
                ],
            }
        )

    def perform_create(self, serializer):
        serializer.save(tracker=self.get_tracker())

    def perform_update(self, serializer):
        before = serializer.instance.amount
        budget = serializer.save()
        if budget.amount != before:
            # Un limite nuovo ha le sue soglie: gli avvisi ripartono.
            BudgetAlert.objects.filter(budget=budget).delete()

    @extend_schema(request=QuickSpendSerializer, responses={201: QuickSpendSerializer})
    @action(detail=True, methods=["post"])
    def spends(self, request, tracker_pk=None, pk=None):
        """Spesa al volo: abbassa il contatore senza creare un movimento."""
        spend, created = add_spend(self.get_object(), request.user, request.data)
        return Response(
            QuickSpendSerializer(spend).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @extend_schema(responses={204: None})
    @action(detail=True, methods=["delete"])
    def delete_spend(self, request, tracker_pk=None, pk=None, spend_pk=None):
        """Annulla una propria spesa al volo."""
        spend = QuickSpend.objects.filter(
            budget=self.get_object(), user=request.user, pk=spend_pk
        ).first()
        if spend is None:
            return Response(
                {"detail": _("Spesa al volo non trovata.")}, status=status.HTTP_404_NOT_FOUND
            )
        spend.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
