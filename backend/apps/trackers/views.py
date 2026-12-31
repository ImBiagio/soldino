from __future__ import annotations

from django.db import transaction as db_transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.methods import normalize_email
from apps.core.money import money_str
from apps.core.permissions import IsTrackerMember, IsTrackerOwner
from apps.core.scoping import TrackerScopedMixin, get_membership
from apps.transactions.services.debts import compute_balances, suggested_transfers
from apps.transactions.services.reports import (
    balance_history,
    forecast,
    reconcile,
    summary,
)
from apps.users.serializers import UserBriefSerializer

from .duplicate import duplicate_tracker
from .invites import (
    invite_url,
    join_url,
    new_join_code,
    read_invite_token,
    send_invite_email,
)
from .methods import active_memberships
from .models import Category, Membership, Tracker
from .places import enter, free_places, lock_tracker, remove_place
from .serializers import (
    BalanceHistoryQuerySerializer,
    CategorySerializer,
    EnterSerializer,
    ForecastQuerySerializer,
    InviteLinkSerializer,
    InviteSerializer,
    JoinLinkSerializer,
    JoinPreviewSerializer,
    MembershipSerializer,
    PlaceSerializer,
    SummaryQuerySerializer,
    TrackerDuplicateSerializer,
    TrackerSerializer,
)


