from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.banking.models import BankAccount, BankConnection, BankingApp, SeenBankTransaction
from apps.banking.services import sync as sync_service
from apps.banking.services.crypto import decrypt, encrypt
from apps.banking.services.enablebanking import BankingError, EnableBankingClient
from apps.banking.services.sync import callback_url, parse_transaction, pick_balance
from apps.conftest import AccountFactory, CategoryFactory, UserFactory
from apps.ingestion.models import StatementImport
from apps.transactions.models import Transaction

pytestmark = pytest.mark.django_db
D = Decimal
APP_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


@pytest.fixture(scope="module")
def pem() -> bytes:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )


class FakeClient:
    """Enable Banking finto: registra le chiamate e risponde con dati fissi."""

    def __init__(self, app_id=APP_ID, private_key=b"", **kwargs):
        self.app_id = app_id
        self.redirect_urls = [callback_url()]
        self.balances_data = [
            {"balance_type": "ITAV", "balance_amount": {"amount": "999.00", "currency": "EUR"}},
            {"balance_type": "CLBD", "balance_amount": {"amount": "1234.56", "currency": "EUR"}},
        ]
        self.transactions_data: list[dict] = []
        self.calls: list[tuple] = []

    def application(self):
        return {"name": "Soldino", "environment": "PRODUCTION", "active": True,
                "redirect_urls": self.redirect_urls}

    def start_auth(self, **kwargs):
        self.calls.append(("auth", kwargs))
        return {"url": "https://banca.example/autorizza", "authorization_id": "x"}

    def create_session(self, code):
        self.calls.append(("session", code))
        return {
            "session_id": "sess-1",
            "access": {"valid_until": (timezone.now() + timedelta(days=180)).isoformat()},
            "accounts": [
                {"uid": "uid-1", "identification_hash": "hash-1", "name": "Conto BBVA",
                 "currency": "EUR", "account_id": {"iban": "IT60X0542811101000000123456"}},
            ],
        }

    def delete_session(self, session_id):
        self.calls.append(("delete", session_id))

    def balances(self, uid):
        return self.balances_data

    def transactions(self, uid, *, date_from):
        self.calls.append(("transactions", date_from))
        return self.transactions_data


def tx(ref, amount, indicator="DBIT", day="2026-10-10", status="BOOK", **extra):
    return {
        "entry_reference": ref,
        "transaction_amount": {"amount": amount, "currency": "EUR"},
        "credit_debit_indicator": indicator,
        "status": status,
        "booking_date": day,
        **extra,
    }


@pytest.fixture
def fake():
    client = FakeClient()
    with mock.patch.object(sync_service, "client_for", return_value=client):
        yield client


@pytest.fixture
def app(user, pem):
    return BankingApp.objects.create(user=user, app_id=APP_ID, private_key=encrypt(pem))


@pytest.fixture
def linked(user, tracker, app):
    """Un conto in banca gia' collegato e abbinato a un conto di Soldino."""
    account = AccountFactory(tracker=tracker, owner=user, name="BBVA")
    connection = BankConnection.objects.create(
        user=user, tracker=tracker, aspsp_name="BBVA", aspsp_country="IT", state="s",
        session_id="sess-1", status=BankConnection.Status.ACTIVE,
        valid_until=timezone.now() + timedelta(days=100),
    )
    return BankAccount.objects.create(
        connection=connection, uid="uid-1", identification_hash="hash-1", account=account,
        sync_from=date(2026, 10, 1),
    )


# ------------------------------------------------------------------- chiave --


def test_la_chiave_si_cifra_e_si_decifra(pem):
    token = encrypt(pem)
    assert pem not in token
    assert decrypt(token) == pem


def test_il_jwt_e_firmato_con_kid_e_audience(pem):
    client = EnableBankingClient(APP_ID, pem)
    token = client._token()
    assert jwt.get_unverified_header(token)["kid"] == APP_ID
    public = serialization.load_pem_private_key(pem, None).public_key()
    claims = jwt.decode(token, public, algorithms=["RS256"], audience="api.enablebanking.com")
    assert claims["iss"] == "enablebanking.com"
    assert claims["exp"] - claims["iat"] == 3600


def test_carica_app_verifica_e_non_restituisce_la_chiave(api, user, pem):
    with mock.patch.object(sync_service, "EnableBankingClient", FakeClient):
        response = api(user).put(
            reverse("banking-app"),
            {"app_id": APP_ID, "key": SimpleUploadedFile(f"{APP_ID}.pem", pem)},
            format="multipart",
        )
    assert response.status_code == 200, response.data
    assert response.data["configured"] is True
    assert response.data["app"]["name"] == "Soldino"
    assert "private_key" not in response.data["app"]
    saved = BankingApp.objects.get(user=user)
    assert decrypt(saved.private_key).startswith(b"-----BEGIN PRIVATE KEY-----")


def test_carica_app_rifiuta_file_che_non_e_una_chiave(api, user):
    response = api(user).put(
        reverse("banking-app"),
        {"app_id": APP_ID, "key": SimpleUploadedFile("x.pem", b"non sono una chiave")},
        format="multipart",
    )
    assert response.status_code == 400
    assert "PEM" in response.data["detail"]


