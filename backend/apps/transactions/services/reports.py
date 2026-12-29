"""Riepiloghi e riconciliazione (§2.5).

La riconciliazione e' la funzione piu' preziosa del foglio: sta in un endpoint
dedicato, non sepolta dentro la dashboard.
"""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db.models import Count, Min, Q, Sum
from django.utils.translation import gettext as _

from apps.accounts.models import Account, PendingItem
from apps.core.methods import sum_amount
from apps.core.money import ZERO, money_str, quantize
from apps.trackers.models import localized_category_name
from apps.transactions.models import Settlement, Transaction, TransactionSplit


@dataclass(frozen=True)
class Reconciliation:
    """Cassa attesa contro cassa reale (ADR 0007).

    atteso = saldo iniziale + entrate incassate - spese pagate +/- pareggi
    reale  = conti + in attesa (BTA, anche negativo) - in attesa in banca
    delta  = reale - atteso: quanto i conti si discostano da cio' che e' segnato.
    """

    opening_balance: Decimal
    income: Decimal
    expense: Decimal
    settlements_net: Decimal
    accounts_balance: Decimal
    pending_total: Decimal
    # Pagamenti ancora in attesa in banca, col segno: il saldo disponibile li ha
    # gia' tolti, i movimenti non ci sono ancora. Il reale li rimette, cosi' lo
    # scarto non li conta finche' la banca non li contabilizza (ADR 0032).
    bank_pending: Decimal = ZERO
    # Valore di mercato meno versato, sugli investimenti nei totali (ADR 0030).
    # Fuori dallo scarto: e' guadagno (o perdita), non un movimento mancante.
    investment_gain: Decimal = ZERO

    @property
    def transactions_balance(self) -> Decimal:
        return quantize(self.income - self.expense)

    @property
    def expected_balance(self) -> Decimal:
        return quantize(self.opening_balance + self.transactions_balance + self.settlements_net)

    @property
    def available_balance(self) -> Decimal:
        return quantize(self.accounts_balance + self.pending_total - self.bank_pending)

    @property
    def delta(self) -> Decimal:
        return quantize(self.available_balance - self.expected_balance)

    def __add__(self, other: Reconciliation) -> Reconciliation:
        return Reconciliation(
            *(
                quantize(getattr(self, f) + getattr(other, f))
                for f in (
                    "opening_balance",
                    "income",
                    "expense",
                    "settlements_net",
                    "accounts_balance",
                    "pending_total",
                    "bank_pending",
                    "investment_gain",
                )
            )
        )

    def as_dict(self) -> dict:
        return {
            name: money_str(getattr(self, name))
            for name in (
                "opening_balance",
                "income",
                "expense",
                "settlements_net",
                "transactions_balance",
                "expected_balance",
                "accounts_balance",
                "pending_total",
                "available_balance",
                "delta",
                "bank_pending",
                "investment_gain",
            )
        }


EMPTY = Reconciliation(ZERO, ZERO, ZERO, ZERO, ZERO, ZERO)


def reconcile_person(membership) -> Reconciliation:
    """Per cassa: conta chi ha pagato e chi ha incassato, non le quote degli split.

    Una cena da 100 divisa a meta' toglie 100 dal conto di chi paga: la meta'
    che gli devono sta nei debiti e rientra col pareggio, che qui si conta.
    """
    tracker_id, user_id = membership.tracker_id, membership.user_id
    since = membership.opening_date

    txs = Transaction.objects.filter(tracker_id=tracker_id, paid_by_id=user_id)
    settlements = Settlement.objects.filter(tracker_id=tracker_id)
    if since:
        txs = txs.filter(date__gte=since)
        settlements = settlements.filter(date__gte=since)

    received = sum_amount(settlements.filter(to_user_id=user_id), "amount")
    sent = sum_amount(settlements.filter(from_user_id=user_id), "amount")

    accounts = Account.objects.filter(
        tracker_id=tracker_id, owner_id=user_id, include_in_totals=True
    )
    investments = accounts.filter(kind=Account.Kind.INVESTMENT)
    contributed = sum_amount(investments, "contributed")

    return Reconciliation(
        opening_balance=quantize(membership.opening_balance),
        income=sum_amount(txs.filter(type=Transaction.Type.INCOME), "amount"),
        expense=sum_amount(txs.filter(type=Transaction.Type.EXPENSE), "amount"),
        settlements_net=quantize(received - sent),
        accounts_balance=quantize(
            sum_amount(accounts.exclude(kind=Account.Kind.INVESTMENT), "current_balance")
            + contributed
        ),
        pending_total=sum_amount(
            PendingItem.objects.filter(
                tracker_id=tracker_id, owner_id=user_id, status=PendingItem.Status.OPEN
            ),
            "amount",
        ),
        bank_pending=_bank_pending(tracker_id, user_id),
        investment_gain=quantize(sum_amount(investments, "current_balance") - contributed),
    )


