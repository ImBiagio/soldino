"""Giroconti fra i conti della stessa persona (ADR 0025).

Una ricarica da un conto all'altro arriva dalla banca due volte: un'uscita su
un conto e un'entrata sull'altro. Non e' ne' una spesa ne' un'entrata: le due
righe si riconoscono in coppia e si tolgono insieme dalle bozze.
"""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction as db_transaction

from apps.accounts.models import AccountTransfer

from ..models import StatementImport, StatementLine

# Un bonifico fra due banche puo' metterci qualche giorno (fine settimana compreso).
TRANSFER_DAYS = 4
OPPOSITE = {
    StatementLine.Type.EXPENSE: StatementLine.Type.INCOME,
    StatementLine.Type.INCOME: StatementLine.Type.EXPENSE,
}


def _open_lines():
    """Le righe ancora da decidere nelle bozze della banca in revisione."""
    return StatementLine.objects.filter(
        statement__source=StatementImport.Source.BANK,
        statement__status=StatementImport.Status.READY,
        statement__deleted_at__isnull=True,
        statement__account__isnull=False,
        transaction__isnull=True,
        settlement__isnull=True,
        type__in=list(OPPOSITE),
    )


def _matches(line: StatementLine, other: StatementLine) -> bool:
    return (
        other.type == OPPOSITE.get(line.type)
        and other.amount == line.amount
        and abs((other.date - line.date).days) <= TRANSFER_DAYS
    )


def _refresh_recorded(statement: StatementImport, lines: list[StatementLine]) -> int:
    """Collega le righe agli spostamenti gia' segnati a mano (ADR 0030).

    Stesso conto, stesso verso, stesso importo e pochi giorni di distanza. Uno
    spostamento prende una riga sola per lato.
    """
    changed = 0
    if not lines:
        return changed
    days = [line.date for line in lines]
    margin = timedelta(days=TRANSFER_DAYS)
    near = AccountTransfer.objects.filter(
        tracker=statement.tracker, date__range=(min(days) - margin, max(days) + margin)
    )
    recorded = {
        StatementLine.Type.EXPENSE: near.filter(
            from_account=statement.account, from_matched=False
        ),
        StatementLine.Type.INCOME: near.filter(to_account=statement.account, to_matched=False),
    }
    for kind, transfers in recorded.items():
        possible = sorted(
            (abs((transfer.date - line.date).days), index, str(transfer.pk), line, transfer)
            for index, line in enumerate(lines)
            if line.type == kind
            for transfer in transfers
            if transfer.amount == line.amount
            and abs((transfer.date - line.date).days) <= TRANSFER_DAYS
        )
        found: dict = {}
        for _distance, _index, _key, line, transfer in possible:
            if line.pk not in found and transfer not in found.values():
                found[line.pk] = transfer
        for line in lines:
            if line.type != kind:
                continue
            transfer = found.get(line.pk)
            if line.account_transfer_id != (transfer.pk if transfer else None):
                line.account_transfer = transfer
                line.save(update_fields=["account_transfer", "updated_at"])
                changed += 1
    return changed


def match_recorded_transfers(statement: StatementImport) -> int:
    """Solo gli spostamenti gia' segnati, senza cercare l'altra meta' nelle bozze."""
    return _refresh_recorded(statement, list(_open_lines().filter(statement=statement)))


def refresh_own_transfers(statement: StatementImport) -> int:
    """Accoppia le righe della bozza con l'altra meta' del giroconto.

    L'altra meta' sta nella bozza di un altro conto della stessa persona: tipo
    opposto, stesso importo, pochi giorni di distanza. Una riga sta in una
    coppia sola; fra piu' candidate vince la piu' vicina. Restituisce quante
    righe di questa bozza cambiano.
    """
    if (
        statement.source != StatementImport.Source.BANK
        or statement.status != StatementImport.Status.READY
        or statement.account is None
    ):
        return 0
    mine = list(_open_lines().filter(statement=statement).select_related("transfer_pair"))
    others = list(
        _open_lines()
        .filter(
            statement__tracker=statement.tracker,
            statement__account__owner=statement.account.owner,
        )
        .exclude(statement__account=statement.account)
        .order_by("date")
    )
    by_id = {other.pk: other for other in others}
    changed = _refresh_recorded(statement, mine)

    # Le coppie di prima valgono finche' le due righe si corrispondono ancora.
    for line in mine:
        partner = by_id.get(line.transfer_pair_id)
        if line.transfer_pair_id and not (
            partner
            and partner.transfer_pair_id == line.pk
            and line.account_transfer_id is None
            and _matches(line, partner)
        ):
            StatementLine.objects.filter(pk=line.transfer_pair_id, transfer_pair=line).update(
                transfer_pair=None
            )
            if partner:
                partner.transfer_pair_id = None
            line.transfer_pair = None
            line.save(update_fields=["transfer_pair", "updated_at"])
            changed += 1

    # Prima le coppie piu' vicine nel tempo: fra due ricariche uguali, ognuna
    # prende l'entrata arrivata subito dopo.
    possible = sorted(
        (
            (abs((other.date - line.date).days), line.date, index, line, other)
            for index, line in enumerate(mine)
            if not line.transfer_pair_id and not line.account_transfer_id
            for other in others
            if other.transfer_pair_id is None
            and other.account_transfer_id is None
            and _matches(line, other)
        ),
        key=lambda item: item[:3],
    )
    for _distance, _date, _index, line, partner in possible:
        if line.transfer_pair_id or partner.transfer_pair_id:
            continue
        line.transfer_pair = partner
        line.save(update_fields=["transfer_pair", "updated_at"])
        partner.transfer_pair_id = line.pk
        partner.save(update_fields=["transfer_pair", "updated_at"])
        changed += 1
    return changed


@db_transaction.atomic
def resolve_own_transfers(statement: StatementImport) -> int:
    """Toglie dalle bozze le due righe di ogni giroconto. Restituisce le coppie.

    Restano "gia' viste": non tornano alla prossima lettura. Una bozza rimasta
    vuota dall'altra parte si chiude da sola.
    """
    refresh_own_transfers(statement)
    recorded = list(
        _open_lines().filter(statement=statement, account_transfer__isnull=False)
        .select_related("account_transfer")
    )
    for line in recorded:
        side = "from_matched" if line.type == StatementLine.Type.EXPENSE else "to_matched"
        setattr(line.account_transfer, side, True)
        line.account_transfer.save(update_fields=[side, "updated_at"])
    StatementLine.objects.filter(pk__in=[line.pk for line in recorded]).hard_delete()
    pairs = list(
        _open_lines().filter(statement=statement, transfer_pair__isnull=False)
        .select_related("transfer_pair__statement")
    )
    emptied = {line.transfer_pair.statement for line in pairs}
    partner_ids = [line.transfer_pair_id for line in pairs]
    StatementLine.objects.filter(pk__in=[line.pk for line in pairs]).hard_delete()
    StatementLine.objects.filter(pk__in=partner_ids).hard_delete()
    for other in emptied:
        if not other.lines.exists():
            other.delete()
    return len(pairs) + len(recorded)