def test_carica_app_pretende_l_url_di_ritorno(user, pem):
    class NoRedirect(FakeClient):
        def application(self):
            return {**super().application(), "redirect_urls": ["https://altro.example"]}

    with pytest.raises(BankingError, match="banca/callback"):
        sync_service.save_app(user, app_id=APP_ID, pem=pem, client_class=NoRedirect)
    assert not BankingApp.objects.exists()


def test_stato_senza_app(api, user):
    response = api(user).get(reverse("banking-app"))
    assert response.data == {"configured": False, "callback_url": callback_url(), "app": None}


# -------------------------------------------------------------- collegamento --


def test_collegamento_completo(api, user, tracker, app, fake):
    start = api(user).post(
        reverse("bankconnection-list", args=[tracker.pk]),
        {"aspsp_name": "BBVA", "country": "IT", "max_validity": 90 * 86400},
        format="json",
    )
    assert start.status_code == 201, start.data
    assert start.data["url"] == "https://banca.example/autorizza"
    auth = fake.calls[0][1]
    assert auth["redirect_url"] == callback_url()
    connection = BankConnection.objects.get(pk=start.data["id"])
    assert connection.status == BankConnection.Status.PENDING

    done = api(user).post(
        reverse("banking-complete"), {"code": "abc", "state": connection.state}, format="json"
    )
    assert done.status_code == 200, done.data
    assert done.data["status"] == "active"
    assert done.data["accounts"][0]["name"] == "Conto BBVA"
    assert done.data["accounts"][0]["iban"].startswith("IT60")

    # Ricaricare la pagina di ritorno non rifa' la sessione.
    again = api(user).post(
        reverse("banking-complete"), {"code": "abc", "state": connection.state}, format="json"
    )
    assert again.status_code == 200
    assert [c for c in fake.calls if c[0] == "session"] == [("session", "abc")]


def test_state_di_un_altro_utente_non_vale(api, user, other_user, tracker, app, fake):
    connection = BankConnection.objects.create(
        user=user, tracker=tracker, aspsp_name="BBVA", aspsp_country="IT", state="segreto"
    )
    response = api(other_user).post(
        reverse("banking-complete"), {"code": "abc", "state": connection.state}, format="json"
    )
    assert response.status_code == 400


def test_rinnovo_conserva_abbinamento(user, tracker, linked, fake):
    linked.auto_commit = True
    linked.save()
    new = BankConnection.objects.create(
        user=user, tracker=tracker, aspsp_name="BBVA", aspsp_country="IT", state="nuovo"
    )
    sync_service.complete_connection(user, code="c", state="nuovo")
    renewed = new.accounts.get()
    assert renewed.account_id == linked.account_id
    assert renewed.auto_commit is True
    linked.refresh_from_db()
    assert linked.account is None
    assert linked.connection.status == BankConnection.Status.REPLACED


def test_abbinare_solo_conti_propri(api, user, tracker, partner, linked):
    altrui = AccountFactory(tracker=tracker, owner=partner)
    response = api(user).patch(
        reverse("bankaccount-detail", args=[tracker.pk, linked.pk]),
        {"account": str(altrui.pk)},
        format="json",
    )
    assert response.status_code == 400
    assert "intestato a te" in str(response.data)


def test_collegamenti_altrui_invisibili(api, tracker, partner, linked):
    response = api(partner).get(reverse("bankconnection-list", args=[tracker.pk]))
    assert response.status_code == 200
    assert response.data == []
    detail = api(partner).get(reverse("bankaccount-detail", args=[tracker.pk, linked.pk]))
    assert detail.status_code == 404


# ---------------------------------------------------------- sincronizzazione --


def test_con_tutto_visibile_le_banche_altrui_si_vedono_e_si_rileggono(
    api, tracker, partner, linked, fake
):
    """ADR 0034: chi non ha collegato il conto lo vede e lo rilegge, ma non lo tocca."""
    tracker.others_visibility = "all"
    tracker.save(update_fields=["others_visibility"])
    client = api(partner)

    listed = client.get(reverse("bankconnection-list", args=[tracker.pk]))
    assert [c["user"] for c in listed.data] == [linked.connection.user_id]
    assert listed.data[0]["accounts"][0]["id"] == str(linked.pk)

    fake.transactions_data = [tx("r1", "12.50")]
    synced = client.post(reverse("bankaccount-sync", args=[tracker.pk, linked.pk]))
    assert synced.status_code == 200, synced.data
    assert synced.data["drafted"] == 1

    patched = client.patch(
        reverse("bankaccount-detail", args=[tracker.pk, linked.pk]),
        {"auto_commit": True},
        format="json",
    )
    assert patched.status_code == 404
    removed = client.delete(
        reverse("bankconnection-detail", args=[tracker.pk, linked.connection.pk])
    )
    assert removed.status_code == 404
    assert BankConnection.objects.filter(pk=linked.connection.pk).exists()


@pytest.mark.parametrize("visibility", ["accounts", "none"])
def test_senza_tutto_visibile_le_banche_altrui_non_si_rileggono(
    api, tracker, partner, linked, visibility
):
    tracker.others_visibility = visibility
    tracker.save(update_fields=["others_visibility"])
    client = api(partner)
    assert client.get(reverse("bankconnection-list", args=[tracker.pk])).data == []
    synced = client.post(reverse("bankaccount-sync", args=[tracker.pk, linked.pk]))
    assert synced.status_code == 404


