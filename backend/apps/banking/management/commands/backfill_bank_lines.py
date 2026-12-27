"""Rilegge i movimenti dalla banca e sistema quelli gia' importati.

Due cose che le letture vecchie non avevano:
- la descrizione originale della banca sulla riga (e nella nota del movimento,
  se e' vuota);
- la data della spesa: prima del 5/12/2026 si salvava quella di
  contabilizzazione, che per le carte arriva alcuni giorni dopo.

Senza ``--apply`` mostra soltanto cosa cambierebbe. Non crea e non cancella
movimenti, e non sposta una data che qualcuno ha gia' corretto a mano.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction as db_transaction

from apps.banking.services import sync
from apps.banking.services.enablebanking import BankingError
from apps.ingestion.models import StatementLine
from apps.trackers.models import Membership


class Command(BaseCommand):
    help = "Descrizione originale e data della spesa sui movimenti gia' letti dalla banca."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Scrive le modifiche.")

    def handle(self, *args, apply: bool = False, **options):
        for bank_account in sync.syncable_accounts():
            try:
                self._account(bank_account, apply)
            except BankingError as exc:
                self.stderr.write(f"{bank_account.connection.aspsp_name}: {exc}")

    @db_transaction.atomic
    def _account(self, bank_account, apply: bool) -> None:
        account = bank_account.account
        label = f"{bank_account.connection.aspsp_name} · {account.name} ({account.owner})"
        if not bank_account.sync_from:
            self.stdout.write(f"{label}: senza data di partenza, saltato")
            return
        client = sync.client_for(sync.require_app(bank_account.connection.user))
        raw = client.transactions(bank_account.uid, date_from=bank_account.sync_from.isoformat())
        rows = sync.number_twins([row for tx in raw if (row := sync.parse_transaction(tx))])
        by_id = {row["external_id"]: row for row in rows}
        opening = (
            Membership.objects.filter(tracker=account.tracker, user=account.owner)
            .values_list("opening_date", flat=True)
            .first()
        )
        lines = StatementLine.objects.filter(
            statement__account=account, external_id__in=list(by_id)
        ).select_related("transaction")
        described = moved = 0
        for line in lines:
            row = by_id[line.external_id]
            tx = line.transaction
            fields = []
            if not line.bank_description and row["description"]:
                line.bank_description = row["description"]
                fields.append("bank_description")
                described += 1
                if tx is not None and not tx.note:
                    tx.note = row["description"]
                    if apply:
                        tx.save(update_fields=["note", "updated_at"])
            # Solo se riga e movimento hanno ancora la data di contabilizzazione.
            stale = line.date == row["booked"] != row["date"]
            if stale and (tx is None or tx.date == row["booked"]):
                if tx is not None and opening and row["date"] < opening:
                    # Uscirebbe dal periodo contato: il saldo iniziale lo comprende gia'?
                    self.stdout.write(
                        f"  FERMO {row['booked']} -> {row['date']} {line.amount} {line.title[:50]}"
                        " (prima della data di partenza)"
                    )
                else:
                    self.stdout.write(
                        f"  DATA  {row['booked']} -> {row['date']} {line.amount} {line.title[:50]}"
                    )
                    moved += 1
                    line.date = row["date"]
                    fields.append("date")
                    if tx is not None:
                        tx.date = row["date"]
                        if apply:
                            tx.save()  # ricalcola anche l'impronta
            if fields and apply:
                line.save(update_fields=[*fields, "updated_at"])
        self.stdout.write(
            f"{label}: {len(rows)} dalla banca, {lines.count()} righe trovate, "
            f"{described} descrizioni, {moved} date" + ("" if apply else " (prova)")
        )
