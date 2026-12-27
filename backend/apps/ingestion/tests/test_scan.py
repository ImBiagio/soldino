from datetime import date
from decimal import Decimal
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.conftest import AccountFactory, CategoryFactory
from apps.ingestion.models import StatementImport, StatementLine
from apps.ingestion.services.ai import ExtractedLine, ExtractedStatement, ExtractionError
from apps.ingestion.services.scan import run_scan
from apps.trackers.models import Category
from apps.transactions.models import Transaction

D = Decimal
pytestmark = pytest.mark.django_db

PDF = b"%PDF-1.4 finto estratto conto"


def _pdf(name="estratto.pdf", content=PDF):
    return SimpleUploadedFile(name, content, content_type="application/pdf")


def _fake(lines, **extra):
    def extractor(pdf, categories):
        extractor.categories = categories
        return ExtractedStatement(lines=[ExtractedLine(**line) for line in lines], **extra)

    return extractor


def _upload(api, user, tracker, **data):
    """Carica un PDF senza far partire davvero il task (lo si lancia a mano)."""
    with mock.patch("apps.ingestion.views.scan_statement.delay"):
        response = api(user).post(
            reverse("statement-list", args=[tracker.pk]),
            {"file": _pdf(), **data},
            format="multipart",
        )
    assert response.status_code == 201, response.data
    return StatementImport.objects.get(pk=response.data["id"])


def test_upload_accetta_solo_pdf(api, user, tracker):
    response = api(user).post(
        reverse("statement-list", args=[tracker.pk]),
        {"file": _pdf("foto.png", b"\x89PNG....")},
        format="multipart",
    )
    assert response.status_code == 400


def test_scan_produce_righe_in_bozza_senza_toccare_i_movimenti(api, user, tracker):
    food = CategoryFactory(tracker=tracker, name="Spesa", description="supermercati")
    statement = _upload(api, user, tracker)
    extractor = _fake(
        [
            {"date": "2026-03-02", "description": "ESSELUNGA MILANO", "amount": "45.30",
             "direction": "out", "category_id": str(food.pk)},
            {"date": "2026-03-27", "description": "Stipendio marzo", "amount": "2100,00",
             "direction": "in"},
            {"date": "boh", "description": "riga illeggibile", "amount": "1", "direction": "out"},
        ],
        period_start="2026-03-01",
    )
    run_scan(statement, extractor=extractor)

    statement.refresh_from_db()
    assert statement.status == "ready"
    assert statement.pdf is None  # letto: il PDF non si tiene
    assert statement.period_start == date(2026, 3, 1)
    lines = list(statement.lines.order_by("position"))
    assert [(line.title, line.amount, line.type) for line in lines] == [
        ("ESSELUNGA MILANO", D("45.30"), "expense"),
        ("Stipendio marzo", D("2100.00"), "income"),
    ]
    assert lines[0].category == food and lines[0].category_source == "ai"
    assert lines[1].category is None
    assert not Transaction.objects.exists()
    # Il modello vede le descrizioni delle categorie: sono il criterio di scelta.
    assert {"id": str(food.pk), "name": "Spesa", "type": "expense",
            "description": "supermercati"} in extractor.categories


def test_lo_storico_vince_sulla_proposta_del_modello(api, user, tracker, make_expense):
    mine = CategoryFactory(tracker=tracker, name="Spesa")
    other = CategoryFactory(tracker=tracker, name="Altro")
    make_expense(tracker, paid_by=user, title="Esselunga Milano", category=mine)
    statement = _upload(api, user, tracker)
    run_scan(statement, extractor=_fake([
        {"date": "2026-04-02", "description": "ESSELUNGA MILANO", "amount": "10.00",
         "direction": "out", "category_id": str(other.pk)},
    ]))
    line = statement.lines.get()
    assert line.category == mine
    assert line.category_source == "history"


def test_categoria_inventata_o_di_tipo_sbagliato_scartata(api, user, tracker):
    salary = CategoryFactory(tracker=tracker, name="Stipendio", type=Category.Type.INCOME)
    statement = _upload(api, user, tracker)
    run_scan(statement, extractor=_fake([
        {"date": "2026-04-02", "description": "Bar", "amount": "3.00", "direction": "out",
         "category_id": str(salary.pk)},
        {"date": "2026-04-03", "description": "Bar 2", "amount": "3.00", "direction": "out",
         "category_id": "00000000-0000-0000-0000-000000000000"},
    ]))
    assert set(statement.lines.values_list("category_id", flat=True)) == {None}