def test_parse_transaction():
    row = parse_transaction(
        tx("r1", "12.50", creditor={"name": "  ESSELUNGA   MILANO "},
           remittance_information=["PAGAMENTO POS"])
    )
    assert row["type"] == "expense"
    assert row["amount"] == D("12.50")
    assert row["title"] == "ESSELUNGA MILANO"
    assert row["date"] == date(2026, 10, 10)
    income = parse_transaction(tx("r2", "1500.00", "CRDT", debtor={"name": "ACME SPA"}))
    assert (income["type"], income["title"]) == ("income", "ACME SPA")
    assert parse_transaction(tx("r3", "5.00", status="PDNG")) is None


def test_data_della_spesa_non_della_contabilizzazione():
    """Hype: pagato il 16/11, contabilizzato il 18/11, transaction_date vuota."""
    row = parse_transaction(tx("bk", "48.50", day="2026-11-18", value_date="2026-11-16"))
    assert (row["date"], row["booked"]) == (date(2026, 11, 16), date(2026, 11, 18))
    # Se la banca la manda, vince la data dell'operazione.
    row = parse_transaction(
        tx("op", "5.00", day="2026-11-18", value_date="2026-11-17", transaction_date="2026-11-15")
    )
    assert row["date"] == date(2026, 11, 15)
    # Una valuta futura (es. carta di credito) non sposta la spesa in avanti.
    row = parse_transaction(tx("cc", "9.00", day="2026-11-18", value_date="2026-12-10"))
    assert row["date"] == date(2026, 11, 18)


def test_contabilizzato_dopo_l_ultima_lettura_entra_con_la_data_della_spesa(
    user, tracker, linked, fake
):
    linked.sync_from = date(2026, 12, 5)
    linked.save()
    fake.transactions_data = [tx("mc", "24.73", day="2026-12-05", value_date="2026-12-03")]
    assert sync_service.sync_account(linked)["drafted"] == 1
    line = StatementImport.objects.get(source="bank").lines.get()
    assert line.date == date(2026, 12, 3)
    linked.refresh_from_db()
    assert linked.synced_until == date(2026, 12, 5)


def test_external_id_senza_riferimento_e_stabile():
    a = tx(None, "3.00", remittance_information=["CAFFE"])
    assert parse_transaction(a)["external_id"] == parse_transaction(dict(a))["external_id"]
    assert parse_transaction(a)["external_id"].startswith("h:")


def test_saldo_disponibile_prima_del_contabile():
    """Il disponibile toglie gia' i pagamenti con carta in attesa, come l'app della banca."""
    assert pick_balance(FakeClient().balances_data) == D("999.00")
    assert pick_balance([]) is None


def test_sync_aggiorna_saldo_e_crea_bozza(api, user, tracker, linked, fake):
    fake.transactions_data = [
        tx("r1", "12.50", creditor={"name": "ESSELUNGA"}),
        tx("r2", "1500.00", "CRDT", day="2026-10-05", debtor={"name": "ACME"}),
        tx("vecchio", "9.00", day="2026-09-20"),  # prima di sync_from
        tx("pending", "4.00", status="PDNG"),
    ]
    response = api(user).post(reverse("bankaccount-sync", args=[tracker.pk, linked.pk]))
    assert response.status_code == 200, response.data
    assert response.data["drafted"] == 2

    account = linked.account
    account.refresh_from_db()
    assert account.current_balance == D("999.00")
    assert account.balance_updated_at is not None

    draft = StatementImport.objects.get(source="bank")
    assert draft.status == StatementImport.Status.READY
    assert draft.default_payer == user
    assert {line.title for line in draft.lines.all()} == {"ESSELUNGA", "ACME"}
    assert not Transaction.objects.exists()
    linked.refresh_from_db()
    assert linked.synced_until == date(2026, 10, 10)
    assert fake.calls[-1] == ("transactions", "2026-10-01")


def test_sync_successivo_allunga_la_stessa_bozza_senza_ripetere(user, tracker, linked, fake):
    fake.transactions_data = [tx("r1", "12.50")]
    sync_service.sync_account(linked)
    draft = StatementImport.objects.get(source="bank")
    # L'utente scarta la riga: al giro dopo non deve tornare.
    draft.lines.all().hard_delete()

    fake.transactions_data = [tx("r1", "12.50"), tx("r2", "7.00", day="2026-10-12")]
    result = sync_service.sync_account(linked)
    assert result["drafted"] == 1
    assert StatementImport.objects.filter(source="bank").count() == 1
    assert [line.title for line in draft.lines.all()] == ["Movimento"]
    # Riparte qualche giorno prima dell'ultima data letta.
    assert fake.calls[-1] == ("transactions", "2026-10-05")
    assert SeenBankTransaction.objects.count() == 2


def test_due_addebiti_identici_lo_stesso_giorno_restano_due(user, tracker, linked, fake):
    """Hype non da' riferimenti: due Trenitalia da 7,60 lo stesso giorno erano uno solo."""
    ticket = tx(None, "7.60", remittance_information=["PAGAMENTO PRESSO PAYPAL *TRENITALIA"])
    fake.transactions_data = [dict(ticket), dict(ticket)]
    assert sync_service.sync_account(linked)["drafted"] == 2
    first, second = sorted(
        SeenBankTransaction.objects.values_list("external_id", flat=True), key=len
    )
    assert second == f"{first}:2"  # il primo tiene l'impronta di prima

    # Al giro dopo (stessi giorni riletti) non tornano, e un terzo uguale si'.
    fake.transactions_data = [dict(ticket), dict(ticket), dict(ticket)]
    assert sync_service.sync_account(linked)["drafted"] == 1
    assert StatementImport.objects.get(source="bank").lines.count() == 3