def _bank_pending(tracker_id, user_id) -> Decimal:
    """I movimenti in attesa sui conti collegati il cui saldo li ha gia' tolti."""
    from apps.banking.models import BankAccount, BankConnection

    return sum_amount(
        BankAccount.objects.filter(
            account__tracker_id=tracker_id,
            account__owner_id=user_id,
            account__include_in_totals=True,
            account__deleted_at__isnull=True,
            connection__status=BankConnection.Status.ACTIVE,
            sync_balance=True,
            balance_available=True,
        ).exclude(account__kind=Account.Kind.INVESTMENT),
        "pending_amount",
    )


def reconcile(tracker_id) -> tuple[Reconciliation, list]:
    """Totale del tracker e dettaglio per persona.

    Il totale e' la somma delle persone, revocate comprese (i loro movimenti
    restano): cosi' i pareggi fra membri si annullano e ognuno conta dalla
    propria data di partenza. Il dettaglio elenca solo i membri attivi.
    """
    from apps.trackers.models import Membership

    memberships = list(
        Membership.objects.filter(tracker_id=tracker_id, user__isnull=False).select_related(
            "user"
        )
    )
    people = [(m, reconcile_person(m)) for m in memberships]
    total = sum((result for _, result in people), EMPTY)
    active = [(m, r) for m, r in people if m.status == Membership.Status.ACTIVE]
    return total, active


def summary(
    tracker_id,
    *,
    year: int | None = None,
    month: int | None = None,
    date_from=None,
    date_to=None,
    user_id=None,
    category: str | None = None,
) -> dict:
    """Replica il foglio Dashboard: totali, per categoria, per mese, per utente.

    Con ``user_id`` ogni totale e' la *quota di competenza* di quella persona
    (dagli split), non l'importo pieno dei movimenti a cui partecipa: una spesa
    da 100 divisa a meta' conta 50. ``by_user`` resta sempre su tutto il
    tracker, perche' serve a confrontare le persone fra loro.
    ``category`` e' un id oppure ``"none"`` per i movimenti senza categoria.
    """
    qs = Transaction.objects.filter(tracker_id=tracker_id)
    if year:
        qs = qs.filter(date__year=year)
    if month:
        qs = qs.filter(date__month=month)
    if date_from:
        qs = qs.filter(date__gte=date_from)
    if date_to:
        qs = qs.filter(date__lte=date_to)
    if category == "none":
        qs = qs.filter(category__isnull=True)
    elif category:
        qs = qs.filter(category_id=category)

    splits = TransactionSplit.objects.filter(
        transaction__in=qs.values("id"), transaction__deleted_at__isnull=True
    )

    if user_id:
        # Le quote a zero (es. 100/0) non sono movimenti di quella persona.
        rows = splits.filter(user_id=user_id, share_amount__gt=0)
        prefix, amount = "transaction__", "share_amount"
    else:
        rows = qs
        prefix, amount = "", "amount"

    def field(name: str) -> str:
        return f"{prefix}{name}"

    total_expense = sum_amount(rows.filter(**{field("type"): Transaction.Type.EXPENSE}), amount)
    total_income = sum_amount(rows.filter(**{field("type"): Transaction.Type.INCOME}), amount)

    by_category = [
        {
            "category_id": str(row[field("category_id")]) if row[field("category_id")] else None,
            "category_name": (
                localized_category_name(
                    row[field("category__name")], row[field("category__name_translations")]
                )
                if row[field("category__name")]
                else _("Senza categoria")
            ),
            "color": row[field("category__color")] or "#94a3b8",
            "icon": row[field("category__icon")] or "",
            "type": row[field("type")],
            "total": money_str(row["total"]),
            "count": row["count"],
        }
        for row in rows.values(
            field("category_id"),
            field("category__name"),
            field("category__name_translations"),
            field("category__color"),
            field("category__icon"),
            field("type"),
        )
        .annotate(total=Sum(amount), count=Count("id"))
        .order_by("-total")
    ]

    by_month = [
        {
            "month": row[field("date__month")],
            "year": row[field("date__year")],
            "type": row[field("type")],
            "total": money_str(row["total"]),
        }
        for row in rows.values(field("date__year"), field("date__month"), field("type"))
        .annotate(total=Sum(amount))
        .order_by(field("date__year"), field("date__month"))
    ]

    # Quota di competenza per utente: usa gli split, non chi ha pagato.
    by_user = [
        {
            "user_id": str(row["user_id"]),
            "type": row["transaction__type"],
            "total": money_str(row["total"]),
        }
        for row in splits.values("user_id", "transaction__type")
        .annotate(total=Sum("share_amount"))
        .order_by("user_id")
    ]

    return {
        "year": year,
        "month": month,
        "total_expense": money_str(total_expense),
        "total_income": money_str(total_income),
        "net": money_str(total_income - total_expense),
        "transaction_count": rows.count(),
        "by_category": by_category,
        "by_user": by_user,
        "by_month": by_month,
    }


