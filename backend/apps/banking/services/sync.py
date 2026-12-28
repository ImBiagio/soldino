"""Collegamento delle banche e sincronizzazione di saldo e movimenti (ADR 0013)."""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace

from django.conf import settings
from django.db import transaction as db_transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext as _

from apps.core.money import quantize
from apps.ingestion.models import StatementImport, StatementLine
from apps.ingestion.services.scan import commit_statement, draft_line, history_categories
from apps.ingestion.services.transfers import match_recorded_transfers
from apps.ingestion.tasks import suggest_statement_categories
from apps.trackers.models import Tracker

from ..models import BankAccount, BankConnection, BankingApp, SeenBankTransaction
from .crypto import decrypt, encrypt, load_private_key
from .enablebanking import BankingError, EnableBankingClient

logger = logging.getLogger(__name__)

# Il massimo che la PSD2 concede prima di rifare l'autenticazione forte.
MAX_CONSENT = timedelta(days=180)
# Ogni giro rilegge qualche giorno gia' visto: alcune banche contabilizzano in ritardo.
OVERLAP_DAYS = 5
DEFAULT_HISTORY_DAYS = 30
# Prima il disponibile, poi il contabile (ADR 0022): il disponibile toglie gia' i
# pagamenti con carta in attesa, che si segnano a mano (o a voce) appena fatti.
# E' il saldo che si vede nell'app della banca; col contabile la riconciliazione
# sballava della somma dei pagamenti in attesa (Hype, 5/12/2026: 183,01).
BALANCE_PREFERENCE = ["ITAV", "CLAV", "XPCD", "ITBD", "CLBD", "OPBD", "OTHR"]


def callback_url() -> str:
    """L'URL di ritorno dalla banca: va aggiunto all'applicazione Enable Banking."""
    return f"{settings.FRONTEND_BASE_URL.rstrip('/')}/banca/callback"


def client_for(app: BankingApp) -> EnableBankingClient:
    return EnableBankingClient(str(app.app_id), decrypt(app.private_key))


def require_app(user) -> BankingApp:
    app = BankingApp.objects.filter(user=user).first()
    if app is None:
        raise BankingError(_("Prima configura la tua applicazione Enable Banking."))
    return app


# --------------------------------------------------------------- applicazione --


def save_app(user, *, app_id: str, pem: bytes, client_class=None) -> BankingApp:
    """Verifica application ID e chiave con ``GET /application``, poi li salva."""
    key = load_private_key(pem)
    info = (client_class or EnableBankingClient)(app_id, key).application()
    redirect_urls = info.get("redirect_urls") or []
    if callback_url() not in redirect_urls:
        raise BankingError(
            _(
                "L'applicazione non ha %(url)s tra gli URL di ritorno (Redirect URLs): "
                "aggiungilo nel pannello di Enable Banking e riprova."
            )
            % {"url": callback_url()}
        )
    app, _created = BankingApp.all_objects.update_or_create(
        user=user,
        defaults={
            "app_id": app_id,
            "private_key": encrypt(key),
            "name": info.get("name") or "",
            "environment": info.get("environment") or "",
            "active": bool(info.get("active")),
            "redirect_urls": redirect_urls,
            "verified_at": timezone.now(),
            "deleted_at": None,
        },
    )
    return app


# ---------------------------------------------------------------- collegamento --