def test_commit_della_bozza_registra_con_origine_banca(api, user, tracker, linked, fake):
    fake.transactions_data = [tx("r1", "12.50", creditor={"name": "ESSELUNGA"})]
    sync_service.sync_account(linked)
    draft = StatementImport.objects.get(source="bank")
    response = api(user).post(reverse("statement-commit", args=[tracker.pk, draft.pk]))
    assert response.status_code == 201, response.data
    created = Transaction.objects.get()
    assert created.source == Transaction.Source.BANK
    assert created.account == linked.account


def test_registrazione_automatica_lascia_in_bozza_i_doppioni(
    user, tracker, linked, fake, make_expense
):
    make_expense(tracker, paid_by=user, amount="7.00", tx_date=date(2026, 10, 12))
    linked.auto_commit = True
    linked.save()
    fake.transactions_data = [
        tx("r1", "12.50", creditor={"name": "ESSELUNGA"}),
        tx("r2", "7.00", day="2026-10-12"),
    ]
    result = sync_service.sync_account(linked)
    assert (result["committed"], result["drafted"]) == (1, 1)
    bank_tx = Transaction.objects.get(source=Transaction.Source.BANK)
    assert bank_tx.title == "ESSELUNGA"
    assert bank_tx.created_by == user
    draft = StatementImport.objects.get(source="bank", status=StatementImport.Status.READY)
    assert draft.lines.get().duplicate_of is not None


def test_registrazione_automatica_lascia_in_bozza_lo_spostamento_segnato(
    api, user, tracker, linked, fake
):
    """Verso l'investimento: il saldo lo scrive la banca, la riga non e' una spesa."""
    from apps.conftest import AccountFactory

    fund = AccountFactory(tracker=tracker, owner=user, kind="investment")
    linked.auto_commit = True
    linked.save()
    before = linked.account.current_balance
    response = api(user).post(
        reverse("accounttransfer-list", args=[tracker.pk]),
        {"from_account": str(linked.account_id), "to_account": str(fund.pk), "amount": "200",
         "date": "2026-10-11"},
        format="json",
    )
    assert response.status_code == 201, response.data
    linked.account.refresh_from_db()
    fund.refresh_from_db()
    assert linked.account.current_balance == before
    assert fund.contributed == Decimal("200.00")

    fake.transactions_data = [tx("r1", "200.00", day="2026-10-12")]
    assert sync_service.sync_account(linked)["drafted"] == 1
    assert not Transaction.objects.exists()
    draft = StatementImport.objects.get(source="bank", status=StatementImport.Status.READY)
    assert str(draft.lines.get().account_transfer_id) == response.data["id"]


def test_righe_in_attesa_con_categoria_suggerita(
    user, tracker, linked, fake, make_expense, django_capture_on_commit_callbacks
):
    """Come l'estratto conto: prima lo storico, poi l'AI per le righe scoperte."""
    from apps.conftest import CategoryFactory
    from apps.ingestion.models import StatementLine

    food = CategoryFactory(tracker=tracker, name="Spesa", description="supermercati")
    fun = CategoryFactory(tracker=tracker, name="Svago", description="streaming, cinema")
    # Esselunga e' gia' stata messa in Svago a mano: lo storico vince sul modello.
    make_expense(
        tracker, paid_by=user, amount="3.00", tx_date=date(2026, 9, 1),
        title="Esselunga", category=fun,
    )

    fake.transactions_data = [
        tx("r1", "12.50", creditor={"name": "ESSELUNGA"}),
        tx("r2", "9.99", creditor={"name": "NETFLIX"}),
        tx("r3", "1500.00", "CRDT", debtor={"name": "ACME"}),
    ]
    asked = []

    def suggest(lines, categories, *, user):
        # A nome di chi ha collegato la banca.
        assert user == linked.connection.user
        asked.extend(line["description"] for line in lines)
        by_title = {"NETFLIX": str(fun.pk), "ACME": str(food.pk)}  # ACME: tipo sbagliato
        return {line["index"]: by_title[line["description"]] for line in lines}

    with (
        mock.patch("apps.ingestion.services.scan.suggest_categories", side_effect=suggest),
        django_capture_on_commit_callbacks(execute=True),
    ):
        sync_service.sync_account(linked)

    lines = {line.title: line for line in StatementImport.objects.get(source="bank").lines.all()}
    assert sorted(asked) == ["ACME", "NETFLIX"]
    assert (lines["ESSELUNGA"].category, lines["ESSELUNGA"].category_source) == (
        fun, StatementLine.CategorySource.HISTORY
    )
    assert (lines["NETFLIX"].category, lines["NETFLIX"].category_source) == (
        fun, StatementLine.CategorySource.AI
    )
    # Una categoria di spesa su un'entrata non si accetta.
    assert lines["ACME"].category is None


