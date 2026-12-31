"""I posti di chi deve ancora entrare (ADR 0027).

Si dice quante persone fanno parte del tracker e le divisioni sono giuste da
subito: ogni persona che manca ha un *posto*, cioe' una membership attiva con un
utente segnaposto. Per quote, saldi e debiti e' un membro come gli altri. Quando
la persona entra dal link e dice chi e', il posto diventa suo, con tutto quello
che c'era scritto sopra (ADR 0035).

Un segnaposto sta in un solo tracker e non puo' fare login (nessuna password,
``is_active`` spento, email su un dominio che non esiste).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction as db_transaction
from django.utils.translation import gettext as _
from rest_framework import serializers

from apps.budgets.models import Budget
from apps.core.money import allocate, money_str
from apps.recurring.models import RecurringRule
from apps.transactions.models import Transaction, TransactionSplit
from apps.transactions.services.splits import sync_splits
from apps.users.models import PLACEHOLDER_DOMAIN

from .methods import active_memberships
from .models import Membership, Tracker

MAX_PEOPLE = 50
DEFAULT_WEIGHT = Decimal("50.00")


def lock_tracker(tracker) -> None:
    """Chi entra, esce o cambia il numero di persone passa uno alla volta: due
    ingressi insieme non prendono lo stesso posto."""
    Tracker.objects.select_for_update().get(pk=tracker.pk)


def free_places(tracker):
    return active_memberships(tracker).filter(is_placeholder=True).select_related("user")


def _placeholder_user(name: str):
    # Email data esplicita: ``User.save`` la vuole, ma non esce mai dall'API.
    return get_user_model().objects.create_user(
        f"posto-{uuid.uuid4().hex}@{PLACEHOLDER_DOMAIN}", None, display_name=name, is_active=False
    )


def add_place(tracker, *, name: str, weight: Decimal, role=Membership.Role.EDITOR) -> Membership:
    return Membership.objects.create(
        tracker=tracker,
        user=_placeholder_user(name),
        role=role,
        status=Membership.Status.ACTIVE,
        default_share_pct=weight,
        is_placeholder=True,
    )


@db_transaction.atomic
def set_people(tracker, people: int) -> None:
    """Porta il tracker a ``people`` persone, aggiungendo o togliendo posti."""
    lock_tracker(tracker)
    members = list(active_memberships(tracker).select_related("user"))
    real = sum(not m.is_placeholder for m in members)
    if people < real:
        raise serializers.ValidationError(
            {"people": _("Nel tracker ci sono gia' %(count)s persone.") % {"count": real}}
        )

    # Se finora pesano tutti uguale, anche chi manca pesa cosi'.
    weights = {m.default_share_pct for m in members}
    weight = weights.pop() if len(weights) == 1 else DEFAULT_WEIGHT
    names = {m.display_name for m in members}
    number = len(members)
    for _i in range(people - len(members)):
        number += 1
        while (name := _("Persona %(number)s") % {"number": number}) in names:
            number += 1
        names.add(name)
        add_place(tracker, name=name, weight=weight)

    # Si toglie dall'ultimo; chi ha gia' pagato qualcosa resta, se c'e' altro da togliere.
    excess = len(members) - people
    error = None
    for place in reversed([m for m in members if m.is_placeholder]):
        if excess <= 0:
            break
        try:
            remove_place(place)
            excess -= 1
        except serializers.ValidationError as exc:
            error = error or exc
    if excess > 0 and error is not None:
        raise error


def _related_fields(model):
    """Ogni colonna del database che punta a ``model``, storici compresi."""
    for relation in model._meta.get_fields(include_hidden=True):
        if relation.auto_created and (relation.one_to_many or relation.one_to_one):
            yield relation.related_model, relation.field


def _weights_without(rows: list[tuple[Decimal, Decimal]], index: int, total) -> list[Decimal]:
    """Pesi di chi resta. ``rows`` = (percentuale, importo) di ognuno.

    Le percentuali, se riproducono gli importi: 33,34/33,33/33,33 deve tornare
    50/50, non 50,01/49,99. Altrimenti (importi esatti) pesano gli importi.
    """
    pcts, amounts = [p for p, _a in rows], [a for _p, a in rows]
    faithful = sum(pcts) > 0 and allocate(total, pcts) == amounts
    weights = pcts if faithful else amounts
    return weights[:index] + weights[index + 1 :]


@db_transaction.atomic
def remove_place(place: Membership) -> None:
    """Toglie un posto: alla fine quella persona non viene.

    La sua parte delle spese gia' scritte passa agli altri, in proporzione alle
    loro quote. Se ha pagato o ricevuto qualcosa non si puo': i soldi sono di
    qualcuno.
    """
    user = place.user
    keep = {Membership, TransactionSplit, Budget}
    for model, field in _related_fields(get_user_model()):
        if model in keep or hasattr(model, "instance_type"):  # storici di simple_history
            continue
        if model._default_manager.filter(**{field.name: user}).exists():
            raise serializers.ValidationError(
                {"people": _("%(name)s ha gia' dei movimenti a suo nome: non si puo' togliere.")
                 % {"name": user.display_name}}
            )

    only_theirs = serializers.ValidationError(
        {"people": _("C'e' una spesa tutta di %(name)s: cambiala o eliminala prima di "
                     "togliere il posto.") % {"name": user.display_name}}
    )
    for tx in Transaction.objects.filter(
        tracker=place.tracker_id, splits__user=user, splits__deleted_at__isnull=True
    ).prefetch_related("splits"):
        splits = list(tx.splits.all())
        index = next(i for i, s in enumerate(splits) if s.user_id == user.pk)
        weights = _weights_without(
            [(s.share_pct, s.share_amount) for s in splits], index, tx.amount
        )
        others = splits[:index] + splits[index + 1 :]
        if sum(weights) <= 0:
            raise only_theirs
        sync_splits(
            tx,
            [{"user": s.user_id, "share_pct": w} for s, w in zip(others, weights, strict=True)],
        )

    for rule in RecurringRule.objects.filter(tracker=place.tracker_id):
        rows = rule.split_template or []
        remaining = [row for row in rows if str(row.get("user")) != str(user.pk)]
        if len(remaining) == len(rows):
            continue
        if any(row.get("share_amount") is not None for row in remaining):
            amounts = [Decimal(str(row["share_amount"])) for row in remaining]
            if sum(amounts) <= 0:
                raise only_theirs
            parts = allocate(rule.amount, amounts)
            remaining = [
                {**row, "share_amount": money_str(part)}
                for row, part in zip(remaining, parts, strict=True)
            ]
        elif sum(Decimal(str(row.get("share_pct") or 0)) for row in remaining) <= 0:
            raise only_theirs
        rule.split_template = remaining
        rule.save(update_fields=["split_template", "updated_at"])

    # Il suo budget personale non serve piu' a nessuno.
    Budget.objects.filter(tracker=place.tracker_id, user=user).delete()
    # L'utente segnaposto resta: lo storico dei movimenti lo nomina ancora.
    place.delete()


def _hand_over(tracker_id, placeholder, user) -> None:
    """Tutto cio' che era del segnaposto diventa di ``user``, poi il segnaposto sparisce."""
    for model, field in _related_fields(get_user_model()):
        # ``_base_manager``: anche le righe cancellate, o la chiave resterebbe appesa.
        model._base_manager.filter(**{field.name: placeholder}).update(**{field.name: user})
    for rule in RecurringRule.all_objects.filter(tracker_id=tracker_id):
        rows = rule.split_template or []
        if any(str(row.get("user")) == str(placeholder.pk) for row in rows):
            rule.split_template = [
                {**row, "user": str(user.pk)}
                if str(row.get("user")) == str(placeholder.pk)
                else row
                for row in rows
            ]
            rule.save(update_fields=["split_template", "updated_at"])
    placeholder.delete()


