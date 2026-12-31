from __future__ import annotations

from uuid import UUID

from django.contrib.auth import get_user_model
from django.db import transaction as db_transaction
from django.utils import translation
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from rest_framework import serializers

from apps.core.methods import validate_date_range
from apps.users.serializers import UserBriefSerializer

from .models import Category, Membership, Tracker
from .places import MAX_PEOPLE, set_people
from .translate import (
    LANGUAGE_CODES,
    apply_manual_translations,
    default_translations,
    name_written,
    schedule_translation,
)

User = get_user_model()


class MembershipSerializer(serializers.ModelSerializer):
    user = UserBriefSerializer(read_only=True)
    display_name = serializers.CharField(read_only=True)
    # Il nome di un posto libero, per sapere di chi e' prima che entri.
    place_name = serializers.CharField(max_length=120, write_only=True, required=False)

    class Meta:
        model = Membership
        fields = [
            "id",
            "user",
            "invited_email",
            "role",
            "default_share_pct",
            "opening_balance",
            "opening_date",
            "status",
            "display_name",
            "is_placeholder",
            "place_name",
            "created_at",
        ]
        read_only_fields = [
            "id", "user", "invited_email", "status", "is_placeholder", "created_at",
        ]

    def validate_place_name(self, value: str) -> str:
        if not getattr(self.instance, "is_placeholder", False):
            raise serializers.ValidationError(_("Il nome si cambia solo a un posto libero."))
        return value

    @db_transaction.atomic
    def update(self, instance, validated_data):
        name = validated_data.pop("place_name", None)
        if name:
            instance.user.display_name = name
            instance.user.save(update_fields=["display_name"])
        return super().update(instance, validated_data)

    def validate_role(self, value: str) -> str:
        # Il proprietario e' uno solo, quello di ``Tracker.owner``.
        if value == Membership.Role.OWNER and getattr(self.instance, "role", None) != value:
            raise serializers.ValidationError(_("Il proprietario non si assegna."))
        return value


class TrackerSerializer(serializers.ModelSerializer):
    owner = UserBriefSerializer(read_only=True)
    members = MembershipSerializer(source="memberships", many=True, read_only=True)
    my_role = serializers.SerializerMethodField()
    # Quante persone in tutto, comprese quelle che devono ancora entrare (ADR 0027).
    people = serializers.IntegerField(
        min_value=1, max_value=MAX_PEOPLE, required=False, write_only=True
    )

    class Meta:
        model = Tracker
        fields = [
            "id",
            "name",
            "currency",
            "owner",
            "archived_at",
            "kind",
            "simplify_debts",
            "bank_sync_frequency",
            "others_visibility",
            "members",
            "people",
            "my_role",
            "created_at",
        ]
        read_only_fields = ["id", "owner", "members", "my_role", "created_at"]

    def get_my_role(self, obj) -> str | None:
        user = self.context["request"].user
        for membership in obj.memberships.all():
            if membership.user_id == user.pk:
                return membership.role
        return None

    @db_transaction.atomic
    def create(self, validated_data):
        user = self.context["request"].user
        people = validated_data.pop("people", 1)
        tracker = Tracker.objects.create(owner=user, **validated_data)
        Membership.objects.create(
            tracker=tracker,
            user=user,
            role=Membership.Role.OWNER,
            status=Membership.Status.ACTIVE,
            # Stesso default di chi viene invitato: in due fa 50/50. Con 100 qui
            # la divisione "di default" usciva 66,67/33,33.
            default_share_pct="50.00",
        )
        _seed_default_categories(tracker)
        set_people(tracker, people)
        return tracker

    @db_transaction.atomic
    def update(self, instance, validated_data):
        people = validated_data.pop("people", None)
        tracker = super().update(instance, validated_data)
        if people is not None:
            set_people(tracker, people)
            # I membri in risposta sono quelli di adesso, non quelli letti prima.
            getattr(tracker, "_prefetched_objects_cache", {}).clear()
        return tracker