def test_senza_ai_le_righe_restano_senza_categoria(
    user, tracker, linked, fake, django_capture_on_commit_callbacks
):
    from apps.conftest import CategoryFactory
    from apps.ingestion.services.ai import ExtractionError

    CategoryFactory(tracker=tracker, name="Spesa")
    fake.transactions_data = [tx("r1", "12.50", creditor={"name": "ESSELUNGA"})]
    with (
        mock.patch(
            "apps.ingestion.services.scan.suggest_categories",
            side_effect=ExtractionError("giu'"),
        ),
        django_capture_on_commit_callbacks(execute=True),
    ):
        result = sync_service.sync_account(linked)
    assert result["drafted"] == 1
    assert StatementImport.objects.get(source="bank").lines.get().category is None


def test_consenso_scaduto_ferma_la_sync(user, linked, fake):
    connection = linked.connection
    connection.valid_until = timezone.now() - timedelta(days=1)
    connection.save()
    assert sync_service.sync_account(linked) == {"skipped": "consenso scaduto"}
    connection.refresh_from_db()
    assert connection.status == BankConnection.Status.EXPIRED
    assert fake.calls == []


def test_sessione_persa_segna_scaduto(api, user, tracker, linked, fake):
    def lost(uid):
        raise BankingError("persa", status=403, session_lost=True)

    fake.balances = lost
    response = api(user).post(reverse("bankaccount-sync", args=[tracker.pk, linked.pk]))
    assert response.status_code == 502
    linked.refresh_from_db()
    assert linked.last_error == "persa"
    assert linked.connection.status == BankConnection.Status.EXPIRED


def test_task_programmato_salta_conti_non_abbinati(user, tracker, linked, fake):
    from apps.banking.tasks import sync_all_bank_accounts

    BankAccount.objects.create(connection=linked.connection, uid="uid-2")
    assert sync_all_bank_accounts() == {"queued": 1}


def test_scollegare_revoca_la_sessione(api, user, tracker, linked, fake):
    response = api(user).delete(
        reverse("bankconnection-detail", args=[tracker.pk, linked.connection.pk])
    )
    assert response.status_code == 204
    assert ("delete", "sess-1") in fake.calls
    linked.refresh_from_db()
    assert linked.account is None


def test_togliere_l_app_cancella_davvero_la_chiave(api, user, linked, fake):
    response = api(user).delete(reverse("banking-app"))
    assert response.status_code == 204
    assert not BankingApp.all_objects.filter(user=user).exists()


def test_utente_qualunque_non_usa_l_app_altrui(api, app, fake):
    response = api(UserFactory()).get(reverse("banking-aspsps"))
    assert response.status_code == 400


def test_errore_application_inesistente_spiegato():
    import httpx

    from apps.banking.services.enablebanking import _explain

    response = httpx.Response(403, json={"message": "Application does not exist"})
    assert "application ID" in str(_explain(response))


def test_upload_non_crea_bozze_della_banca(api, user, tracker):
    response = api(user).post(
        reverse("statement-list", args=[tracker.pk]),
        {"file": SimpleUploadedFile("e.pdf", b"%PDF-1.4 x"), "source": "bank"},
        format="multipart",
    )
    assert response.status_code == 400
    assert "source" in response.data


def test_collegamento_con_identificativi_lunghi(user, tracker, app, fake):
    """PayPal restituisce un identification_hash ben oltre i 128 caratteri."""
    long_hash = "h" * 600
    base = fake.create_session

    def session(code):
        data = base(code)
        data["accounts"][0].update(identification_hash=long_hash, uid="u" * 200)
        return data

    fake.create_session = session
    BankConnection.objects.create(
        user=user, tracker=tracker, aspsp_name="PayPal", aspsp_country="IT", state="lungo"
    )
    connection = sync_service.complete_connection(user, code="c", state="lungo")
    assert connection.accounts.get().identification_hash == long_hash


@pytest.mark.parametrize(
    ("frequency", "last", "today", "due"),
    [
        ("monthly", date(2026, 10, 15), date(2026, 10, 31), False),
        ("monthly", date(2026, 10, 15), date(2026, 11, 1), True),
        ("weekly", date(2026, 10, 12), date(2026, 10, 18), False),  # lun -> dom
        ("weekly", date(2026, 10, 12), date(2026, 10, 19), True),
        ("daily", date(2026, 10, 15), date(2026, 10, 15), False),
        ("daily", date(2026, 10, 15), date(2026, 10, 16), True),
        ("manual", date(2026, 10, 15), date(2026, 11, 1), False),
    ],
)
def test_frequenza_della_sincronizzazione(linked, frequency, last, today, due):
    from datetime import datetime

    from apps.banking.services.sync import is_due

    tracker = linked.account.tracker
    tracker.bank_sync_frequency = frequency
    tracker.save()
    linked.last_synced_at = timezone.make_aware(datetime(last.year, last.month, last.day, 12))
    linked.save()
    linked.refresh_from_db()
    assert is_due(linked, today) is due


def test_manuale_non_legge_mai_nemmeno_la_prima_volta(linked):
    from apps.banking.services.sync import is_due
    from apps.banking.tasks import sync_all_bank_accounts

    tracker = linked.account.tracker
    tracker.bank_sync_frequency = "manual"
    tracker.save()
    linked.last_synced_at = None
    linked.save()
    linked.refresh_from_db()
    assert is_due(linked, date(2026, 11, 1)) is False
    assert sync_all_bank_accounts(today=date(2026, 11, 1)) == {"queued": 0}


