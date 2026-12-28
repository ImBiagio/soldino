from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date

from celery import shared_task
from django.contrib.auth import get_user_model
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from .models import BankAccount, BankConnection
from .services.crypto import PrivateKeyError
from .services.digest import EXPIRY_NOTICE_DAYS, Reading, days_left, send_digest
from .services.enablebanking import BankingError
from .services.sync import is_due, sync_account, syncable_accounts

logger = logging.getLogger(__name__)


def _read(bank_account: BankAccount) -> Reading:
    """Legge un conto senza mai fermare gli altri della stessa persona."""
    try:
        result = sync_account(bank_account)
    except (BankingError, PrivateKeyError) as exc:
        # Gia' scritto sul conto (last_error): l'utente lo vede nella sezione Banca.
        return Reading(bank_account, error=str(exc))
    except Exception:
        logger.exception("Lettura del conto %s non riuscita", bank_account.pk)
        return Reading(bank_account, error=_("errore imprevisto"))
    if result.get("skipped"):
        return Reading(bank_account, error=bank_account.last_error or result["skipped"])
    return Reading(
        bank_account,
        committed=result["committed"],
        drafted=result["drafted"],
        balance=result["balance"],
    )


@shared_task
def sync_user_accounts(user_id: str, bank_account_ids: list[str], today: str) -> dict:
    """Legge in fila i conti di una persona, poi manda un solo riepilogo."""
    user = get_user_model().objects.get(pk=user_id)
    accounts = (
        BankAccount.objects.filter(
            pk__in=bank_account_ids, connection__user=user, account__isnull=False
        )
        .select_related("connection__user", "account__tracker")
        .order_by("account__name")
    )
    with translation.override(user.language):
        readings = [_read(bank_account) for bank_account in accounts]
    notified = send_digest(user, readings, today=date.fromisoformat(today))
    return {"read": len(readings), "notified": notified}


@shared_task
def sync_all_bank_accounts(today=None) -> dict:
    """Ogni mattina: legge solo i conti a cui tocca (frequenza del tracker, default mensile)."""
    today = today or timezone.localdate()
    queued = 0
    by_user: dict[str, list[str]] = defaultdict(list)
    for bank_account in syncable_accounts():
        if is_due(bank_account, today):
            by_user[str(bank_account.connection.user_id)].append(str(bank_account.pk))
            queued += 1
    # Un consenso in scadenza avvisa anche chi oggi non ha niente da leggere.
    for connection in BankConnection.objects.filter(
        status=BankConnection.Status.ACTIVE, accounts__account__isnull=False
    ).distinct():
        if days_left(connection, today) in EXPIRY_NOTICE_DAYS:
            by_user.setdefault(str(connection.user_id), [])
    for user_id, ids in by_user.items():
        sync_user_accounts.delay(user_id, ids, today.isoformat())
    return {"queued": queued}