# (nome, tipo, descrizione, colore, glifo Material Symbols)
# Colore e icona sono dati, non decorazione del client: la UI li legge da qui.
# Le descrizioni si traducono nella lingua di chi crea il tracker, poi restano
# dati suoi; i nomi sono gia' in inglese e restano uguali per tutti.
DEFAULT_CATEGORIES = [
    ("Supermarket", "expense",
     gettext_lazy("Spesa alimentare, discount, alimentari"),
     "#ba1a1a", "shopping_basket"),
    ("Home", "expense",
     gettext_lazy("Casa: affitto, mutuo, utenze, manutenzione, arredamento"),
     "#ba1a1a", "home"),
    ("Transport", "expense",
     gettext_lazy("Carburante, mezzi pubblici, treni, pedaggi, manutenzione auto"),
     "#ba1a1a", "directions_car"),
    ("Eating out", "expense",
     gettext_lazy("Ristoranti, bar, caffe', asporto, delivery"),
     "#ba1a1a", "local_bar"),
    ("Health", "expense",
     gettext_lazy("Farmacia, visite mediche, esami, dentista"),
     "#ba1a1a", "local_hospital"),
    ("Shopping", "expense",
     gettext_lazy("Abbigliamento, elettronica, oggetti per la persona"),
     "#ba1a1a", "redeem"),
    ("Subscriptions", "expense",
     gettext_lazy("Abbonamenti ricorrenti: streaming, cloud, software"),
     "#ba1a1a", "live_tv"),
    ("Leisure", "expense",
     gettext_lazy("Cinema, viaggi, eventi, sport, hobby"),
     "#ba1a1a", "beach_access"),
    ("Gifts", "expense", gettext_lazy("Regali e donazioni"), "#ba1a1a", "redeem"),
    ("Other", "expense",
     gettext_lazy("Tutto cio' che non rientra altrove"),
     "#ba1a1a", "payments"),
    ("Salary", "income", gettext_lazy("Stipendio e compensi da lavoro"), "#1b6c2f", "payments"),
    ("Refund", "income", gettext_lazy("Rimborsi e storni"), "#1b6c2f", "savings"),
    ("Other income", "income", gettext_lazy("Altre entrate"), "#1b6c2f", "payments"),
]


def _seed_default_categories(tracker: Tracker) -> None:
    Category.objects.bulk_create(
        [
            Category(
                tracker=tracker,
                name=name,
                name_translations=default_translations(name),
                type=type_,
                description=str(description),
                color=color,
                icon=icon,
            )
            for name, type_, description, color, icon in DEFAULT_CATEGORIES
        ]
    )


class CategorySerializer(serializers.ModelSerializer):
    """``name`` e' il nome nella lingua di chi legge (ADR 0020).

    In scrittura ci sono tre modi di toccare il nome:

    - ``name``: il nome come lo mostra l'app; se cambia vale per la lingua
      attiva e le altre si rifanno (il form di creazione);
    - ``original_name``: il nome scritto, quello del foglio e del vincolo di
      unicita'; se cambia si rifanno tutte le lingue;
    - ``name_translations``: correzioni a mano di singole lingue, che non
      toccano il nome scritto (vuoto = la rifa' il traduttore).
    """

    original_name = serializers.CharField(max_length=80, required=False, write_only=True)
    name_translations = serializers.DictField(
        child=serializers.CharField(max_length=80, allow_blank=True),
        required=False,
        write_only=True,
    )

    class Meta:
        model = Category
        fields = [
            "id",
            "name",
            "original_name",
            "name_translations",
            "description",
            "type",
            "color",
            "icon",
            "archived",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]

    def to_representation(self, instance):
        # Il nome nella lingua di chi legge (ADR 0016 per l'interfaccia, i dati
        # dell'utente con il traduttore di apps/trackers/translate.py).
        data = super().to_representation(instance)
        data["name"] = instance.localized_name()
        data["original_name"] = instance.name
        data["name_translations"] = {
            code: instance.name_translations.get(code, "") for code in LANGUAGE_CODES
        }
        return data

    def validate_name_translations(self, value):
        unknown = sorted(set(value) - set(LANGUAGE_CODES))
        if unknown:
            raise serializers.ValidationError(
                _("Lingua sconosciuta: %(codes)s.") % {"codes": ", ".join(unknown)}
            )
        return value

    def _renamed(self, instance, attrs) -> tuple[str, str | None] | None:
        """Il nome scritto nuovo e la sua lingua (None = non nota), o None se resta."""
        original = (attrs.get("original_name") or "").strip()
        if original and (instance is None or original != instance.name):
            return original, None
        name = (attrs.get("name") or "").strip()
        # Il form rimanda il nome che ha mostrato, cioe' quello tradotto: se non
        # e' cambiato, nome scritto e traduzioni restano come sono.
        if name and (instance is None or name != instance.localized_name()):
            return name, translation.get_language()
        return None

    def validate(self, attrs):
        renamed = self._renamed(self.instance, attrs)
        if self.instance is None and renamed is None:
            raise serializers.ValidationError({"name": _("Il nome e' obbligatorio.")})
        name = renamed[0] if renamed else self.instance.name
        kind = attrs.get("type", getattr(self.instance, "type", Category.Type.EXPENSE))
        # Il vincolo del DB, ma con un 400 leggibile invece di un errore di integrita'.
        clash = Category.objects.filter(tracker=self.context["tracker"], name=name, type=kind)
        if self.instance is not None:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError(
                {"name": _("Esiste gia' una categoria con questo nome.")}
            )
        attrs["_renamed"] = renamed
        return attrs

    def _apply_names(self, category, validated_data) -> None:
        renamed = validated_data.pop("_renamed", None)
        manual = validated_data.pop("name_translations", None)
        validated_data.pop("original_name", None)
        validated_data.pop("name", None)
        if renamed:
            name_written(category, *renamed)
        if manual:
            apply_manual_translations(category, manual)

    def create(self, validated_data):
        # Senza un colore scelto, quello del tipo: rosso uscite, verde entrate.
        if not validated_data.get("color"):
            kind = validated_data.get("type", Category.Type.EXPENSE)
            validated_data["color"] = Category.DEFAULT_COLORS[kind]
        category = Category()
        self._apply_names(category, validated_data)
        for field, value in validated_data.items():
            setattr(category, field, value)
        category.save()
        schedule_translation(category, self._author())
        return category

    def update(self, instance, validated_data):
        self._apply_names(instance, validated_data)
        category = super().update(instance, validated_data)
        schedule_translation(category, self._author())
        return category

    def _author(self):
        """Chi scrive il nome: la traduzione va su cornhub a nome suo."""
        request = self.context.get("request")
        return getattr(request, "user", None)