def test_duplicato_segnalato_non_bloccato(api, user, tracker, make_expense):
    account = AccountFactory(tracker=tracker, owner=user)
    existing = make_expense(
        tracker, paid_by=user, amount="45.30", title="Esselunga Milano",
        tx_date=date(2026, 3, 2), account=account,
    )
    statement = _upload(api, user, tracker, account=str(account.pk))
    run_scan(statement, extractor=_fake([
        {"date": "2026-03-02", "description": "ESSELUNGA MILANO", "amount": "45.30",
         "direction": "out"},
    ]))
    assert statement.lines.get().duplicate_of_id == existing.pk


def test_il_conto_decide_chi_paga(api, user, tracker, partner):
    account = AccountFactory(tracker=tracker, owner=partner)
    statement = _upload(api, user, tracker, account=str(account.pk))
    assert statement.default_payer == partner


def test_errore_di_lettura_resta_riprovabile(api, user, tracker):
    statement = _upload(api, user, tracker)

    def broken(pdf, categories):
        raise ExtractionError("Serve la tua chiave AI", "needs_key")

    run_scan(statement, extractor=broken)
    statement.refresh_from_db()
    assert statement.status == "failed"
    assert "chiave AI" in statement.error
    assert statement.error_code == "needs_key"
    assert statement.pdf is not None  # serve per riprovare

    with mock.patch("apps.ingestion.views.scan_statement.delay"):
        response = api(user).post(reverse("statement-retry", args=[tracker.pk, statement.pk]))
    assert response.status_code == 202


def test_solo_chi_ha_caricato_puo_far_rileggere(api, user, tracker, partner):
    """La lettura la paga chi ha caricato (sua chiave AI): un altro membro
    non puo' rilanciarla a suo nome."""
    statement = _upload(api, user, tracker)
    run_scan(statement, extractor=lambda pdf, categories: (_ for _ in ()).throw(
        ExtractionError("giu'", "overloaded")))
    with mock.patch("apps.ingestion.views.scan_statement.delay") as delay:
        response = api(partner).post(reverse("statement-retry", args=[tracker.pk, statement.pk]))
    assert response.status_code == 403
    delay.assert_not_called()


def test_errore_imprevisto_non_lascia_l_import_in_lettura(api, user, tracker):
    statement = _upload(api, user, tracker)

    def crash(pdf, categories):
        raise RuntimeError("boom")

    run_scan(statement, extractor=crash)
    statement.refresh_from_db()
    assert statement.status == "failed"


def test_revisione_modifica_elimina_aggiunge_e_registra(api, user, tracker, partner):
    food = CategoryFactory(tracker=tracker, name="Spesa")
    statement = _upload(api, user, tracker)
    run_scan(statement, extractor=_fake([
        {"date": "2026-03-02", "description": "ESSELUNGA", "amount": "40.00", "direction": "out"},
        {"date": "2026-03-03", "description": "DA TOGLIERE", "amount": "5.00", "direction": "out"},
    ]))
    first = statement.lines.get(title="ESSELUNGA")
    client = api(user)

    response = client.put(
        reverse("statement-lines", args=[tracker.pk, statement.pk]),
        {
            "lines": [
                {"id": str(first.pk), "date": "2026-03-02", "title": "Esselunga",
                 "amount": "40.00", "type": "expense", "category": str(food.pk),
                 "paid_by": str(partner.pk), "split_mode": "default"},
                {"date": "2026-03-05", "title": "Contanti al mercato", "amount": "12.50",
                 "type": "expense", "category": None, "paid_by": str(user.pk),
                 "split_mode": "others"},
            ]
        },
        format="json",
    )
    assert response.status_code == 200, response.data
    assert [line["title"] for line in response.data["lines"]] == [
        "Esselunga", "Contanti al mercato",
    ]
    assert response.data["lines"][0]["category_source"] == "manual"
    assert not Transaction.objects.exists()  # ancora bozza

    committed = client.post(reverse("statement-commit", args=[tracker.pk, statement.pk]))
    assert committed.status_code == 201, committed.data
    assert committed.data["status"] == "committed"

    shared = Transaction.objects.get(title="Esselunga")
    assert shared.source == "scan"
    assert shared.paid_by == partner
    assert sorted(s.share_amount for s in shared.splits.all()) == [D("20.00"), D("20.00")]
    # "Solo dell'altro": pagato da me, tutto a Serena (il partner).
    market = Transaction.objects.get(title="Contanti al mercato")
    assert [(s.user, s.share_amount) for s in market.splits.all()] == [(partner, D("12.50"))]
    assert Transaction.objects.count() == 2
    assert StatementLine.objects.filter(transaction__isnull=False).count() == 2

    again = client.post(reverse("statement-commit", args=[tracker.pk, statement.pk]))
    assert again.status_code == 409


