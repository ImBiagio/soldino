from __future__ import annotations

from datetime import timedelta

from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework import serializers

from apps.core.methods import validate_positive_amount
from apps.core.money import money_str
from apps.trackers.methods import require_active_member
from apps.users.serializers import UserBriefSerializer

from .models import Budget, QuickSpend
from .services.status import BudgetStatus

QUICK_MAX = 4


class BudgetSerializer(serializers.ModelSerializer):
    user_detail = UserBriefSerializer(source="user", read_only=True)
    category_name = serializers.CharField(source="category.localized_name", read_only=True)
    category_color = serializers.CharField(source="category.color", read_only=True)
    category_icon = serializers.CharField(source="category.icon", read_only=True)
    quick_amounts = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=9999),
        min_length=1,
        max_length=QUICK_MAX,
        required=False,
    )

    class Meta:
        model = Budget
        fields = [
            "id",
            "category",
            "category_name",
            "category_color",
            "category_icon",
            "user",
            "user_detail",
            "amount",
            "quick_amounts",
        ]
        read_only_fields = ["id"]

    def validate_amount(self, value):
        return validate_positive_amount(value)

    def validate_quick_amounts(self, value):
        return sorted(set(value))

    def validate_category(self, category):
        if category.tracker_id != self.context["tracker"].pk:
            raise serializers.ValidationError(_("La categoria appartiene a un altro tracker."))
        if category.type != category.Type.EXPENSE:
            raise serializers.ValidationError(_("Un budget vale solo per una categoria di spesa."))
        return category

    def validate_user(self, user):
        return require_active_member(self.context["tracker"], user) if user else None

    def validate(self, attrs):
        category = attrs.get("category", getattr(self.instance, "category", None))
        user = attrs.get("user", getattr(self.instance, "user", None))
        clash = Budget.objects.filter(
            tracker=self.context["tracker"], category=category, user=user
        )
        if self.instance is not None:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError(
                {"category": _("C'e' gia' un budget per questa categoria.")}
            )
        return attrs


class QuickSpendSerializer(serializers.ModelSerializer):
    # Scelto dal telefono: lo stesso invio ripetuto non conta due volte.
    id = serializers.UUIDField(required=False)

    class Meta:
        model = QuickSpend
        fields = ["id", "user", "amount", "spent_at"]
        read_only_fields = ["user"]
        extra_kwargs = {"spent_at": {"required": False}}

    def validate_amount(self, value):
        return validate_positive_amount(value)

    def validate_spent_at(self, value):
        now = timezone.now()
        # L'orologio di un telefono puo' essere avanti; una coda vecchia di mesi no.
        if value < now - timedelta(days=60):
            raise serializers.ValidationError(_("La spesa e' troppo vecchia."))
        return min(value, now)


def status_dict(status: BudgetStatus, context: dict) -> dict:
    return {
        **BudgetSerializer(status.budget, context=context).data,
        "registered": money_str(status.registered),
        "quick": money_str(status.quick),
        "spent": money_str(status.spent),
        "remaining": money_str(status.remaining),
        "percent": status.percent,
        "to_review": money_str(status.to_review),
        "spends": [
            {
                **QuickSpendSerializer(spend).data,
                "user_name": str(spend.user),
                "replaced_by": str(movement) if movement else None,
            }
            for spend, movement in status.spends
        ],
    }