def test_default_mensile_e_modificabile_dal_setup(api, user, tracker):
    assert tracker.bank_sync_frequency == "monthly"
    response = api(user).patch(
        reverse("tracker-detail", args=[tracker.pk]), {"bank_sync_frequency": "weekly"},
        format="json",
    )
    assert response.status_code == 200, response.data
    assert response.data["bank_sync_frequency"] == "weekly"


def test_scartare_la_bozza_non_riporta_indietro_la_lettura(api, user, tracker, linked, fake):
    """Una bozza senza niente da registrare (es. solo un giroconto) si scarta e basta."""
    fake.transactions_data = [
        tx("r1", "12.50", day="2026-10-01"),
        tx("r2", "7.00", day="2026-10-14"),
    ]
    sync_service.sync_account(linked)
    draft = StatementImport.objects.get(source="bank")
    response = api(user).delete(reverse("statement-detail", args=[tracker.pk, draft.pk]))
    assert response.status_code == 204
    assert SeenBankTransaction.objects.count() == 2
    linked.refresh_from_db()
    assert linked.synced_until == date(2026, 10, 14)

    result = sync_service.sync_account(linked)
    # Riparte da 5 giorni prima dell'ultima data letta, non da sync_from.
    assert fake.calls[-1] == ("transactions", "2026-10-09")
    assert (result["drafted"], result["already_seen"]) == (0, 2)


def test_una_bozza_della_banca_si_registra_anche_vuota(api, user, tracker, linked, fake):
    """C'era solo un giroconto: tolta la riga, si registra senza movimenti."""
    fake.transactions_data = [tx("r1", "12.50", day="2026-10-14")]
    sync_service.sync_account(linked)
    draft = StatementImport.objects.get(source="bank")
    draft.lines.all().hard_delete()
    response = api(user).post(reverse("statement-commit", args=[tracker.pk, draft.pk]))
    assert response.status_code == 201, response.data
    assert response.data["status"] == "committed"
    assert not Transaction.objects.exists()
    linked.refresh_from_db()
    assert linked.synced_until == date(2026, 10, 14)
    result = sync_service.sync_account(linked)
    assert (result["drafted"], result["already_seen"]) == (0, 1)


def test_riga_tolta_in_revisione_resta_ignorata(api, user, tracker, linked, fake):
    fake.transactions_data = [tx("r1", "12.50"), tx("r2", "7.00", day="2026-10-12")]
    sync_service.sync_account(linked)
    draft = StatementImport.objects.get(source="bank")
    draft.lines.filter(external_id="r1").hard_delete()
    result = sync_service.sync_account(linked)
    assert (result["drafted"], result["already_seen"]) == (0, 2)


def test_saldo_nella_valuta_del_conto():
    balances = [
        {"balance_type": "XPCD", "balance_amount": {"amount": "5.00", "currency": "USD"}},
        {"balance_type": "XPCD", "balance_amount": {"amount": "12.00", "currency": "EUR"}},
    ]
    assert pick_balance(balances, ("XXX", "EUR")) == D("12.00")
    # Senza preferenze vince il primo del tipo, non l'ultimo.
    assert pick_balance(balances) == D("5.00")


def test_cambiare_la_data_di_partenza_rilegge_da_li(api, user, tracker, linked, fake):
    fake.transactions_data = [tx("r1", "12.50", day="2026-10-10")]
    sync_service.sync_account(linked)
    linked.refresh_from_db()
    assert linked.synced_until == date(2026, 10, 10)

    response = api(user).patch(
        reverse("bankaccount-detail", args=[tracker.pk, linked.pk]),
        {"sync_from": "2026-09-01"},
        format="json",
    )
    assert response.status_code == 200, response.data
    linked.refresh_from_db()
    assert linked.synced_until is None

    fake.transactions_data = [tx("vecchio", "5.00", day="2026-09-15"), tx("r1", "12.50")]
    result = sync_service.sync_account(linked)
    assert fake.calls[-1] == ("transactions", "2026-09-01")
    assert (result["drafted"], result["already_seen"]) == (1, 1)


# ------------------------------------------------------------ saldo a mano --


def test_correggere_a_mano_non_spegne_il_saldo_dalla_banca(api, user, tracker, linked, fake):
    """ADR 0022: col saldo dalla banca acceso la lettura dopo riporta il saldo della banca."""
    sync_service.sync_account(linked)
    account = linked.account
    response = api(user).patch(
        reverse("account-detail", args=[tracker.pk, account.pk]),
        {"current_balance": "50.00"},
        format="json",
    )
    assert response.status_code == 200, response.data
    linked.refresh_from_db()
    assert linked.sync_balance is True
    sync_service.sync_account(linked)
    account.refresh_from_db()
    assert account.current_balance == D("999.00")