def test_righe_non_valide_rifiutate(api, user, tracker, other_user):
    salary = CategoryFactory(tracker=tracker, name="Stipendio", type=Category.Type.INCOME)
    statement = _upload(api, user, tracker)
    run_scan(statement, extractor=_fake([]))
    url = reverse("statement-lines", args=[tracker.pk, statement.pk])
    base = {"date": "2026-03-02", "title": "X", "amount": "1.00", "type": "expense",
            "paid_by": str(user.pk), "split_mode": "personal"}
    for bad in (
        {"amount": "-3.00"},
        {"category": str(salary.pk)},
        {"paid_by": str(other_user.pk)},
    ):
        response = api(user).put(url, {"lines": [{**base, **bad}]}, format="json")
        assert response.status_code == 400, bad


def test_estratti_conto_altrui_invisibili(api, user, tracker, other_user):
    statement = _upload(api, user, tracker)
    response = api(other_user).get(reverse("statement-detail", args=[tracker.pk, statement.pk]))
    assert response.status_code in (403, 404)


def _fake_cornhub(monkeypatch, status, payload):
    """cornhub finto: risponde ``payload`` e ricorda cosa gli e' arrivato."""
    import httpx

    from apps.core import cornhub

    seen = []

    def post(url, json=None, headers=None, timeout=None):
        seen.append(json)
        return httpx.Response(status, json=payload, request=httpx.Request("POST", url))

    monkeypatch.setattr(cornhub.httpx, "post", post)
    return seen


def test_l_estratto_conto_va_a_cornhub_a_nome_di_chi_carica(monkeypatch, user):
    from apps.ingestion.services import ai

    user.cornhub_sub = "2b6f5a8e-0000-4000-8000-000000000001"
    seen = _fake_cornhub(monkeypatch, 200, {
        "data": {"lines": [{"date": "2026-03-02", "description": "Esselunga",
                            "amount": "45.30", "direction": "out"}]},
        "model": "gemini-flash-latest", "billed_to": "user",
    })
    statement = ai.extract_statement(PDF, [], user=user)
    assert statement.lines[0].description == "Esselunga"
    assert statement._model == "gemini-flash-latest"
    [body] = seen
    assert body["feature"] == "statement" and body["user"].endswith("0001")
    assert body["fast"] is False
    assert body["parts"][0]["mime"] == "application/pdf"


def test_senza_chiave_l_errore_di_cornhub_arriva_all_utente(monkeypatch, user):
    from apps.ingestion.services import ai

    _fake_cornhub(monkeypatch, 402, {
        "code": "needs_key", "detail": "Per gli estratti conto serve la tua chiave AI.",
        "account_url": "https://cornhub.test/account/ai/",
    })
    with pytest.raises(ExtractionError, match="tua chiave") as exc:
        ai.extract_statement(PDF, [], user=user)
    assert exc.value.code == "needs_key"