def balance_history(tracker_id, *, date_from, date_to, user_id=None) -> dict:
    """Andamento dei soldi giorno per giorno: patrimonio e cassa.

    patrimonio(d) = saldo iniziale + entrate incassate - quota delle spese,
    cassa(d)      = saldo iniziale + entrate incassate - spese pagate +/- pareggi,
    contati dalla data di partenza di ciascuno fino a ``d`` compreso. La
    differenza e' il credito verso gli altri (i debiti, come in ``debts``): la
    meta' di una cena pagata per intero resta tua finche' non te la ridanno, e
    il pareggio la sposta dal credito alla cassa senza cambiare il patrimonio.
    Con ``user_id`` e' la curva di quella persona, altrimenti la somma di tutti
    (dove le due coincidono). Prima della propria data di partenza una persona
    vale il saldo iniziale.
    """
    from datetime import timedelta

    from apps.trackers.models import Membership

    memberships = Membership.objects.filter(tracker_id=tracker_id, user__isnull=False)
    if user_id:
        memberships = memberships.filter(user_id=user_id)

    base = ZERO
    income: dict = {}
    expense: dict = {}
    share: dict = {}
    settled: dict = {}

    def add(target: dict, rows, sign=1) -> None:
        for row in rows:
            target[row["date"]] = target.get(row["date"], ZERO) + sign * row["total"]

    for membership in memberships:
        base += membership.opening_balance
        txs = Transaction.objects.filter(tracker_id=tracker_id, date__lte=date_to)
        settlements = Settlement.objects.filter(tracker_id=tracker_id, date__lte=date_to)
        if membership.opening_date:
            txs = txs.filter(date__gte=membership.opening_date)
            settlements = settlements.filter(date__gte=membership.opening_date)
        paid = txs.filter(paid_by_id=membership.user_id)
        shares = TransactionSplit.objects.filter(
            user_id=membership.user_id,
            transaction__in=txs.filter(type=Transaction.Type.EXPENSE).values("id"),
        )

        def daily(qs, day="date", amount="amount"):
            rows = qs.values(day).annotate(total=Sum(amount))
            return [{"date": row[day], "total": row["total"]} for row in rows]

        add(income, daily(paid.filter(type=Transaction.Type.INCOME)))
        add(expense, daily(paid.filter(type=Transaction.Type.EXPENSE)))
        add(share, daily(shares, "transaction__date", "share_amount"))
        add(settled, daily(settlements.filter(to_user_id=membership.user_id)))
        add(settled, daily(settlements.filter(from_user_id=membership.user_id)), sign=-1)

    def worth(day) -> Decimal:
        return income.get(day, ZERO) - share.get(day, ZERO)

    def cash(day) -> Decimal:
        return income.get(day, ZERO) - expense.get(day, ZERO) + settled.get(day, ZERO)

    # Tutto cio' che e' successo prima dell'intervallo entra nel punto di partenza.
    before = [day for day in {*income, *expense, *share, *settled} if day < date_from]
    running = base + sum((worth(day) for day in before), ZERO)
    running_cash = base + sum((cash(day) for day in before), ZERO)
    # Il punto di partenza e' prima del primo giorno: i suoi movimenti sono nel periodo.
    start = money_str(running)

    points = []
    day = date_from
    while day <= date_to:
        running += worth(day)
        running_cash += cash(day)
        points.append(
            {
                "date": day.isoformat(),
                "balance": money_str(running),
                "cash": money_str(running_cash),
                "income": money_str(income.get(day, ZERO)),
                "expense": money_str(share.get(day, ZERO)),
            }
        )
        day += timedelta(days=1)

    return {
        "start_balance": start,
        "end_balance": money_str(running),
        "points": points,
    }


