"""Avvisi a chi si avvicina al limite o lo supera (ADR 0029)."""

from __future__ import annotations

from datetime import date, timedelta

from django.utils import timezone, translation
from django.utils.translation import gettext as _

from apps.core.notify import format_money, notify
from apps.trackers.methods import active_memberships

from ..models import BudgetAlert
from .status import BudgetStatus, budgets_status

THRESHOLDS = (80, 100)
# Chi carica i movimenti a fine mese lo fa nei primi giorni di quello dopo: in
# quei giorni si guarda anche il mese appena chiuso.
PREVIOUS_MONTH_DAYS = 7


def months_to_check(today: date) -> list[date]:
    first = today.replace(day=1)
    if today.day <= PREVIOUS_MONTH_DAYS:
        return [(first - timedelta(days=1)).replace(day=1), first]
    return [first]


def _month_name(month: date) -> str:
    return translation.gettext(month.strftime("%B")).lower()


def _send(tracker, status: BudgetStatus, month: date, threshold: int, recipients) -> None:
    budget = status.budget
    for user in recipients:
        with translation.override(user.language):
            name = budget.category.localized_name()
            values = {
                "name": name,
                "month": _month_name(month),
                "percent": status.percent,
                "spent": format_money(status.spent, tracker.currency),
                "limit": format_money(budget.amount, tracker.currency),
            }
            if threshold >= 100:
                title = _("Budget %(name)s finito") % values
            else:
                title = _("Budget %(name)s al %(percent)s%%") % values
            notify(
                user,
                title=title,
                body=_("Spesi %(spent)s su %(limit)s a %(month)s.") % values,
                path=f"/t/{tracker.pk}/budget?mese={month:%Y-%m}",
                tag=f"budget-{budget.pk}",
                cta_label=_("Apri i budget"),
                note=_("Scegli quali avvisi ricevere dal tuo Account su Soldino."),
            )


def check_budgets(tracker, today: date | None = None) -> int:
    """Manda gli avvisi nuovi: ogni soglia una volta sola per budget e mese."""
    today = today or timezone.localdate()
    members = None
    sent = 0
    for month in months_to_check(today):
        for status in budgets_status(tracker, month):
            budget = status.budget
            if timezone.localdate(budget.created_at).replace(day=1) > month:
                continue  # il budget non c'era ancora
            crossed = [t for t in THRESHOLDS if status.percent >= t]
            fresh = [
                t
                for t in crossed
                if BudgetAlert.objects.get_or_create(budget=budget, month=month, threshold=t)[1]
            ]
            if not fresh:
                continue
            if members is None:
                members = [m.user for m in active_memberships(tracker).select_related("user")]
            recipients = [u for u in members if budget.user_id in (None, u.pk)]
            # Passati 80 e 100 insieme: basta l'avviso piu' alto.
            _send(tracker, status, month, max(fresh), recipients)
            sent += 1
    return sent