def start_connection(
    user, tracker, *, aspsp_name: str, country: str, logo: str = "", max_validity: int | None = None
) -> tuple[BankConnection, str]:
    """Apre l'autorizzazione presso la banca; restituisce l'URL dove mandare l'utente."""
    app = require_app(user)
    validity = MAX_CONSENT
    if max_validity:
        validity = min(validity, timedelta(seconds=int(max_validity)))
    # Un minuto di margine: alcune banche rifiutano la scadenza massima esatta.
    valid_until = timezone.now() + validity - timedelta(minutes=1)
    connection = BankConnection.objects.create(
        user=user,
        tracker=tracker,
        aspsp_name=aspsp_name,
        aspsp_country=country,
        aspsp_logo=logo[:500],
        state=secrets.token_urlsafe(32),
    )
    try:
        auth = client_for(app).start_auth(
            aspsp_name=aspsp_name,
            country=country,
            valid_until=valid_until.isoformat(),
            state=connection.state,
            redirect_url=callback_url(),
        )
    except BankingError as exc:
        connection.status = BankConnection.Status.FAILED
        connection.error = str(exc)
        connection.save(update_fields=["status", "error", "updated_at"])
        raise
    return connection, auth["url"]


def _account_name(raw: dict) -> str:
    return (raw.get("name") or raw.get("product") or raw.get("details") or "").strip()[:140]


@db_transaction.atomic
def complete_connection(user, *, code: str, state: str) -> BankConnection:
    """Ritorno dalla banca: scambia il codice con la sessione e ne salva i conti."""
    connection = (
        BankConnection.objects.select_for_update()
        .filter(user=user, state=state)
        .first()
    )
    if connection is None:
        raise BankingError(_("Collegamento non trovato: riparti dalla sezione Banca."))
    if connection.status != BankConnection.Status.PENDING:
        return connection  # ricarica della pagina di ritorno: gia' fatto

    session = client_for(require_app(user)).create_session(code)
    connection.session_id = session.get("session_id", "")
    valid_until = parse_datetime((session.get("access") or {}).get("valid_until") or "")
    connection.valid_until = valid_until
    connection.status = BankConnection.Status.ACTIVE
    connection.error = ""
    connection.save()

    for raw in session.get("accounts") or []:
        account = BankAccount.objects.create(
            connection=connection,
            uid=raw.get("uid", ""),
            identification_hash=raw.get("identification_hash") or "",
            iban=((raw.get("account_id") or {}).get("iban") or "")[:34],
            name=_account_name(raw),
            currency=(raw.get("currency") or "EUR")[:3],
        )
        _carry_over(account)
    return connection


def _carry_over(account: BankAccount) -> None:
    """Rinnovo del consenso: lo stesso conto riprende abbinamento e impostazioni."""
    if not account.identification_hash:
        return
    previous = (
        BankAccount.objects.filter(
            connection__user=account.connection.user,
            identification_hash=account.identification_hash,
            account__isnull=False,
        )
        .exclude(connection=account.connection)
        .select_related("connection")
        .order_by("-created_at")
        .first()
    )
    if previous is None:
        return
    for field in ("account_id", "auto_commit", "sync_balance", "sync_from", "synced_until"):
        setattr(account, field, getattr(previous, field))
    account.save()
    previous.account = None
    previous.save(update_fields=["account", "updated_at"])
    old = previous.connection
    if not old.accounts.filter(account__isnull=False).exists():
        old.status = BankConnection.Status.REPLACED
        old.save(update_fields=["status", "updated_at"])


def disconnect(connection: BankConnection) -> None:
    """Revoca la sessione presso Enable Banking (se si puo') e toglie il collegamento."""
    if connection.session_id and connection.status == BankConnection.Status.ACTIVE:
        try:
            client_for(require_app(connection.user)).delete_session(connection.session_id)
        except BankingError:
            logger.info("Sessione %s gia' chiusa o non revocabile", connection.pk)
    connection.accounts.update(account=None)
    connection.delete()


# ----------------------------------------------------------- sincronizzazione --


def _amount(raw: dict) -> Decimal | None:
    try:
        return quantize(Decimal(str((raw or {}).get("amount"))))
    except (InvalidOperation, ValueError, TypeError):
        return None


# I tipi di saldo che tolgono gia' i pagamenti in attesa.
AVAILABLE_TYPES = {"ITAV", "CLAV", "XPCD"}


