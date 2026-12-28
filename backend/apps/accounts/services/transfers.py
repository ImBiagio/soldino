"""Spostamenti fra conti della stessa persona (ADR 0029)."""

from __future__ import annotations

from decimal import Decimal

from django.db import transaction as db_transaction
from django.utils import timezone

from ..models import Account, AccountTransfer


def _bank_keeps_balance(account: Account) -> bool:
    """Il saldo lo scrive la banca: lo spostamento ci arriva da solo."""
    from apps.banking.models import BankAccount, BankConnection

    return (
        not account.is_investment
        and BankAccount.objects.filter(
            account=account,
            sync_balance=True,
            connection__status=BankConnection.Status.ACTIVE,
        ).exists()
    )


def _move(account: Account, amount: Decimal) -> None:
    account.current_balance += amount
    fields = ["current_balance", "balance_updated_at", "updated_at"]
    if account.is_investment:
        account.contributed += amount
        fields.append("contributed")
    account.balance_updated_at = timezone.now()
    account.save(update_fields=fields)


def _locked(transfer: AccountTransfer) -> dict:
    rows = Account.objects.select_for_update().filter(
        pk__in=[transfer.from_account_id, transfer.to_account_id]
    )
    return {account.pk: account for account in rows.order_by("pk")}


def _refresh_drafts(transfer: AccountTransfer) -> None:
    """Le bozze aperte dei due conti: la riga della banca e' questo spostamento?"""
    from apps.ingestion.models import StatementImport
    from apps.ingestion.services.transfers import refresh_own_transfers

    for statement in StatementImport.objects.filter(
        source=StatementImport.Source.BANK,
        status=StatementImport.Status.READY,
        account_id__in=[transfer.from_account_id, transfer.to_account_id],
    ).select_related("account", "tracker"):
        refresh_own_transfers(statement)


@db_transaction.atomic
def record_transfer(transfer: AccountTransfer) -> AccountTransfer:
    """Salva lo spostamento e aggiorna i saldi che nessuna banca aggiorna."""
    accounts = _locked(transfer)
    source, target = accounts[transfer.from_account_id], accounts[transfer.to_account_id]
    transfer.from_applied = not _bank_keeps_balance(source)
    transfer.to_applied = not _bank_keeps_balance(target)
    transfer.save()
    if transfer.from_applied:
        _move(source, -transfer.amount)
    if transfer.to_applied:
        _move(target, transfer.amount)
    _refresh_drafts(transfer)
    return transfer


@db_transaction.atomic
def undo_transfer(transfer: AccountTransfer) -> None:
    """Toglie lo spostamento e rimette i saldi che aveva cambiato."""
    accounts = _locked(transfer)
    if transfer.from_applied and (source := accounts.get(transfer.from_account_id)):
        _move(source, transfer.amount)
    if transfer.to_applied and (target := accounts.get(transfer.to_account_id)):
        _move(target, -transfer.amount)
    transfer.delete()
    _refresh_drafts(transfer)
