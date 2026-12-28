from __future__ import annotations

from celery import shared_task
from django.core.cache import cache
from django.db import transaction

from apps.trackers.models import Tracker

from .models import Budget
from .services.alerts import check_budgets

# Registrare una bozza da 50 righe e' un controllo solo, non 50.
DELAY_SECONDS = 10


def _key(tracker_id) -> str:
    return f"budget-check:{tracker_id}"


def schedule_check(tracker_id) -> None:
    """Controlla i budget del tracker poco dopo il commit."""

    def enqueue():
        if cache.add(_key(tracker_id), 1, DELAY_SECONDS * 6):
            check_tracker_budgets.apply_async([str(tracker_id)], countdown=DELAY_SECONDS)

    transaction.on_commit(enqueue)


@shared_task
def check_tracker_budgets(tracker_id: str) -> int:
    # Prima si libera la chiave: una spesa che arriva adesso prenota un altro giro.
    cache.delete(_key(tracker_id))
    tracker = Tracker.objects.filter(pk=tracker_id, archived_at__isnull=True).first()
    if tracker is None or not Budget.objects.filter(tracker=tracker).exists():
        return 0
    return check_budgets(tracker)