def test_saldo_a_mano_non_si_sovrascrive(api, user, tracker, linked, fake):
    """Caso reale: la banca da' il conto senza il deposito e cancellava l'allineamento."""
    sync_service.sync_account(linked)
    account = linked.account
    response = api(user).patch(
        reverse("bankaccount-detail", args=[tracker.pk, linked.pk]),
        {"sync_balance": False},
        format="json",
    )
    assert response.status_code == 200, response.data
    response = api(user).patch(
        reverse("account-detail", args=[tracker.pk, account.pk]),
        {"current_balance": "84700.09"},
        format="json",
    )
    assert response.status_code == 200, response.data
    linked.refresh_from_db()

    fake.balances_data = [
        {"balance_type": "CLBD", "balance_amount": {"amount": "19977.65", "currency": "EUR"}}
    ]
    sync_service.sync_account(linked)
    account.refresh_from_db()
    linked.refresh_from_db()
    assert account.current_balance == D("84700.09")
    assert linked.bank_balance == D("19977.65")
    assert linked.bank_balance_at is not None


def test_altre_modifiche_al_conto_non_spengono_il_saldo_dalla_banca(
    api, user, tracker, linked, fake
):
    api(user).patch(
        reverse("account-detail", args=[tracker.pk, linked.account.pk]),
        {"name": "BBVA principale"},
        format="json",
    )
    linked.refresh_from_db()
    assert linked.sync_balance is True


def test_riaccendere_il_saldo_dalla_banca_lo_applica_subito(api, user, tracker, linked, fake):
    sync_service.sync_account(linked)
    account = linked.account
    account.current_balance = D("10.00")
    account.save()
    linked.sync_balance = False
    linked.save()

    response = api(user).patch(
        reverse("bankaccount-detail", args=[tracker.pk, linked.pk]),
        {"sync_balance": True},
        format="json",
    )
    assert response.status_code == 200, response.data
    assert response.data["bank_balance"] == "999.00"
    account.refresh_from_db()
    assert account.current_balance == D("999.00")


def test_rinnovo_conserva_il_saldo_a_mano(user, tracker, linked, fake):
    linked.sync_balance = False
    linked.save()
    new = BankConnection.objects.create(
        user=user, tracker=tracker, aspsp_name="BBVA", aspsp_country="IT", state="nuovo"
    )
    sync_service.complete_connection(user, code="c", state="nuovo")
    assert new.accounts.get().sync_balance is False


# ------------------------------------------------------- titoli e descrizioni --


def test_titolo_carta_senza_prefisso_e_descrizione_originale():
    row = parse_transaction(
        tx(None, "29.92", remittance_information=["PAGAMENTO PRESSO DELIVEROO MILANO"])
    )
    assert row["title"] == "DELIVEROO MILANO"
    assert row["description"] == "PAGAMENTO PRESSO DELIVEROO MILANO"
    paypal = parse_transaction(
        tx(None, "12.75", remittance_information=["PAGAMENTO PRESSO PAYPAL *STEAM GAMES BELLEVUE"])
    )
    assert paypal["title"] == "STEAM GAMES BELLEVUE (PayPal)"


def test_bonifico_ricevuto_tiene_la_causale():
    row = parse_transaction(
        tx("b1", "2397.00", "CRDT", debtor={"name": "Jenia Solutions Srl"},
           remittance_information=[
               "HAI RICEVUTO UN BONIFICO DA JENIA SOLUTIONS SRL - NOVEMBRE 2026"
           ])
    )
    assert row["title"] == "Jenia Solutions Srl - NOVEMBRE 2026"
    assert row["counterparty"] == "Jenia Solutions Srl"


def test_la_descrizione_della_banca_finisce_nella_nota(user, tracker, linked, fake):
    fake.transactions_data = [
        tx(None, "29.92", remittance_information=["PAGAMENTO PRESSO DELIVEROO MILANO"])
    ]
    sync_service.sync_account(linked)
    draft = StatementImport.objects.get(source="bank")
    assert draft.lines.get().bank_description == "PAGAMENTO PRESSO DELIVEROO MILANO"
    from apps.ingestion.services.scan import commit_statement

    commit_statement(draft, mock.Mock(user=user))
    created = Transaction.objects.get(source=Transaction.Source.BANK)
    assert (created.title, created.note) == (
        "DELIVEROO MILANO", "PAGAMENTO PRESSO DELIVEROO MILANO"
    )


def test_lo_storico_vale_anche_col_titolo_di_prima(user, tracker, linked, fake, make_expense):
    """Movimenti registrati col titolo lungo: la categoria si ritrova lo stesso."""
    food = CategoryFactory(tracker=tracker, name="Cibo")
    make_expense(
        tracker, paid_by=user, amount="20.00", title="PAGAMENTO PRESSO DELIVEROO MILANO",
        tx_date=date(2026, 9, 1), category=food,
    )
    fake.transactions_data = [
        tx(None, "29.92", remittance_information=["PAGAMENTO PRESSO DELIVEROO MILANO"])
    ]
    sync_service.sync_account(linked)
    assert StatementImport.objects.get(source="bank").lines.get().category == food


