"""Ogni spesa scritta, da qualunque strada, fa ricontrollare i budget."""

from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.transactions.models import Transaction

from .models import QuickSpend
from .tasks import schedule_check


@receiver(post_save, sender=Transaction)
def transaction_saved(sender, instance, **kwargs):
    if instance.type == Transaction.Type.EXPENSE and instance.deleted_at is None:
        schedule_check(instance.tracker_id)


@receiver(post_save, sender=QuickSpend)
def quick_spend_saved(sender, instance, **kwargs):
    if instance.deleted_at is None:
        schedule_check(instance.budget.tracker_id)