@db_transaction.atomic
def enter(tracker, user, *, invited: Membership | None = None, role=None, place_id=None):
    """``user`` entra nel tracker (ADR 0035).

    ``invited`` e' il suo invito in sospeso: entra come se stesso, col ruolo
    dell'invito, senza prendere posti. Altrimenti ``role`` e' quello del link e
    ``place_id`` il posto che ha scelto; senza posto e' una persona in piu'.
    Un posto non si prende mai di nascosto. Chi chiama ha gia' preso
    ``lock_tracker``.
    """
    place = free_places(tracker).filter(pk=place_id).first() if place_id else None
    if place_id and place is None:
        raise serializers.ValidationError(
            {"place": _("Questo posto e' gia' stato preso: scegline un altro.")}
        )

    membership = invited or Membership(tracker=tracker, invited_email=user.email, role=role)
    membership.user = user
    membership.status = Membership.Status.ACTIVE
    if place is not None:
        # Il peso e' quello del posto: le divisioni gia' fatte contavano su quello.
        membership.default_share_pct = place.default_share_pct
        created_at, placeholder = place.created_at, place.user
        place.delete()
        # Prima il segnaposto passa di mano (anche sulla membership appena
        # cancellata), poi nasce quella vera: mai due vive per la stessa persona.
        _hand_over(tracker.pk, placeholder, user)
    membership.save()
    if place is not None:
        # Stesso posto nell'ordine dei membri: colori e centesimo dispari non saltano.
        Membership.objects.filter(pk=membership.pk).update(created_at=created_at)
    return membership