def pick_balance_entry(balances: list[dict], currencies: tuple[str, ...] = ()) -> dict | None:
    """Il saldo da mostrare: prima nella valuta del conto (o del tracker), poi per tipo.

    PayPal restituisce un saldo per valuta (EUR, USD...) tutti dello stesso tipo.
    """
    same = [
        b for b in balances if (b.get("balance_amount") or {}).get("currency") in currencies
    ]
    balances = same or balances
    by_type: dict = {}
    for b in balances:
        by_type.setdefault(b.get("balance_type"), b)
    for kind in BALANCE_PREFERENCE:
        if kind in by_type:
            return by_type[kind]
    return balances[0] if balances else None


def pick_balance(balances: list[dict], currencies: tuple[str, ...] = ()) -> Decimal | None:
    entry = pick_balance_entry(balances, currencies)
    return _amount(entry.get("balance_amount")) if entry else None


def pending_movements(raw: list[dict]) -> tuple[Decimal, int]:
    """Somma (col segno) e numero dei movimenti che la banca ha ancora in attesa."""
    total, count = Decimal("0.00"), 0
    for tx in raw:
        if tx.get("status") != "PDNG":
            continue
        amount = _amount(tx.get("transaction_amount"))
        if not amount:
            continue
        credit = tx.get("credit_debit_indicator") == "CRDT" or (
            tx.get("credit_debit_indicator") is None and amount > 0
        )
        total += abs(amount) if credit else -abs(amount)
        count += 1
    return quantize(total), count


def external_id(tx: dict) -> str:
    """L'id del movimento presso la banca, o un'impronta stabile se non c'e'."""
    for key in ("entry_reference", "transaction_id"):
        if tx.get(key):
            return str(tx[key])[:128]
    parts = [
        tx.get("booking_date") or tx.get("value_date") or "",
        str((tx.get("transaction_amount") or {}).get("amount") or ""),
        tx.get("credit_debit_indicator") or "",
        " ".join(tx.get("remittance_information") or []),
        ((tx.get("creditor") or {}).get("name") or ""),
        ((tx.get("debtor") or {}).get("name") or ""),
    ]
    return "h:" + hashlib.sha256("|".join(parts).encode()).hexdigest()[:40]


def number_twins(rows: list[dict]) -> list[dict]:
    """Due movimenti identici nello stesso giorno restano due.

    Senza riferimento della banca l'id e' un'impronta di data, importo e
    descrizione: due addebiti uguali (es. due biglietti Trenitalia da 7,60 lo
    stesso giorno) davano la stessa impronta e il secondo veniva scartato come
    gia' visto. Il primo tiene l'impronta di sempre, cosi' i movimenti gia' letti
    non tornano; dal secondo si aggiunge ``:2``, ``:3``... Sono interscambiabili,
    quindi conta solo quanti sono, non l'ordine in cui la banca li manda.
    """
    counts: dict[str, int] = {}
    for row in rows:
        eid = row["external_id"]
        if not eid.startswith("h:"):
            continue
        counts[eid] = counts.get(eid, 0) + 1
        if counts[eid] > 1:
            row["external_id"] = f"{eid}:{counts[eid]}"
    return rows


def parse_transaction(tx: dict) -> dict | None:
    """Da movimento Enable Banking a riga: ``None`` se non e' contabilizzato o leggibile."""
    if tx.get("status") not in (None, "BOOK"):
        return None  # i PDNG cambiano ancora importo e descrizione
    dates = {key: _date(tx.get(key)) for key in ("transaction_date", "value_date", "booking_date")}
    booked = dates["booking_date"] or dates["value_date"] or dates["transaction_date"]
    if booked is None:
        return None
    # La data del movimento e' quella in cui si e' speso, non quella della
    # contabilizzazione: Hype contabilizza i pagamenti con carta 1-3 giorni dopo
    # e manda il giorno vero in value_date (transaction_date vuota). La
    # contabilizzazione resta in "booked": e' quella su cui la banca filtra e
    # su cui si fermano sync_from e synced_until.
    when = dates["transaction_date"] or min(filter(None, [dates["value_date"], booked]))
    signed = _amount(tx.get("transaction_amount"))
    if not signed:
        return None
    indicator = tx.get("credit_debit_indicator")
    kind = "income" if indicator == "CRDT" or (indicator is None and signed > 0) else "expense"
    title, description, counterparty = describe(tx, kind)
    return {"date": when, "booked": booked, "title": title, "amount": abs(signed), "type": kind,
            "external_id": external_id(tx), "description": description,
            "counterparty": counterparty, "direct_debit": is_direct_debit(tx, description)}


