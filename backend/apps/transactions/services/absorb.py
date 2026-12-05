"""Sottrarre o aggiungere un movimento a un altro (ADR 0023).

Caso reale (5/12/2026): Burger King 48,50 pagato da Biagio, Giacomo gli ridà
19,90 per la sua parte. La spesa vera di Biagio è 28,60: il rimborso si
sottrae dalla spesa e sparisce come movimento a sé. Al contrario una spesa
pagata in due volte (110,02 con carta + 19,90 con PayPal) si somma.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from apps.core.money import quantize

from ..models import Transaction
from .splits import sync_splits

# Il segno meno tipografico, come nell'anteprima del form: nella nota si legge meglio.
MINUS = "\u2212"


def absorb_preview(target: Transaction, source: Transaction):
    """L'importo che avrebbe ``target`` dopo aver assorbito ``source``.

    Stesso tipo si somma (due pezzi della stessa spesa), tipo opposto si
    sottrae (un rimborso da una spesa, una spesa da un'entrata).
    """
    sign = 1 if source.type == target.type else -1
    return sign, quantize(target.amount + sign * source.amount)


@db_transaction.atomic
def absorb(target: Transaction, source: Transaction) -> Transaction:
    """``target`` assorbe ``source``: cambia l'importo, ``source`` va nel cestino."""
    target = Transaction.objects.select_for_update().get(pk=target.pk)
    source = Transaction.objects.select_for_update().get(pk=source.pk)
    if source.pk == target.pk:
        raise ValidationError({"source": [_("Scegli un altro movimento.")]})
    if source.tracker_id != target.tracker_id:
        raise ValidationError({"source": [_("Il movimento e' di un altro tracker.")]})
    if source.paid_by_id != target.paid_by_id:
        # La riconciliazione e' per cassa e per persona: un rimborso incassato da
        # Serena non riduce una spesa pagata da Biagio.
        raise ValidationError(
            {"source": [_(
                "I due movimenti devono essere pagati o incassati dalla stessa persona."
            )]}
        )
    sign, amount = absorb_preview(target, source)
    if amount <= 0:
        raise ValidationError(
            {"source": [_(
                "Il risultato deve restare sopra zero: scegli un movimento piu' piccolo."
            )]}
        )

    # Le quote si riproporzionano sugli importi salvati, come quando si cambia
    # l'importo a mano senza toccare la divisione.
    items = [{"user": s.user_id, "share_pct": s.share_amount} for s in target.splits.all()]
    line = "{sign} {amount} {title} ({date})".format(
        sign="+" if sign > 0 else MINUS,
        amount=source.amount,
        title=source.title,
        date=date_format(source.date, "SHORT_DATE_FORMAT"),
    )
    target.amount = amount
    target.note = "\n".join(filter(None, [target.note.strip(), line]))
    target.save()
    sync_splits(target, items)
    source.delete()
    return target