def test_doppione_anche_se_il_titolo_e_diverso(api, user, tracker, make_expense):
    """Lo stesso estratto conto letto due volte: titoli puliti in modo diverso."""
    existing = make_expense(
        tracker, paid_by=user, amount="12.80", title="PAGAMENTO POS FARMACIA 12",
        tx_date=date(2026, 3, 4),
    )
    statement = _upload(api, user, tracker)
    run_scan(statement, extractor=_fake([
        {"date": "2026-03-04", "description": "Farmacia Comunale", "amount": "12.80",
         "direction": "out"},
        {"date": "2026-03-04", "description": "Farmacia Comunale", "amount": "12.80",
         "direction": "in"},
    ]))
    lines = list(statement.lines.order_by("position"))
    assert lines[0].duplicate_of_id == existing.pk
    assert lines[1].duplicate_of_id is None  # un'entrata non e' il doppione di una spesa


def test_aprire_la_bozza_ricontrolla_i_doppioni(api, user, tracker, make_expense):
    """Due bozze lette insieme: registrata la prima, la seconda deve accorgersene."""
    statement = _upload(api, user, tracker)
    run_scan(statement, extractor=_fake([
        {"date": "2026-03-02", "description": "ESSELUNGA", "amount": "40.00", "direction": "out"},
    ]))
    assert statement.lines.get().duplicate_of_id is None

    existing = make_expense(
        tracker, paid_by=user, amount="40.00", title="Esselunga", tx_date=date(2026, 3, 2)
    )
    url = reverse("statement-detail", args=[tracker.pk, statement.pk])
    response = api(user).get(url)
    assert response.data["lines"][0]["duplicate_of"] == existing.pk

    # Il movimento finisce nel cestino: l'avviso sparisce.
    existing.delete()
    assert api(user).get(url).data["lines"][0]["duplicate_of"] is None


def test_pagamento_paypal_addebitato_in_banca_e_un_doppione(api, user, tracker, make_expense):
    """PayPal lo chiama "Valve Corporation", la banca "PAYPAL *STEAM GAMES", due giorni dopo."""
    paypal = AccountFactory(tracker=tracker, owner=user, name="PayPal")
    bank = AccountFactory(tracker=tracker, owner=user, name="Hype")
    on_paypal = make_expense(
        tracker, paid_by=user, amount="12.75", title="Valve Corporation",
        tx_date=date(2026, 12, 7), account=paypal,
    )
    # Stesso importo negli stessi giorni, ma PayPal non c'entra: non e' un doppione.
    make_expense(
        tracker, paid_by=user, amount="9.00", title="Bar", tx_date=date(2026, 12, 7),
        account=paypal,
    )
    statement = _upload(api, user, tracker, account=str(bank.pk))
    run_scan(statement, extractor=_fake([
        {"date": "2026-12-09", "description": "PAGAMENTO PRESSO PAYPAL *STEAM GAMES BELLEVUE",
         "amount": "12.75", "direction": "out"},
        {"date": "2026-12-09", "description": "BARAONDA BAR", "amount": "9.00",
         "direction": "out"},
    ]))
    lines = list(statement.lines.order_by("position"))
    assert lines[0].duplicate_of_id == on_paypal.pk
    assert lines[1].duplicate_of_id is None


def test_riga_di_paypal_gia_registrata_dalla_banca_e_un_doppione(
    api, user, tracker, make_expense
):
    paypal = AccountFactory(tracker=tracker, owner=user, name="PayPal")
    bank = AccountFactory(tracker=tracker, owner=user, name="Hype")
    on_bank = make_expense(
        tracker, paid_by=user, amount="7.50", title="PAGAMENTO PRESSO PAYPAL *NABU CASA",
        tx_date=date(2026, 12, 11), account=bank,
    )
    # Pagato col saldo PayPal: in banca c'e' una spesa uguale che non passa da PayPal.
    make_expense(
        tracker, paid_by=user, amount="88.29", title="ESSELUNGA", tx_date=date(2026, 12, 15),
        account=bank,
    )
    statement = _upload(api, user, tracker, account=str(paypal.pk))
    run_scan(statement, extractor=_fake([
        {"date": "2026-12-10", "description": "Nabu Casa, Inc.", "amount": "7.50",
         "direction": "out"},
        {"date": "2026-12-16", "description": "esselunga spa", "amount": "88.29",
         "direction": "out"},
    ]))
    lines = list(statement.lines.order_by("position"))
    assert lines[0].duplicate_of_id == on_bank.pk
    assert lines[1].duplicate_of_id is None
