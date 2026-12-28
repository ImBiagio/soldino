"""Il riepilogo della lettura programmata: uno per persona, non uno per conto (ADR 0028)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from apps.core.notify import format_money, notify

from ..models import BankAccount, BankConnection

# Il consenso in scadenza compare nel riepilogo sotto questa soglia...
EXPIRY_WARNING_DAYS = 14
# ...e avvisa da solo in questi giorni, anche se quel giorno non si legge niente.
EXPIRY_NOTICE_DAYS = (7, 1)


@dataclass
class Reading:
    """Com'e' andata la lettura di un conto."""

    bank_account: BankAccount
    committed: int = 0
    drafted: int = 0
    balance: Decimal | None = None
    error: str = ""


def days_left(connection: BankConnection, today: date) -> int | None:
    if connection.valid_until is None:
        return None
    return (timezone.localdate(connection.valid_until) - today).days


def expiring_connections(user, today: date) -> list[tuple[BankConnection, int]]:
    """I consensi attivi che scadono presto, con i giorni che restano."""
    connections = BankConnection.objects.filter(
        user=user,
        status=BankConnection.Status.ACTIVE,
        accounts__account__isnull=False,
        accounts__deleted_at__isnull=True,
    ).distinct()
    found = []
    for connection in connections:
        left = days_left(connection, today)
        if left is not None and 0 <= left <= EXPIRY_WARNING_DAYS:
            found.append((connection, left))
    return found


def _movements(committed: int, drafted: int) -> str:
    parts = []
    if committed:
        parts.append(
            ngettext("%(n)s movimento registrato", "%(n)s movimenti registrati", committed)
            % {"n": committed}
        )
    if drafted:
        parts.append(ngettext("%(n)s da rivedere", "%(n)s da rivedere", drafted) % {"n": drafted})
    return ", ".join(parts) or _("nessun movimento nuovo")


def _account_row(reading: Reading) -> tuple[str, str]:
    account = reading.bank_account.account
    if reading.error:
        return account.name, _("Lettura non riuscita: %(error)s") % {"error": reading.error}
    detail = _movements(reading.committed, reading.drafted)
    if reading.balance is not None:
        currency = reading.bank_account.currency or account.tracker.currency
        detail = f"{format_money(reading.balance, currency)} · {detail}"
    return account.name, detail


def _expiry_row(connection: BankConnection, left: int) -> tuple[str, str]:
    if left == 0:
        return connection.aspsp_name, _("Il consenso scade oggi: rinnovalo dalla sezione Banca.")
    return connection.aspsp_name, ngettext(
        "Il consenso scade fra %(n)s giorno: rinnovalo dalla sezione Banca.",
        "Il consenso scade fra %(n)s giorni: rinnovalo dalla sezione Banca.",
        left,
    ) % {"n": left}


def send_digest(user, readings: list[Reading], *, today: date) -> bool:
    """Avvisa la persona; dice se c'era qualcosa da mandare."""
    if not (user.notify_push or user.notify_email):
        return False
    expiring = expiring_connections(user, today)
    due_notice = [item for item in expiring if item[1] in EXPIRY_NOTICE_DAYS]
    read = [r for r in readings if not r.error]
    failed = [r for r in readings if r.error]
    committed = sum(r.committed for r in read)
    drafted = sum(r.drafted for r in read)

    if not readings and not due_notice:
        return False
    if user.notify_only_news and not (committed or drafted or failed or due_notice):
        return False

    tracker_id = (
        readings[0].bank_account.account.tracker_id if readings else due_notice[0][0].tracker_id
    )
    with translation.override(user.language):
        rows = [_account_row(r) for r in readings] + [_expiry_row(*item) for item in expiring]
        if not readings:
            title = _("Consenso della banca in scadenza")
            body = ": ".join(_expiry_row(*due_notice[0]))
        elif not read:
            title = _("Conti non letti")
            body = _("La lettura dei conti non e' riuscita: guarda la sezione Banca.")
        else:
            title = ngettext("%(n)s conto letto", "%(n)s conti letti", len(read)) % {
                "n": len(read)
            }
            body = _movements(committed, drafted).capitalize() + "."
            if failed:
                body += " " + ngettext(
                    "%(n)s conto non letto.", "%(n)s conti non letti.", len(failed)
                ) % {"n": len(failed)}
        if drafted:
            section, cta = "/da-rivedere", _("Rivedi i movimenti")
        elif failed or not readings:
            section, cta = "/banca", _("Apri la sezione Banca")
        else:
            section, cta = "", _("Apri Soldino")
        notify(
            user,
            title=title,
            body=body,
            path=f"/t/{tracker_id}{section}",
            tag="bank-digest",
            rows=rows,
            cta_label=cta,
            note=_("Scegli quali avvisi ricevere dal tuo Account su Soldino."),
        )
    return True