class TrackerDuplicateSerializer(serializers.Serializer):
    """Cosa portare nella copia. Categorie e impostazioni ci vanno sempre."""

    name = serializers.CharField(max_length=120)
    members = serializers.BooleanField(default=True)
    accounts = serializers.BooleanField(default=True)
    recurring = serializers.BooleanField(default=False)


class JoinLinkSerializer(serializers.Serializer):
    """Il link pubblico del tracker, visto dal proprietario."""

    url = serializers.URLField(allow_null=True, read_only=True)
    role = serializers.ChoiceField(
        choices=[Membership.Role.EDITOR, Membership.Role.VIEWER],
        default=Membership.Role.EDITOR,
    )


class PlaceSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField(source="display_name")


class EnterSerializer(serializers.Serializer):
    """Chi entra dal link dice chi e': un posto libero, oppure una persona nuova."""

    place = serializers.UUIDField(required=False, allow_null=True)
    new_member = serializers.BooleanField(required=False, default=False)


class JoinPreviewSerializer(serializers.Serializer):
    tracker_name = serializers.CharField()
    owner_name = serializers.CharField()
    role = serializers.CharField()
    members = serializers.IntegerField()
    free_places = serializers.IntegerField()
    places = PlaceSerializer(many=True)
    # Chi apre il link e' gia' fra i membri: ``active`` o ``pending`` (invitato).
    member = serializers.CharField(allow_null=True)
    tracker_id = serializers.UUIDField(allow_null=True)


class InviteLinkSerializer(serializers.Serializer):
    invite_url = serializers.URLField()


class InviteSerializer(serializers.Serializer):
    email = serializers.EmailField()
    role = serializers.ChoiceField(
        choices=[Membership.Role.EDITOR, Membership.Role.VIEWER], default=Membership.Role.EDITOR
    )
    default_share_pct = serializers.DecimalField(
        max_digits=5, decimal_places=2, default="50.00", min_value=0, max_value=100
    )


class SummaryQuerySerializer(serializers.Serializer):
    """Filtri del riepilogo. Valori malformati sono un 400, non un filtro ignorato."""

    year = serializers.IntegerField(required=False, min_value=1900, max_value=9999)
    month = serializers.IntegerField(required=False, min_value=1, max_value=12)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    user_id = serializers.UUIDField(required=False)
    category = serializers.CharField(required=False)

    def validate_category(self, value: str) -> str:
        if value == "none":
            return value
        try:
            return str(UUID(value))
        except ValueError:
            raise serializers.ValidationError(_("Categoria non valida.")) from None

    def validate(self, attrs):
        validate_date_range(attrs.get("date_from"), attrs.get("date_to"))
        return attrs


class ForecastQuerySerializer(serializers.Serializer):
    """Quanti mesi passati mediare e quanti mesi proiettare."""

    lookback = serializers.IntegerField(required=False, default=6, min_value=1, max_value=24)
    horizon = serializers.IntegerField(required=False, default=6, min_value=1, max_value=24)
    user_id = serializers.UUIDField(required=False)


class BalanceHistoryQuerySerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    user_id = serializers.UUIDField(required=False)

    def validate(self, attrs):
        validate_date_range(attrs["date_from"], attrs["date_to"])
        if (attrs["date_to"] - attrs["date_from"]).days > 366 * 3:
            raise serializers.ValidationError(_("Al massimo tre anni per volta."))
        return attrs
