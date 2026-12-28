"""Budget mensili per categoria e spese al volo (ADR 0029)."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import BaseModel
from apps.trackers.models import Category, Tracker


def default_quick_amounts() -> list[int]:
    return [5, 10, 20]


class Budget(BaseModel):
    """Quanto si vuole spendere al mese in una categoria.

    Senza ``user`` vale per tutto il tracker e conta gli importi interi; con
    ``user`` conta solo la quota di quella persona (gli split).
    """

    tracker = models.ForeignKey(Tracker, on_delete=models.CASCADE, related_name="budgets")
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="budgets")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="budgets",
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    # I tasti rapidi del widget e della pagina, in unita' di valuta.
    quick_amounts = models.JSONField(default=default_quick_amounts)

    class Meta:
        ordering = ["category__name", "created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="budget_amount_gt_0"),
            models.UniqueConstraint(
                fields=["tracker", "category", "user"],
                condition=models.Q(deleted_at__isnull=True, user__isnull=False),
                name="uniq_budget_person",
            ),
            models.UniqueConstraint(
                fields=["tracker", "category"],
                condition=models.Q(deleted_at__isnull=True, user__isnull=True),
                name="uniq_budget_shared",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.category_id} {self.amount}"


class QuickSpend(BaseModel):
    """Una spesa segnata al volo: abbassa il contatore, non e' un movimento.

    Quando arriva il movimento vero (a mano o dalla banca) lo sostituisce: vedi
    ``services/status.py``. L'``id`` lo puo' scegliere il telefono, cosi' un
    invio ripetuto dopo un errore di rete non conta due volte.
    """

    budget = models.ForeignKey(Budget, on_delete=models.CASCADE, related_name="spends")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="quick_spends"
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    # Quando e' stato premuto il tasto: senza rete l'invio arriva piu' tardi.
    spent_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-spent_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="quick_spend_amount_gt_0"
            )
        ]

    def __str__(self) -> str:
        return f"{self.spent_at:%Y-%m-%d} {self.amount}"


class BudgetAlert(models.Model):
    """Un avviso gia' mandato: uno per soglia, budget e mese."""

    budget = models.ForeignKey(Budget, on_delete=models.CASCADE, related_name="alerts")
    month = models.DateField()
    threshold = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["budget", "month", "threshold"], name="uniq_budget_alert"
            )
        ]

    def __str__(self) -> str:
        return f"{self.budget_id} {self.month} {self.threshold}%"


class WidgetDevice(models.Model):
    """Un telefono col widget collegato (ADR 0031): del token si tiene solo l'hash."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="widget_devices"
    )
    name = models.CharField(max_length=80)
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.name