# Come Hype scrive un pagamento con carta e un bonifico ricevuto: il prefisso non
# dice nulla, e nel bonifico la causale viene dopo il nome di chi paga.
CARD_PREFIX = "PAGAMENTO PRESSO "
TRANSFER_PREFIX = "HAI RICEVUTO UN BONIFICO DA "
PAYPAL_RE = re.compile(r"^PAYPAL\s*\*\s*", re.IGNORECASE)
# Il codice di un addebito diretto: i primi caratteri sono il mandato, uguali
# ogni mese; il resto (data e progressivo) cambia.
CODE_RE = re.compile(r"[A-Z0-9]{20,}")
MANDATE_LENGTH = 16


def describe(tx: dict, kind: str) -> tuple[str, str, str]:
    """Titolo leggibile, descrizione originale della banca e nome della controparte.

    La descrizione originale resta nella nota del movimento: il titolo si puo'
    ripulire (o cambiare a mano) senza perdere quello che ha scritto la banca.
    """
    counterparty = (tx.get("creditor") if kind == "expense" else tx.get("debtor")) or {}
    name = " ".join((counterparty.get("name") or "").split())
    remittance = " ".join(" ".join(tx.get("remittance_information") or []).split())
    description = remittance or name or " ".join((tx.get("note") or "").split())

    text = remittance
    transfer = text.upper().startswith(TRANSFER_PREFIX)
    if transfer:
        text = text[len(TRANSFER_PREFIX):]
    elif text.upper().startswith(CARD_PREFIX):
        text = text[len(CARD_PREFIX):]
        if match := PAYPAL_RE.match(text):
            # Il nome resta nel titolo: serve a riconoscere il doppione col conto PayPal.
            text = f"{text[match.end():]} (PayPal)"

    if name and transfer and text.upper().startswith(name.upper()):
        title = name + text[len(name):]  # nome come lo scrive la banca + causale
    else:
        title = name or text or description or "Movimento"
    return title[:255], description, name


def is_direct_debit(tx: dict, description: str) -> bool:
    code = ((tx.get("bank_transaction_code") or {}).get("code") or "").lower()
    return code == "sdd" or "SDD" in description.upper().split()


def mandate_key(description: str) -> str | None:
    """La parte di un addebito diretto che non cambia da un mese all'altro."""
    text = " ".join(description.upper().split())
    if not CODE_RE.search(text):
        return None
    return CODE_RE.sub(lambda match: match.group()[:MANDATE_LENGTH], text)


def remember_titles(account, rows: list[dict]) -> None:
    """Un addebito diretto riprende il titolo scelto l'ultima volta.

    La banca manda solo il proprio nome e il codice del mandato ("CARACCIOLO
    BIAGIO I13003D45..."): chi incassa non c'e'. Lo sa chi ha gia' rinominato
    lo stesso addebito il mese prima.
    """
    wanted = {
        key: row
        for row in rows
        if row.get("direct_debit") and (key := mandate_key(row["description"]))
    }
    if not wanted:
        return
    known = (
        StatementLine.objects.filter(statement__account=account, transaction__isnull=False)
        .exclude(bank_description="")
        .select_related("transaction")
        .order_by("-date")[:500]
    )
    for line in known:
        key = mandate_key(line.bank_description)
        if key in wanted and line.transaction is not None:
            wanted.pop(key)["title"] = line.transaction.title
            if not wanted:
                return


