from __future__ import annotations

from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from apps.trackers.models import Membership

from .models import Account, ReconciliationClosing


@shared_task
def close_month(today=None) -> dict:
    """Il primo del mese: salva lo scarto di ogni persona alla fine del mese prima.

    Fotografa i conti come sono in quel momento (l'ultima lettura della banca o
    l'ultimo saldo messo a mano). Una chiusura gia' fatta non si riscrive.
    """
    from apps.transactions.services.reports import reconcile_person

    today = today or timezone.localdate()
    closing_date = today.replace(day=1) - timedelta(days=1)
    created = 0
    memberships = Membership.objects.filter(
        tracker__archived_at__isnull=True,
        status=Membership.Status.ACTIVE,
        user__isnull=False,
    )
    for membership in memberships:
        # Senza conti non c'e' nulla da confrontare (es. un tracker per dividere una cena).
        if not Account.objects.filter(
            tracker_id=membership.tracker_id, owner_id=membership.user_id
        ).exists():
            continue
        figures = reconcile_person(membership)
        _closing, is_new = ReconciliationClosing.objects.get_or_create(
            tracker_id=membership.tracker_id,
            user_id=membership.user_id,
            date=closing_date,
            defaults={
                "expected_balance": figures.expected_balance,
                "available_balance": figures.available_balance,
                "delta": figures.delta,
            },
        )
        created += is_new
    return {"date": closing_date.isoformat(), "created": created}