class TrackerViewSet(TrackerScopedMixin, viewsets.ModelViewSet):
    """Isolamento: ``tracker_lookup=""`` perche' il modello *e'* il tracker."""

    serializer_class = TrackerSerializer
    permission_classes = [IsAuthenticated]
    tracker_lookup = ""
    queryset = Tracker.objects.select_related("owner").prefetch_related(
        "memberships__user"
    )

    def _require_owner(self, tracker, message: str) -> None:
        membership = get_membership(self.request.user, tracker.pk)
        if not membership or membership.role != Membership.Role.OWNER:
            self.permission_denied(self.request, message=message)

    def perform_update(self, serializer):
        # Nome, valuta e impostazioni valgono per tutti i membri: li decide il proprietario.
        self._require_owner(
            serializer.instance, _("Solo il proprietario puo' modificare il tracker.")
        )
        serializer.save()

    @db_transaction.atomic
    def perform_destroy(self, instance):
        """Eliminazione vera (soft delete con audit), non piu' un'archiviazione.

        Le membership vanno giu' insieme al tracker: le rotte annidate
        controllano l'appartenenza, e con le membership vive i movimenti di un
        tracker eliminato resterebbero leggibili.
        """
        self._require_owner(instance, _("Solo il proprietario puo' eliminare il tracker."))
        instance.memberships.all().delete()
        instance.delete()

    @extend_schema(request=None, responses={200: TrackerSerializer})
    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        """Archiviato: resta consultabile, finisce in fondo alla lista."""
        tracker = self.get_object()
        self._require_owner(tracker, _("Solo il proprietario puo' archiviare il tracker."))
        tracker.archived_at = timezone.now()
        tracker.save(update_fields=["archived_at", "updated_at"])
        return Response(self.get_serializer(tracker).data)

    @extend_schema(request=None, responses={200: TrackerSerializer})
    @action(detail=True, methods=["post"])
    def unarchive(self, request, pk=None):
        tracker = self.get_object()
        self._require_owner(tracker, _("Solo il proprietario puo' ripristinare il tracker."))
        tracker.archived_at = None
        tracker.save(update_fields=["archived_at", "updated_at"])
        return Response(self.get_serializer(tracker).data)

    @extend_schema(request=TrackerDuplicateSerializer, responses={201: TrackerSerializer})
    @action(detail=True, methods=["post"])
    def duplicate(self, request, pk=None):
        """Copia categorie, impostazioni e a scelta membri, conti e ricorrenze."""
        source = self.get_object()
        # Porta con se' le altre persone: lo decide chi il tracker l'ha creato.
        self._require_owner(source, _("Solo il proprietario puo' duplicare il tracker."))
        serializer = TrackerDuplicateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        copy = duplicate_tracker(source, owner=request.user, **serializer.validated_data)
        copy = self.get_queryset().get(pk=copy.pk)
        return Response(self.get_serializer(copy).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=InviteSerializer, responses={201: MembershipSerializer})
    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated, IsTrackerOwner])
    def invite(self, request, pk=None):
        tracker = self.get_object()
        # Le rotte sono scritte a mano (urls.py), non da un router: il
        # ``permission_classes`` di @action non si applica, il controllo e' qui.
        self._require_owner(tracker, _("Solo il proprietario invita."))
        serializer = InviteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = normalize_email(serializer.validated_data["email"])

        from django.contrib.auth import get_user_model

        user = get_user_model().objects.filter(email=email).first()

        existing = Membership.objects.filter(tracker=tracker).filter(
            models_q(user=user, invited_email=email)
        ).first()
        if existing and existing.status != Membership.Status.REVOKED:
            return Response(
                {"detail": _("Questa persona e' gia' invitata o gia' membro.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        membership = Membership.objects.create(
            tracker=tracker,
            user=user,
            invited_email=email,
            role=serializer.validated_data["role"],
            default_share_pct=serializer.validated_data["default_share_pct"],
            status=Membership.Status.PENDING,
        )
        url = send_invite_email(membership, request.user.display_name or request.user.email)
        # Il link si puo' girare anche a mano (WhatsApp, messaggi): vale solo per
        # l'email invitata, quindi non apre il tracker a chi lo intercetta.
        payload = {**MembershipSerializer(membership).data, "invite_url": url}
        return Response(payload, status=status.HTTP_201_CREATED)

    @extend_schema(methods=["GET", "DELETE"], request=None, responses={200: JoinLinkSerializer})
    @extend_schema(
        methods=["POST", "PATCH"], request=JoinLinkSerializer,
        responses={200: JoinLinkSerializer},
    )
    @action(
        detail=True,
        methods=["get", "post", "patch", "delete"],
        permission_classes=[IsAuthenticated, IsTrackerOwner],
    )
    def join_link(self, request, pk=None):
        """Link pubblico per entrare (ADR 0024). POST lo crea o lo rigenera
        (il vecchio smette di funzionare), PATCH cambia solo il ruolo, DELETE
        lo spegne."""
        tracker = self.get_object()
        self._require_owner(tracker, _("Solo il proprietario gestisce il link per entrare."))
        if request.method in ("POST", "PATCH"):
            serializer = JoinLinkSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            tracker.join_role = serializer.validated_data["role"]
            if request.method == "POST" or not tracker.join_code:
                tracker.join_code = new_join_code()
            tracker.save(update_fields=["join_code", "join_role", "updated_at"])
        elif request.method == "DELETE":
            tracker.join_code = None
            tracker.save(update_fields=["join_code", "updated_at"])
        return Response({"url": join_url(tracker), "role": tracker.join_role})

    @action(detail=True, methods=["get"], permission_classes=[IsAuthenticated, IsTrackerMember])
    def balances(self, request, pk=None):
        tracker = self.get_object()
        memberships = list(active_memberships(tracker).select_related("user"))
        by_id = {str(m.user_id): m for m in memberships}
        balances = compute_balances(tracker.pk, by_id.keys())
        transfers = suggested_transfers(tracker, balances)
        return Response(
            {
                "simplified": tracker.simplify_debts,
                "balances": [
                    {
                        "user": {
                            "id": b.user_id,
                            "display_name": by_id[b.user_id].display_name,
                            "email": UserBriefSerializer(by_id[b.user_id].user).data["email"],
                        },
                        "paid": money_str(b.paid),
                        "owed": money_str(b.owed),
                        "settlements_sent": money_str(b.settlements_sent),
                        "settlements_received": money_str(b.settlements_received),
                        "net": money_str(b.net),
                    }
                    for b in balances
                ],
                "suggested_transfers": [
                    {
                        "from_user": {
                            "id": t.from_user_id,
                            "display_name": by_id[t.from_user_id].display_name,
                        },
                        "to_user": {
                            "id": t.to_user_id,
                            "display_name": by_id[t.to_user_id].display_name,
                        },
                        "amount": money_str(t.amount),
                    }
                    for t in transfers
                ],
            }
        )

    @extend_schema(parameters=[SummaryQuerySerializer])
    @action(detail=True, methods=["get"], permission_classes=[IsAuthenticated, IsTrackerMember])
    def summary(self, request, pk=None):
        tracker = self.get_object()

        params = SummaryQuerySerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        return Response(summary(tracker.pk, **params.validated_data))

    @extend_schema(parameters=[BalanceHistoryQuerySerializer])
    @action(detail=True, methods=["get"], permission_classes=[IsAuthenticated, IsTrackerMember])
    def balance_history(self, request, pk=None):
        tracker = self.get_object()
        params = BalanceHistoryQuerySerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        return Response(balance_history(tracker.pk, **params.validated_data))

    @extend_schema(parameters=[ForecastQuerySerializer])
    @action(detail=True, methods=["get"], permission_classes=[IsAuthenticated, IsTrackerMember])
    def forecast(self, request, pk=None):
        tracker = self.get_object()
        params = ForecastQuerySerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        return Response(forecast(tracker.pk, today=timezone.localdate(), **params.validated_data))

    @action(detail=True, methods=["get"], permission_classes=[IsAuthenticated, IsTrackerMember])
    def reconciliation(self, request, pk=None):
        from apps.accounts.models import ReconciliationClosing

        tracker = self.get_object()
        total, people = reconcile(tracker.pk)
        # L'ultima chiusura di ognuno (ordinate dalla piu' recente): lo scarto di allora.
        closings: dict = {}
        for closing in ReconciliationClosing.objects.filter(tracker=tracker):
            closings.setdefault(closing.user_id, closing)
        return Response(
            {
                **total.as_dict(),
                "people": [
                    {
                        "user": UserBriefSerializer(membership.user).data,
                        "opening_date": membership.opening_date,
                        **result.as_dict(),
                        "last_closing": (
                            {"date": closing.date, "delta": money_str(closing.delta)}
                            if (closing := closings.get(membership.user_id))
                            else None
                        ),
                    }
                    for membership, result in people
                ],
            }
        )


def models_q(*, user, invited_email):
    from django.db.models import Q

    q = Q(invited_email=invited_email)
    if user is not None:
        q |= Q(user=user)
    return q


class MembershipViewSet(
    TrackerScopedMixin,
    mixins.ListModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = MembershipSerializer
    permission_classes = [IsAuthenticated, IsTrackerMember]
    queryset = Membership.objects.select_related("user", "tracker")

    def get_queryset(self):
        return super().get_queryset().exclude(status=Membership.Status.REVOKED)

    # Il saldo iniziale e' un dato personale: ognuno gestisce il proprio.
    SELF_EDITABLE = {"opening_balance", "opening_date"}

    def perform_update(self, serializer):
        membership = self.get_object()
        actor = self.get_membership()
        is_self = actor is not None and actor.pk == membership.pk
        only_own_fields = set(serializer.validated_data) <= self.SELF_EDITABLE
        if actor is None or (
            actor.role != Membership.Role.OWNER and not (is_self and only_own_fields)
        ):
            self.permission_denied(
                self.request, message=_("Solo il proprietario modifica i membri.")
            )
        if (
            membership.role == Membership.Role.OWNER
            and serializer.validated_data.get("role", Membership.Role.OWNER)
            != Membership.Role.OWNER
        ):
            self.permission_denied(
                self.request, message=_("Il proprietario non puo' declassare se stesso.")
            )
        serializer.save()

    @db_transaction.atomic
    def perform_destroy(self, instance):
        actor = self.get_membership()
        if actor is None or actor.role != Membership.Role.OWNER:
            self.permission_denied(
                self.request, message=_("Solo il proprietario rimuove i membri.")
            )
        if instance.role == Membership.Role.OWNER:
            self.permission_denied(
                self.request, message=_("Il proprietario non si puo' rimuovere.")
            )
        lock_tracker(instance.tracker)
        instance.refresh_from_db()  # nel frattempo qualcuno puo' averlo preso
        if instance.is_placeholder:
            remove_place(instance)
            return
        instance.status = Membership.Status.REVOKED
        instance.save(update_fields=["status", "updated_at"])

    @extend_schema(request=None, responses={200: InviteLinkSerializer})
    def invite_link(self, request, *args, **kwargs):
        """Il link di un invito in sospeso, per mandarlo di nuovo a mano."""
        membership = self.get_object()
        actor = self.get_membership()
        if actor is None or actor.role != Membership.Role.OWNER:
            self.permission_denied(
                self.request, message=_("Solo il proprietario vede il link di invito.")
            )
        if membership.status != Membership.Status.PENDING:
            return Response(
                {"detail": _("Questa persona ha gia' accettato l'invito.")},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({"invite_url": invite_url(membership)})


class CategoryViewSet(TrackerScopedMixin, viewsets.ModelViewSet):
    serializer_class = CategorySerializer
    permission_classes = [IsAuthenticated, IsTrackerMember]
    queryset = Category.objects.all()
    filterset_fields = ["type", "archived"]

    def perform_create(self, serializer):
        serializer.save(tracker=self.get_tracker())


class InviteAcceptView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=None, responses={200: MembershipSerializer})
    @db_transaction.atomic
    def post(self, request, token: str):
        membership_id = read_invite_token(token)
        if membership_id is None:
            return Response(
                {"detail": _("Invito non valido o scaduto.")}, status=status.HTTP_400_BAD_REQUEST
            )
        membership = Membership.objects.filter(pk=membership_id).select_related("tracker").first()
        if membership is None or membership.status == Membership.Status.REVOKED:
            return Response(
                {"detail": _("Invito non piu' disponibile.")}, status=status.HTTP_400_BAD_REQUEST
            )
        if membership.status == Membership.Status.ACTIVE:
            return Response(MembershipSerializer(membership).data)

        if membership.user_id and membership.user_id != request.user.pk:
            return Response(
                {"detail": _("L'invito e' intestato a un altro utente.")},
                status=status.HTTP_403_FORBIDDEN,
            )
        invited = normalize_email(membership.invited_email)
        if not membership.user_id and invited != request.user.email:
            return Response(
                {"detail": _("L'invito e' stato inviato a un altro indirizzo email.")},
                status=status.HTTP_403_FORBIDDEN,
            )

        lock_tracker(membership.tracker)
        membership.refresh_from_db()
        if membership.status == Membership.Status.PENDING:
            # La mail e' gia' fra i membri: entra come se stesso, nessun posto da scegliere.
            enter(membership.tracker, request.user, invited=membership)
        return Response(MembershipSerializer(membership).data)


class InvitePreviewView(APIView):
    """Mostra a chi non e' ancora loggato di che tracker si tratta."""

    permission_classes = [AllowAny]

    def get(self, request, token: str):
        membership_id = read_invite_token(token)
        membership = (
            Membership.objects.filter(pk=membership_id).select_related("tracker").first()
            if membership_id
            else None
        )
        if membership is None:
            return Response(
                {"detail": _("Invito non valido o scaduto.")}, status=status.HTTP_400_BAD_REQUEST
            )
        return Response(
            {
                "tracker_name": membership.tracker.name,
                "invited_email": membership.invited_email,
                "role": membership.role,
                "status": membership.status,
            }
        )


def _places_for(request, tracker) -> list:
    """I posti liberi coi nomi, solo a chi e' loggato: sono nomi di persone."""
    if not request.user.is_authenticated:
        return []
    return PlaceSerializer(free_places(tracker), many=True).data


def _joinable(code: str):
    return (
        Tracker.objects.filter(join_code=code, archived_at__isnull=True)
        .select_related("owner")
        .first()
    )


class JoinPreviewView(APIView):
    """Di che tracker e' il link pubblico, anche per chi non e' ancora loggato."""

    permission_classes = [AllowAny]
    throttle_scope = "auth"

    @extend_schema(responses={200: JoinPreviewSerializer})
    def get(self, request, code: str):
        tracker = _joinable(code)
        if tracker is None:
            return Response(
                {"detail": _("Link non valido o disattivato.")},
                status=status.HTTP_400_BAD_REQUEST,
            )
        user = request.user
        existing = (
            Membership.objects.filter(tracker=tracker)
            .filter(models_q(user=user, invited_email=user.email))
            .exclude(status=Membership.Status.REVOKED)
            .first()
            if user.is_authenticated
            else None
        )
        active = existing is not None and existing.status == Membership.Status.ACTIVE
        return Response(
            {
                "tracker_name": tracker.name,
                "owner_name": tracker.owner.display_name or tracker.owner.email,
                "role": existing.role if existing else tracker.join_role,
                "members": tracker.active_members().filter(is_placeholder=False).count(),
                "free_places": free_places(tracker).count(),
                # Chi e' gia' fra i membri non ha niente da scegliere.
                "places": [] if existing else _places_for(request, tracker),
                "member": existing.status if existing else None,
                "tracker_id": str(tracker.pk) if active else None,
            }
        )


class JoinAcceptView(APIView):
    """Entra nel tracker dal link pubblico: chi lo apre diventa membro attivo."""

    permission_classes = [IsAuthenticated]
    throttle_scope = "auth"

    @extend_schema(request=EnterSerializer, responses={200: MembershipSerializer})
    @db_transaction.atomic
    def post(self, request, code: str):
        tracker = _joinable(code)
        if tracker is None:
            return Response(
                {"detail": _("Link non valido o disattivato.")},
                status=status.HTTP_400_BAD_REQUEST,
            )
        body = EnterSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        user = request.user
        lock_tracker(tracker)
        memberships = Membership.objects.filter(tracker=tracker)
        existing = memberships.filter(models_q(user=user, invited_email=user.email)).first()
        if existing and existing.status == Membership.Status.REVOKED:
            # Chi e' stato tolto non rientra dal link: serve un invito nuovo.
            return Response(
                {"detail": _("Sei stato tolto da questo tracker: chiedi al proprietario "
                             "di invitarti di nuovo.")},
                status=status.HTTP_403_FORBIDDEN,
            )
        if existing is not None and existing.status == Membership.Status.PENDING:
            # La mail era gia' stata invitata: vale l'invito, col suo ruolo, senza domande.
            existing = enter(tracker, user, invited=existing)
        elif existing is None:
            place_id = body.validated_data.get("place")
            if not place_id and not body.validated_data["new_member"] and free_places(
                tracker
            ).exists():
                # Mai un posto preso di nascosto: lo dice chi entra.
                raise serializers.ValidationError(
                    {"place": _("Scegli chi sei, oppure entra come nuovo membro.")}
                )
            existing = enter(tracker, user, role=tracker.join_role, place_id=place_id)
        return Response({**MembershipSerializer(existing).data, "tracker_id": str(tracker.pk)})