def test_addebito_diretto_riprende_il_titolo_del_mese_prima(user, tracker, linked, fake):
    from apps.ingestion.services.scan import commit_statement

    sdd = {"bank_transaction_code": {"code": "sdd"}}
    fake.transactions_data = [
        tx(None, "20.08", day="2026-11-06", **sdd, remittance_information=[
            "CARACCIOLO BIAGIO      I1300090837566172611063002012114118495"
        ])
    ]
    sync_service.sync_account(linked)
    draft = StatementImport.objects.get(source="bank")
    line = draft.lines.get()
    line.title = "Generali Italia"
    line.save()
    commit_statement(draft, mock.Mock(user=user))

    fake.transactions_data = [
        tx(None, "20.08", day="2026-12-07", **sdd, remittance_information=[
            "CARACCIOLO BIAGIO      I1300090837566172612063002012284008606"
        ]),
        # Un altro mandato: resta com'e'.
        tx(None, "65.00", day="2026-12-23", **sdd, remittance_information=[
            "CARACCIOLO BIAGIO      I13003D4504105562612232003010012BNRQKF"
        ]),
    ]
    sync_service.sync_account(linked)
    titles = set(
        StatementImport.objects.get(source="bank", status="ready").lines.values_list(
            "title", flat=True
        )
    )
    assert titles == {
        "Generali Italia", "CARACCIOLO BIAGIO I13003D4504105562612232003010012BNRQKF"
    }


def test_backfill_data_della_spesa_e_descrizione(user, tracker, linked, fake):
    """Una riga letta quando si salvava la contabilizzazione."""
    from django.core.management import call_command

    from apps.ingestion.services.scan import commit_statement

    raw = tx(None, "0.85", day="2026-12-01", value_date="2026-11-28",
             remittance_information=["PAGAMENTO PRESSO PAYPAL *EASYPARK MILANO"])
    fake.transactions_data = [raw]
    sync_service.sync_account(linked)
    draft = StatementImport.objects.get(source="bank")
    draft.lines.update(date=date(2026, 12, 1), bank_description="")
    commit_statement(draft, mock.Mock(user=user))

    call_command("backfill_bank_lines")
    created = Transaction.objects.get(source=Transaction.Source.BANK)
    assert (created.date, created.note) == (date(2026, 12, 1), "")  # senza --apply: nulla

    call_command("backfill_bank_lines", "--apply")
    created.refresh_from_db()
    assert created.date == date(2026, 11, 28)
    assert created.note == "PAGAMENTO PRESSO PAYPAL *EASYPARK MILANO"
    assert draft.lines.get().date == date(2026, 11, 28)


# ------------------------------------------------- in attesa e chiusura mese --


def test_i_movimenti_in_attesa_non_fanno_scarto(api, user, tracker, linked, fake):
    """Hype: il disponibile ha gia' tolto 1,99 e 15,00, i movimenti non ci sono ancora."""
    fake.transactions_data = [
        tx("r1", "12.50", creditor={"name": "ESSELUNGA"}),
        tx(None, "1.99", status="PDNG", remittance_information=["ILIAD"]),
        tx(None, "15.00", status="PDNG", remittance_information=["PAYPAL *X"]),
    ]
    sync_service.sync_account(linked)
    linked.refresh_from_db()
    assert (linked.pending_amount, linked.pending_count) == (D("-16.99"), 2)
    assert linked.balance_available is True  # il finto risponde con ITAV

    response = api(user).get(reverse("tracker-reconciliation", args=[tracker.pk]))
    assert response.data["bank_pending"] == "-16.99"
    assert response.data["people"][0]["bank_pending"] == "-16.99"
    # Il reale rimette i 16,99 che il saldo ha gia' tolto: lo scarto non li vede.
    figures = response.data
    assert D(figures["available_balance"]) == D(figures["accounts_balance"]) + D(
        figures["pending_total"]
    ) + D("16.99")
    assert D(figures["delta"]) == D(figures["available_balance"]) - D(figures["expected_balance"])

    # Contabilizzati: alla lettura dopo non sono piu' in attesa.
    fake.transactions_data = [tx("r1", "12.50", creditor={"name": "ESSELUNGA"})]
    sync_service.sync_account(linked)
    linked.refresh_from_db()
    assert (linked.pending_amount, linked.pending_count) == (D("0.00"), 0)


def test_col_saldo_contabile_l_attesa_non_conta(api, user, tracker, linked, fake):
    fake.balances_data = [
        {"balance_type": "CLBD", "balance_amount": {"amount": "500.00", "currency": "EUR"}}
    ]
    fake.transactions_data = [tx(None, "20.00", status="PDNG")]
    sync_service.sync_account(linked)
    response = api(user).get(reverse("tracker-reconciliation", args=[tracker.pk]))
    assert response.data["bank_pending"] == "0.00"


def test_chiusura_di_fine_mese(api, user, tracker, linked, make_expense):
    from apps.accounts.models import ReconciliationClosing
    from apps.accounts.tasks import close_month

    linked.account.current_balance = D("90.00")
    linked.account.save()
    make_expense(tracker, paid_by=user, amount="7.00", tx_date=date(2026, 11, 12))
    assert close_month(today=date(2026, 12, 1)) == {"date": "2026-11-30", "created": 1}
    closing = ReconciliationClosing.objects.get()
    assert (closing.date, closing.delta) == (date(2026, 11, 30), D("97.00"))
    # Una chiusura fatta non si riscrive.
    make_expense(tracker, paid_by=user, amount="3.00", tx_date=date(2026, 11, 13))
    assert close_month(today=date(2026, 12, 1))["created"] == 0

    response = api(user).get(reverse("tracker-reconciliation", args=[tracker.pk]))
    person = response.data["people"][0]
    assert person["last_closing"] == {"date": date(2026, 11, 30), "delta": "97.00"}
    assert person["delta"] == "100.00"