def _date(raw) -> date | None:
    try:
        return date.fromisoformat(str(raw)[:10]) if raw else None
    except ValueError:
        return None


def _open_draft(bank_account: BankAccount) -> StatementImport:
    """La bozza ancora da rivedere del conto, o una nuova: una sola per conto."""
    account = bank_account.account
    draft = StatementImport.objects.filter(
        source=StatementImport.Source.BANK, account=account, status=StatementImport.Status.READY
    ).first()
    if draft:
        return draft
    return _new_import(bank_account)


def _new_import(bank_account: BankAccount) -> StatementImport:
    account = bank_account.account
    return StatementImport.objects.create(
        tracker=account.tracker,
        source=StatementImport.Source.BANK,
        uploaded_by=bank_account.connection.user,
        filename=f"{bank_account.connection.aspsp_name} · {account.name}"[:255],
        account=account,
        default_payer=account.owner,
        status=StatementImport.Status.READY,
    )


def _append(statement: StatementImport, rows: list[dict], history) -> None:
    start = (statement.lines.order_by("-position").values_list("position", flat=True).first()
             or 0) + 1
    lines = [
        draft_line(
            statement,
            position=start + i,
            when=row["date"],
            title=row["title"],
            amount=row["amount"],
            kind=row["type"],
            history=history,
            external_id=row["external_id"],
            description=row.get("description", ""),
            aliases=(row.get("description", ""), row.get("counterparty", "")),
        )
        for i, row in enumerate(rows)
    ]
    StatementLine.objects.bulk_create(lines)
    dates = [row["date"] for row in rows]
    statement.period_start = min([*dates, *filter(None, [statement.period_start])])
    statement.period_end = max([*dates, *filter(None, [statement.period_end])])
    statement.save(update_fields=["period_start", "period_end", "updated_at"])


def sync_account(bank_account: BankAccount, *, today: date | None = None) -> dict:
    """Un giro su un conto: saldo, movimenti nuovi, bozza o registrazione automatica."""
    today = today or timezone.localdate()
    connection = bank_account.connection
    account = bank_account.account
    if account is None:
        return {"skipped": _("non abbinato")}
    if not connection.is_usable:
        # Anche dal worker (giro programmato): li' resta nella lingua di default.
        bank_account.last_error = _(
            "Il consenso della banca e' scaduto: rinnova il collegamento."
        )
        bank_account.save(update_fields=["last_error", "updated_at"])
        if connection.status == BankConnection.Status.ACTIVE:
            connection.status = BankConnection.Status.EXPIRED
            connection.save(update_fields=["status", "updated_at"])
        return {"skipped": _("consenso scaduto")}

    try:
        client = client_for(require_app(connection.user))
        entry = pick_balance_entry(
            client.balances(bank_account.uid),
            (bank_account.currency, account.tracker.currency),
        )
        balance = _amount(entry.get("balance_amount")) if entry else None
        if balance is not None:
            bank_account.balance_available = entry.get("balance_type") in AVAILABLE_TYPES
        if bank_account.synced_until:
            date_from = bank_account.synced_until - timedelta(days=OVERLAP_DAYS)
        else:
            date_from = bank_account.sync_from or today - timedelta(days=DEFAULT_HISTORY_DAYS)
        raw = client.transactions(bank_account.uid, date_from=date_from.isoformat())
    except BankingError as exc:
        # Dal worker il messaggio e' nella lingua di default (vedi BankingError).
        bank_account.last_error = str(exc)
        bank_account.save(update_fields=["last_error", "updated_at"])
        if exc.session_lost:
            connection.status = BankConnection.Status.EXPIRED
            connection.save(update_fields=["status", "updated_at"])
        raise

    return _store(bank_account, balance=balance, raw=raw, date_from=date_from)


