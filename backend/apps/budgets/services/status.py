"""Quanto resta di ogni budget: movimenti registrati piu' spese al volo (ADR 0029)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.money import ZERO, quantize
from apps.ingestion.models import StatementImport, StatementLine
from apps.transactions.models import Transaction, TransactionSplit
from apps.transactions.services.splits import (
    default_split_input,
    others_split_input,
    personal_split_input,
    resolve_split_amounts,
)

from ..models import Budget, QuickSpend

# Una spesa al volo e il movimento che la sostituisce: date vicine...
DAYS_BEFORE = 1
DAYS_AFTER = 4
# ...e importo simile, perche' al volo si arrotonda.
TOLERANCE_PCT = Decimal("0.25")
TOLERANCE_MIN = Decimal("3.00")


@dataclass(frozen=True)
class Movement:
    pk: object
    date: date
    created_at: object
    paid_by_id: object
    # Quanto pesa sul budget (la quota, se e' di una persona) e l'importo pieno.
    counted: Decimal
    full: Decimal


@dataclass
class BudgetStatus:
    budget: Budget
    registered: Decimal = ZERO
    quick: Decimal = ZERO
    to_review: Decimal = ZERO
    # Le spese al volo del mese, ognuna col movimento che l'ha sostituita (o None).
    spends: list[tuple[QuickSpend, object | None]] = field(default_factory=list)

    @property
    def spent(self) -> Decimal:
        return quantize(self.registered + self.quick)

    @property
    def remaining(self) -> Decimal:
        return quantize(self.budget.amount - self.spent)

    @property
    def percent(self) -> int:
        # Per difetto: 99,6% non e' ancora il limite.
        return int(self.spent * 100 / self.budget.amount)


def month_bounds(day: date) -> tuple[date, date]:
    first = day.replace(day=1)
    return first, (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)


def pair_spends(spends: list[QuickSpend], movements: list[Movement]) -> dict:
    """``{spesa al volo: movimento}``: uno a uno, prima gli importi piu' vicini.

    Vale solo un movimento registrato *dopo* il tocco: quelli che c'erano gia'
    erano nel contatore quando si e' premuto, quindi il tocco e' un'altra spesa.
    """
    options = []
    for spend in spends:
        day = timezone.localdate(spend.spent_at)
        tolerance = max(TOLERANCE_MIN, spend.amount * TOLERANCE_PCT)
        for movement in movements:
            if movement.paid_by_id != spend.user_id or movement.created_at <= spend.spent_at:
                continue
            distance = (movement.date - day).days
            if not -DAYS_BEFORE <= distance <= DAYS_AFTER:
                continue
            gap = min(abs(movement.counted - spend.amount), abs(movement.full - spend.amount))
            if gap <= tolerance:
                options.append((gap, abs(distance), spend.spent_at, str(movement.pk),
                                spend.pk, movement.pk))
    pairs: dict = {}
    used = set()
    for *_order, spend_id, movement_id in sorted(options, key=lambda o: o[:4]):
        if spend_id in pairs or movement_id in used:
            continue
        pairs[spend_id] = movement_id
        used.add(movement_id)
    return pairs


def _movements(budget: Budget, rows: list[dict], shares: dict) -> list[Movement]:
    found = []
    for row in rows:
        counted = row["amount"]
        if budget.user_id:
            counted = shares.get((row["pk"], budget.user_id), ZERO)
            if not counted:
                continue
        found.append(Movement(row["pk"], row["date"], row["created_at"], row["paid_by_id"],
                              counted, row["amount"]))
    return found


def _line_weight(line: StatementLine, budget: Budget, tracker) -> Decimal:
    """Quanto pesera' sul budget una riga ancora da rivedere, se registrata cosi' com'e'."""
    if budget.user_id is None:
        return line.amount
    if line.split_mode == StatementLine.SplitMode.DEFAULT:
        split = default_split_input(tracker, line.paid_by_id)
    elif line.split_mode == StatementLine.SplitMode.OTHERS:
        try:
            split = others_split_input(tracker, line.paid_by_id)
        except ValidationError:
            return ZERO  # nessun altro nel tracker: la riga va prima corretta
    else:
        split = personal_split_input(line.paid_by_id)
    return sum(
        (
            item["share_amount"]
            for item in resolve_split_amounts(line.amount, split)
            if str(item["user"]) == str(budget.user_id)
        ),
        ZERO,
    )


def budgets_status(tracker, month: date) -> list[BudgetStatus]:
    """Lo stato di ogni budget del tracker nel mese di ``month``."""
    first, last = month_bounds(month)
    budgets = list(
        Budget.objects.filter(tracker=tracker, category__deleted_at__isnull=True)
        .select_related("category", "user")
    )
    if not budgets:
        return []
    categories = {budget.category_id for budget in budgets}

    # Un po' prima e un po' dopo il mese: il movimento che sostituisce una spesa
    # al volo del 31 puo' avere la data del primo.
    by_category: dict = defaultdict(list)
    rows = Transaction.objects.filter(
        tracker=tracker,
        type=Transaction.Type.EXPENSE,
        category_id__in=categories,
        date__gte=first - timedelta(days=DAYS_BEFORE),
        date__lte=last + timedelta(days=DAYS_AFTER),
    ).values("pk", "date", "created_at", "paid_by_id", "category_id", "amount")
    for row in rows:
        by_category[row["category_id"]].append(row)
    shares: dict = {}
    if any(budget.user_id for budget in budgets):
        shares = {
            (tx, user): amount
            for tx, user, amount in TransactionSplit.objects.filter(
                transaction_id__in=[row["pk"] for row in rows]
            ).values_list("transaction_id", "user_id", "share_amount")
        }

    spends: dict = defaultdict(list)
    # Con qualche giorno di margine: un movimento gia' preso da una spesa del
    # mese vicino non deve sostituirne anche una di questo.
    for spend in QuickSpend.objects.filter(
        budget__in=budgets,
        spent_at__date__gte=first - timedelta(days=DAYS_AFTER + DAYS_BEFORE),
        spent_at__date__lte=last + timedelta(days=DAYS_AFTER + DAYS_BEFORE),
    ).select_related("user"):
        spends[spend.budget_id].append(spend)

    lines: dict = defaultdict(list)
    for line in StatementLine.objects.filter(
        statement__tracker=tracker,
        statement__status=StatementImport.Status.READY,
        statement__deleted_at__isnull=True,
        type=StatementLine.Type.EXPENSE,
        transaction__isnull=True,
        duplicate_of__isnull=True,
        transfer_pair__isnull=True,
        account_transfer__isnull=True,
        category_id__in=categories,
        date__range=(first, last),
    ):
        lines[line.category_id].append(line)

    result = []
    for budget in budgets:
        movements = _movements(budget, by_category[budget.category_id], shares)
        pairs = pair_spends(spends[budget.pk], movements)
        mine = [
            s for s in spends[budget.pk] if first <= timezone.localdate(s.spent_at) <= last
        ]
        result.append(
            BudgetStatus(
                budget=budget,
                registered=quantize(
                    sum((m.counted for m in movements if first <= m.date <= last), ZERO)
                ),
                quick=quantize(sum((s.amount for s in mine if s.pk not in pairs), ZERO)),
                to_review=quantize(
                    sum(
                        (_line_weight(x, budget, tracker) for x in lines[budget.category_id]),
                        ZERO,
                    )
                ),
                spends=[(s, pairs.get(s.pk)) for s in mine],
            )
        )
    return result
