from datetime import date

import pytest
from django.urls import reverse

from apps.conftest import AccountFactory
from apps.ingestion.models import StatementImport, StatementLine
from apps.ingestion.services.transfers import refresh_own_transfers

pytestmark = pytest.mark.django_db


def _draft(tracker, user, account):
    return StatementImport.objects.create(
        tracker=tracker, source=StatementImport.Source.BANK, uploaded_by=user,
        filename=account.name, account=account, default_payer=account.owner,
        status=StatementImport.Status.READY,
    )


def _line(draft, kind, amount, day, title="RICARICA"):
    return StatementLine.objects.create(
        statement=draft, date=day, title=title, amount=amount, type=kind,
        paid_by=draft.default_payer, external_id=f"{title}-{day}-{amount}-{kind}",
    )


@pytest.fixture
def drafts(user, tracker):
    bank = _draft(
        tracker, user, AccountFactory(tracker=tracker, owner=user, name="Credit Agricole")
    )
    card = _draft(tracker, user, AccountFactory(tracker=tracker, owner=user, name="Hype"))
    return bank, card


def test_uscita_ed_entrata_uguali_su_due_conti_sono_un_giroconto(api, user, tracker, drafts):
    bank, card = drafts
    out = _line(bank, "expense", "500.00", date(2026, 11, 27))
    into = _line(card, "income", "500.00", date(2026, 11, 30), title="RICARICA HYPE")
    spesa = _line(bank, "expense", "42.00", date(2026, 11, 27), title="ESSELUNGA")

    response = api(user).get(reverse("statement-detail", args=[tracker.pk, bank.pk]))
    by_id = {line["id"]: line for line in response.data["lines"]}
    assert by_id[str(out.pk)]["own_transfer"] == {
        "account_name": "Hype", "date": "2026-11-30", "recorded": False,
    }
    assert by_id[str(spesa.pk)]["own_transfer"] is None
    into.refresh_from_db()
    assert into.transfer_pair_id == out.pk


def test_troppo_lontane_o_di_un_altra_persona_non_sono_un_giroconto(
    user, partner, tracker, drafts
):
    bank, card = drafts
    _line(bank, "expense", "500.00", date(2026, 11, 20))
    _line(card, "income", "500.00", date(2026, 11, 30))  # dieci giorni dopo
    theirs = _draft(tracker, partner, AccountFactory(tracker=tracker, owner=partner, name="BBVA"))
    _line(bank, "expense", "80.00", date(2026, 11, 20), title="REGALO")
    _line(theirs, "income", "80.00", date(2026, 11, 20), title="REGALO")  # soldi dati a un altro
    assert refresh_own_transfers(bank) == 0
    assert not StatementLine.objects.filter(transfer_pair__isnull=False).exists()


def test_una_riga_sta_in_una_coppia_sola_e_vince_la_piu_vicina(user, tracker, drafts):
    bank, card = drafts
    first = _line(bank, "expense", "500.00", date(2026, 11, 27))
    second = _line(bank, "expense", "500.00", date(2026, 12, 1), title="RICARICA 2")
    into = _line(card, "income", "500.00", date(2026, 11, 30))
    refresh_own_transfers(bank)
    second.refresh_from_db()
    first.refresh_from_db()
    assert second.transfer_pair_id == into.pk  # un giorno contro tre
    assert first.transfer_pair_id is None


def test_togli_i_giroconti_toglie_le_due_righe_e_chiude_la_bozza_vuota(
    api, user, tracker, drafts
):
    bank, card = drafts
    _line(bank, "expense", "500.00", date(2026, 11, 27))
    _line(card, "income", "500.00", date(2026, 11, 30))
    spesa = _line(bank, "expense", "42.00", date(2026, 11, 27), title="ESSELUNGA")

    response = api(user).post(reverse("statement-own-transfers", args=[tracker.pk, bank.pk]))
    assert response.status_code == 200, response.data
    assert [line["id"] for line in response.data["lines"]] == [str(spesa.pk)]
    assert not StatementLine.objects.filter(statement=card).exists()
    assert not StatementImport.objects.filter(pk=card.pk).exists()  # rimasta vuota


def test_la_coppia_si_scioglie_se_una_riga_cambia(api, user, tracker, drafts):
    bank, card = drafts
    out = _line(bank, "expense", "500.00", date(2026, 11, 27))
    into = _line(card, "income", "500.00", date(2026, 11, 30))
    refresh_own_transfers(bank)
    into.amount = "499.00"
    into.save()
    refresh_own_transfers(bank)
    out.refresh_from_db()
    into.refresh_from_db()
    assert (out.transfer_pair_id, into.transfer_pair_id) == (None, None)