def apply_bank_balance(bank_account: BankAccount) -> None:
    """Porta sul conto di Soldino l'ultimo saldo letto dalla banca."""
    account = bank_account.account
    if account is None or bank_account.bank_balance is None:
        return
    if account.is_investment:
        return  # la banca da' solo la liquidita', non il valore dei titoli (ADR 0029)
    account.current_balance = bank_account.bank_balance
    account.balance_updated_at = bank_account.bank_balance_at or timezone.now()
    account.save(update_fields=["current_balance", "balance_updated_at", "updated_at"])


@db_transaction.atomic
def _store(bank_account: BankAccount, *, balance, raw: list[dict], date_from: date) -> dict:
    account = bank_account.account
    now = timezone.now()
    bank_account.pending_amount, bank_account.pending_count = pending_movements(raw)
    bank_account.save(
        update_fields=["pending_amount", "pending_count", "balance_available", "updated_at"]
    )
    if balance is not None:
        bank_account.bank_balance = balance
        bank_account.bank_balance_at = now
        bank_account.save(update_fields=["bank_balance", "bank_balance_at", "updated_at"])
        # Con "Saldo dalla banca" spento (es. Illimity senza il deposito) la banca
        # resta solo come riferimento.
        if bank_account.sync_balance:
            apply_bank_balance(bank_account)

    rows = number_twins([row for tx in raw if (row := parse_transaction(tx))])
    # Prima di sync_from non si importa nulla, anche se la banca lo restituisce. Si
    # confronta la contabilizzazione: un pagamento fatto il giorno prima e
    # contabilizzato dopo l'ultima lettura deve entrare.
    if bank_account.sync_from:
        rows = [row for row in rows if row["booked"] >= bank_account.sync_from]
    seen = set(
        SeenBankTransaction.objects.filter(
            account=account, external_id__in=[row["external_id"] for row in rows]
        ).values_list("external_id", flat=True)
    )
    fresh, unique = [], set()
    for row in sorted(rows, key=lambda r: r["date"]):
        if row["external_id"] in seen or row["external_id"] in unique:
            continue
        unique.add(row["external_id"])
        fresh.append(row)
    SeenBankTransaction.objects.bulk_create(
        [SeenBankTransaction(account=account, external_id=row["external_id"]) for row in fresh],
        ignore_conflicts=True,
    )

    committed = drafted = 0
    if fresh:
        remember_titles(account, fresh)
        history = history_categories(account.tracker)
        if bank_account.auto_commit:
            committed, drafted, draft = _auto_commit(bank_account, fresh, history)
        else:
            draft = _open_draft(bank_account)
            _append(draft, fresh, history)
            drafted = len(fresh)
        if draft is not None:
            # Le righe in attesa: dove lo storico non basta la categoria la propone
            # l'AI (cornhub), come nella lettura dell'estratto conto. Dopo il commit e
            # fuori dalla richiesta: "Sincronizza ora" non aspetta il modello.
            db_transaction.on_commit(
                lambda: suggest_statement_categories.delay(str(draft.pk))
            )

    if rows:
        bank_account.synced_until = max(row["booked"] for row in rows)
    bank_account.last_synced_at = now
    bank_account.last_error = ""
    bank_account.save(update_fields=["synced_until", "last_synced_at", "last_error", "updated_at"])
    return {
        "balance": balance,
        "committed": committed,
        "drafted": drafted,
        # Letti dalla banca ma gia' visti prima: non tornano in bozza.
        "already_seen": len(rows) - len(fresh),
    }


