from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords

from apps.core.models import BaseModel
from apps.trackers.models import Tracker


class Account(BaseModel):
    """Conto o strumento di pagamento (Hype, BBVA, Illimity, Cash, PayPal...)."""

    class Kind(models.TextChoices):
        BANK = "bank", "Conto corrente"
        CARD = "card", "Carta"
        CASH = "cash", "Contanti"
        WALLET = "wallet", "Wallet"
        INVESTMENT = "investment", "Investimento"

    tracker = models.ForeignKey(Tracker, on_delete=models.CASCADE, related_name="accounts")
    name = models.CharField(max_length=80)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="accounts"
    )
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.BANK)
    current_balance = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Saldo dichiarato dall'utente, non derivato dalle transazioni.",
    )
    # Solo per gli investimenti (ADR 0029): quanto ci si e' messo, al netto di
    # quanto si e' ripreso. ``current_balance`` e' il valore di mercato; la
    # riconciliazione usa questo, cosi' un giorno di borsa non crea scarto. Puo'
    # essere negativo: si e' ripreso piu' di quanto messo, e' guadagno incassato.
    contributed = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    balance_updated_at = models.DateTimeField(null=True, blank=True)
    include_in_totals = models.BooleanField(default=True)

    history = HistoricalRecords(inherit=False)

    class Meta:
        ordering = ["name"]
        constraints = [
            # Unico per persona, non per tracker: "Hype" di Anna e "Hype" di
            # Bruno sono due conti diversi.
            models.UniqueConstraint(
                fields=["tracker", "owner", "name"],
                condition=models.Q(deleted_at__isnull=True),
                name="uniq_account_tracker_owner_name",
            )
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def is_investment(self) -> bool:
        return self.kind == self.Kind.INVESTMENT


class AccountTransfer(BaseModel):
    """Soldi spostati fra due conti della stessa persona (ADR 0029).

    Non e' una spesa ne' un'entrata: non tocca statistiche, budget e divisioni.
    """

    tracker = models.ForeignKey(
        Tracker, on_delete=models.CASCADE, related_name="account_transfers"
    )
    from_account = models.ForeignKey(
        Account, on_delete=models.CASCADE, related_name="transfers_out"
    )
    to_account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="transfers_in")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    date = models.DateField()
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    # Se il saldo del conto l'ha cambiato lo spostamento (e non la banca):
    # annullandolo si rimette a posto solo quello che si era toccato.
    from_applied = models.BooleanField(default=False)
    to_applied = models.BooleanField(default=False)
    # La riga della banca di quel lato e' gia' stata riconosciuta e tolta.
    from_matched = models.BooleanField(default=False)
    to_matched = models.BooleanField(default=False)

    class Meta:
        ordering = ["-date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="account_transfer_amount_gt_0"
            ),
            models.CheckConstraint(
                condition=~models.Q(from_account=models.F("to_account")),
                name="account_transfer_two_accounts",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.date} {self.amount}"


class PendingItem(BaseModel):
    """Il foglio "BTA": soldi attesi o impegnati ma non ancora movimentati.

    ``amount`` puo' essere negativo (es. "Regalo Zia -700"): e' un impegno, non
    una transazione, quindi non passa dal vincolo ``amount > 0``.
    """

    class Status(models.TextChoices):
        OPEN = "open", "Aperto"
        CONVERTED = "converted", "Convertito"
        CANCELLED = "cancelled", "Annullato"

    tracker = models.ForeignKey(Tracker, on_delete=models.CASCADE, related_name="pending_items")
    title = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="pending_items"
    )
    expected_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    converted_transaction = models.ForeignKey(
        "transactions.Transaction",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="from_pending_items",
    )
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["expected_date", "-created_at"]

    def __str__(self) -> str:
        return f"{self.title} ({self.amount})"


class ReconciliationClosing(models.Model):
    """Lo scarto di una persona a fine mese: una fotografia, non si ricalcola.

    Quando lo scarto ricompare si sa che e' nato dopo l'ultima chiusura: non
    serve ripassare tutto lo storico (27/12/2026: due scarti nati in dicembre
    cercati partendo da ottobre).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tracker = models.ForeignKey(
        Tracker, on_delete=models.CASCADE, related_name="reconciliation_closings"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reconciliation_closings"
    )
    # L'ultimo giorno del mese chiuso.
    date = models.DateField()
    expected_balance = models.DecimalField(max_digits=12, decimal_places=2)
    available_balance = models.DecimalField(max_digits=12, decimal_places=2)
    delta = models.DecimalField(max_digits=12, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(
                fields=["tracker", "user", "date"], name="uniq_reconciliation_closing"
            )
        ]

    def __str__(self) -> str:
        return f"{self.date} {self.delta}"