def _add_months(first_day: date, months: int) -> date:
    index = first_day.year * 12 + first_day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _ratio(part: Decimal, whole: Decimal) -> int | None:
    """Percentuale intera, ``None`` se non c'e' un intero su cui contarla."""
    if whole <= 0:
        return None
    return int((part * 100 / whole).quantize(Decimal(1)))


def forecast(
    tracker_id, *, today: date, lookback: int = 6, horizon: int = 6, user_id=None
) -> dict:
    """Come sta andando il mese e dove porta la media dei mesi passati.

    La media e' sui mesi *completi* prima di quello in corso, al massimo
    ``lookback``, senza quelli prima del primo movimento: un tracker nuovo non
    ha mesi vuoti da mediare, mentre un mese vuoto dopo il primo movimento
    conta (e' un mese senza spese). Con ``user_id`` ogni cifra e' la quota di
    quella persona, come in ``summary``.

    Il mese in corso si confronta con la media rapportata ai giorni passati e
    si chiude con la media dei giorni che restano. Il patrimonio di oggi (lo
    stesso di ``balance_history``) avanza poi di un mese medio alla volta;
    ``low`` e ``high`` sono lo stesso conto col mese peggiore e il migliore.
    """
    this_month = today.replace(day=1)
    days = monthrange(today.year, today.month)[1]
    elapsed = Decimal(today.day) / Decimal(days)

    txs = Transaction.objects.filter(tracker_id=tracker_id, date__lte=today)
    if user_id:
        rows = TransactionSplit.objects.filter(
            transaction__in=txs.values("id"),
            transaction__deleted_at__isnull=True,
            user_id=user_id,
            share_amount__gt=0,
        )
        prefix, amount = "transaction__", "share_amount"
    else:
        rows, prefix, amount = txs, "", "amount"

    def field(name: str) -> str:
        return f"{prefix}{name}"

    first = rows.aggregate(first=Min(field("date")))["first"]
    start = max(_add_months(this_month, -lookback), (first or today).replace(day=1))
    months = []
    month = start
    while month < this_month:
        months.append(month)
        month = _add_months(month, 1)
    count = len(months)

    totals: dict[tuple[date, str], Decimal] = {}
    for row in (
        rows.filter(**{field("date__gte"): start})
        .values(field("date__year"), field("date__month"), field("type"))
        .annotate(total=Sum(amount))
    ):
        key = (date(row[field("date__year")], row[field("date__month")], 1), row[field("type")])
        totals[key] = quantize(row["total"])

    income_type, expense_type = Transaction.Type.INCOME, Transaction.Type.EXPENSE

    def month_total(month: date, kind: str) -> Decimal:
        return totals.get((month, kind), ZERO)

    history = [
        {
            "month": month.isoformat()[:7],
            "income": month_total(month, income_type),
            "expense": month_total(month, expense_type),
        }
        for month in months
    ]
    for row in history:
        row["net"] = row["income"] - row["expense"]

    def average(key: str) -> Decimal:
        return quantize(sum((row[key] for row in history), ZERO) / count) if count else ZERO

    avg_income, avg_expense = average("income"), average("expense")
    avg_net = avg_income - avg_expense

    income_now = month_total(this_month, income_type)
    expense_now = month_total(this_month, expense_type)
    rest = Decimal(1) - elapsed
    projected_income = quantize(income_now + avg_income * rest)
    projected_expense = quantize(expense_now + avg_expense * rest)

    # Uscite per categoria: media mensile e mese in corso, le piu' pesanti.
    by_category: dict[str | None, dict] = {}
    for row in (
        rows.filter(**{field("date__gte"): start, field("type"): expense_type})
        .values(
            field("category_id"),
            field("category__name"),
            field("category__name_translations"),
            field("category__color"),
            field("category__icon"),
        )
        .annotate(
            past=Sum(amount, filter=Q(**{field("date__lt"): this_month})),
            now=Sum(amount, filter=Q(**{field("date__gte"): this_month})),
        )
    ):
        name = row[field("category__name")]
        category_id = row[field("category_id")]
        by_category[category_id] = {
            "category_id": str(category_id) if category_id else None,
            "category_name": (
                localized_category_name(name, row[field("category__name_translations")])
                if name
                else _("Senza categoria")
            ),
            "color": row[field("category__color")] or "#94a3b8",
            "icon": row[field("category__icon")] or "",
            "average": quantize((row["past"] or ZERO) / count) if count else ZERO,
            "current": quantize(row["now"] or ZERO),
        }
    categories = sorted(
        by_category.values(), key=lambda c: max(c["average"], c["current"]), reverse=True
    )[:6]
    for category in categories:
        category["expected"] = quantize(category["average"] * elapsed)

    worth_today = Decimal(
        balance_history(tracker_id, date_from=today, date_to=today, user_id=user_id)[
            "end_balance"
        ]
    )
    nets = [row["net"] for row in history]
    worst, best = (min(nets), max(nets)) if nets else (ZERO, ZERO)
    projection = []
    for step in range(horizon + 1):
        # Il primo punto e' la fine del mese in corso: ne manca solo un pezzo.
        months_ahead = rest + step
        projection.append(
            {
                "month": _add_months(this_month, step).isoformat()[:7],
                "balance": money_str(worth_today + avg_net * months_ahead),
                "low": money_str(worth_today + worst * months_ahead),
                "high": money_str(worth_today + best * months_ahead),
            }
        )

    return {
        "today": today.isoformat(),
        "lookback": lookback,
        "horizon": horizon,
        "months_used": count,
        "history": [
            {key: money_str(value) if key != "month" else value for key, value in row.items()}
            for row in history
        ],
        "average": {
            "income": money_str(avg_income),
            "expense": money_str(avg_expense),
            "net": money_str(avg_net),
            "savings_rate": _ratio(avg_net, avg_income),
        },
        "current_month": {
            "month": this_month.isoformat()[:7],
            "elapsed_pct": _ratio(Decimal(today.day), Decimal(days)),
            "income": money_str(income_now),
            "expense": money_str(expense_now),
            "net": money_str(income_now - expense_now),
            "expected_income": money_str(quantize(avg_income * elapsed)),
            "expected_expense": money_str(quantize(avg_expense * elapsed)),
            "projected_income": money_str(projected_income),
            "projected_expense": money_str(projected_expense),
            "projected_net": money_str(projected_income - projected_expense),
            "savings_rate": _ratio(projected_income - projected_expense, projected_income),
        },
        "by_category": [
            {
                **category,
                **{k: money_str(category[k]) for k in ("average", "current", "expected")},
            }
            for category in categories
        ],
        "balance_today": money_str(worth_today),
        "projection": projection,
        "saved_in_horizon": money_str(quantize(avg_net * horizon)),
    }