def _auto_commit(
    bank_account: BankAccount, rows: list[dict], history
) -> tuple[int, int, StatementImport | None]:
    """Registra subito le righe; i possibili doppioni restano in bozza da rivedere.

    Restituisce registrate, in bozza e la bozza (se ne e' rimasta una).
    """
    statement = _new_import(bank_account)
    _append(statement, rows, history)
    match_recorded_transfers(statement)
    # Un doppione o uno spostamento gia' segnato fra i propri conti: decide la persona.
    doubtful = list(
        statement.lines.filter(
            Q(duplicate_of__isnull=False) | Q(account_transfer__isnull=False)
        )
    )
    draft = None
    if doubtful:
        draft = _open_draft_excluding(bank_account, statement)
        start = (draft.lines.order_by("-position").values_list("position", flat=True).first()
                 or 0) + 1
        for i, line in enumerate(doubtful):
            line.statement = draft
            line.position = start + i
            line.save(update_fields=["statement", "position", "updated_at"])
        dates = [line.date for line in doubtful]
        draft.period_start = min([*dates, *filter(None, [draft.period_start])])
        draft.period_end = max([*dates, *filter(None, [draft.period_end])])
        draft.save(update_fields=["period_start", "period_end", "updated_at"])
    if statement.lines.exists():
        commit_statement(statement, SimpleNamespace(user=bank_account.connection.user))
    else:
        statement.delete(hard=True)
    return len(rows) - len(doubtful), len(doubtful), draft


def _open_draft_excluding(bank_account: BankAccount, current: StatementImport) -> StatementImport:
    draft = (
        StatementImport.objects.filter(
            source=StatementImport.Source.BANK,
            account=bank_account.account,
            status=StatementImport.Status.READY,
        )
        .exclude(pk=current.pk)
        .first()
    )
    return draft or _new_import(bank_account)


def syncable_accounts():
    return BankAccount.objects.filter(
        account__isnull=False,
        connection__status=BankConnection.Status.ACTIVE,
        account__tracker__archived_at__isnull=True,
    ).select_related("connection", "account", "account__tracker")


def is_due(bank_account: BankAccount, today: date) -> bool:
    """Tocca alla sincronizzazione programmata, secondo il tracker (default mensile).

    - ogni giorno: se oggi non si e' ancora letto;
    - ogni settimana: se non si e' letto da lunedi';
    - ogni mese: se non si e' letto dal primo del mese: il giro del 1° porta
      tutto il mese appena chiuso, come un estratto conto;
    - mai ("manual"): mai, nemmeno la prima volta. Si legge solo a mano.
    "Sincronizza ora" conta come lettura: sposta il giro successivo.
    """
    frequency = bank_account.account.tracker.bank_sync_frequency
    if frequency == Tracker.BankSync.MANUAL:
        return False
    if bank_account.last_synced_at is None:
        return True
    last = timezone.localdate(bank_account.last_synced_at)
    if frequency == Tracker.BankSync.DAILY:
        start = today
    elif frequency == Tracker.BankSync.WEEKLY:
        start = today - timedelta(days=today.weekday())
    else:
        start = today.replace(day=1)
    return last < start


def release_draft(statement: StatementImport) -> int:
    """"Scarta" su una bozza della banca: i suoi movimenti tornano al giro dopo.

    Una riga tolta dalla revisione resta ignorata per sempre; scartare tutta la
    bozza vuol dire "non adesso", non "mai". Le righe gia' registrate restano viste.
    """
    if statement.source != StatementImport.Source.BANK or statement.account_id is None:
        return 0
    ids = [
        line.external_id
        for line in statement.lines.all()
        if line.external_id and line.transaction_id is None and line.settlement_id is None
    ]
    deleted, _by_model = SeenBankTransaction.objects.filter(
        account_id=statement.account_id, external_id__in=ids
    ).delete()
    # I giri successivi ripartono da qualche giorno prima dell'ultima data letta:
    # senza tornare a sync_from, i movimenti piu' vecchi della bozza non
    # verrebbero piu' richiesti alla banca.
    BankAccount.objects.filter(account_id=statement.account_id).update(synced_until=None)
    return deleted
