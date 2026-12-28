from __future__ import annotations

from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework import serializers

from apps.core.methods import validate_positive_amount
from apps.core.money import ZERO
from apps.trackers.methods import require_active_member
from apps.transactions.serializers import SplitInputSerializer
from apps.users.serializers import UserBriefSerializer

from .models import Account, AccountTransfer, PendingItem


def validate_member_owner(serializer, user):
    """Conti e BTA di un non membro sfuggirebbero alla riconciliazione per persona."""
    return require_active_member(serializer.context["tracker"], user)


class AccountSerializer(serializers.ModelSerializer):
    owner_detail = UserBriefSerializer(source="owner", read_only=True)

    class Meta:
        model = Account
        fields = [
            "id",
            "name",
            "owner",
            "owner_detail",
            "kind",
            "current_balance",
            "contributed",
            "balance_updated_at",
            "include_in_totals",
            "created_at",
        ]
        read_only_fields = ["id", "owner_detail", "balance_updated_at", "created_at"]

    def validate_owner(self, user):
        return validate_member_owner(self, user)

    def validate(self, attrs):
        # Il vincolo del DB, ma con un 400 leggibile invece di un errore di integrita'.
        name = attrs.get("name", getattr(self.instance, "name", None))
        owner = attrs.get("owner", getattr(self.instance, "owner", None))
        clash = Account.objects.filter(tracker=self.context["tracker"], owner=owner, name=name)
        if self.instance is not None:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError(
                {"name": _("Questa persona ha gia' un conto con questo nome.")}
            )
        kind = attrs.get("kind", getattr(self.instance, "kind", Account.Kind.BANK))
        if kind != Account.Kind.INVESTMENT:
            attrs["contributed"] = ZERO
        elif "contributed" not in attrs and not getattr(self.instance, "is_investment", False):
            # Nasce adesso: senza altre indicazioni il valore e' quanto si e' messo.
            attrs["contributed"] = attrs.get(
                "current_balance", getattr(self.instance, "current_balance", ZERO)
            )
        return attrs

    def _touch_balance(self, instance, validated_data):
        if "current_balance" in validated_data:
            instance.balance_updated_at = timezone.now()
        return instance

    def create(self, validated_data):
        instance = super().create(validated_data)
        self._touch_balance(instance, validated_data)
        instance.save(update_fields=["balance_updated_at"])
        return instance

    def update(self, instance, validated_data):
        changed = validated_data.get("current_balance") != instance.current_balance
        instance = super().update(instance, validated_data)
        if changed:
            self._touch_balance(instance, validated_data)
            instance.save(update_fields=["balance_updated_at"])
            # Un conto collegato col "Saldo dalla banca" acceso torna al saldo della
            # banca al giro dopo: l'interruttore si spegne solo a mano (ADR 0022).
        return instance


class AccountTransferSerializer(serializers.ModelSerializer):
    from_account_name = serializers.CharField(source="from_account.name", read_only=True)
    to_account_name = serializers.CharField(source="to_account.name", read_only=True)
    owner = serializers.UUIDField(source="from_account.owner_id", read_only=True)

    class Meta:
        model = AccountTransfer
        fields = [
            "id",
            "from_account",
            "from_account_name",
            "to_account",
            "to_account_name",
            "owner",
            "amount",
            "date",
            "note",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]

    def validate_amount(self, value):
        return validate_positive_amount(value)

    def validate_date(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError(_("Lo spostamento si segna quando e' avvenuto."))
        return value

    def validate(self, attrs):
        source, target = attrs["from_account"], attrs["to_account"]
        for field, account in (("from_account", source), ("to_account", target)):
            if account.tracker_id != self.context["tracker"].pk:
                raise serializers.ValidationError(
                    {field: _("Il conto appartiene a un altro tracker.")}
                )
        if source.pk == target.pk:
            raise serializers.ValidationError({"to_account": _("Scegli due conti diversi.")})
        if source.owner_id != target.owner_id:
            raise serializers.ValidationError(
                {"to_account": _("Fra due persone e' un pareggio, non uno spostamento.")}
            )
        return attrs


class PendingItemSerializer(serializers.ModelSerializer):
    owner_detail = UserBriefSerializer(source="owner", read_only=True)

    class Meta:
        model = PendingItem
        fields = [
            "id",
            "title",
            "amount",
            "owner",
            "owner_detail",
            "expected_date",
            "status",
            "converted_transaction",
            "note",
            "created_at",
        ]
        read_only_fields = ["id", "owner_detail", "status", "converted_transaction", "created_at"]

    def validate_owner(self, user):
        return validate_member_owner(self, user)


class PendingItemConvertSerializer(serializers.Serializer):
    """Converte un BTA in transazione: il segno decide spesa o entrata."""

    date = serializers.DateField(required=False)
    account = serializers.UUIDField(required=False, allow_null=True)
    category = serializers.UUIDField(required=False, allow_null=True)
    paid_by = serializers.UUIDField(required=False, allow_null=True)
    splits = SplitInputSerializer(many=True, required=False)

    def validate_paid_by(self, user_id):
        if user_id is None:
            return None
        return require_active_member(
            self.context["tracker"],
            user_id,
            _("Chi paga deve essere un membro attivo del tracker."),
        )
