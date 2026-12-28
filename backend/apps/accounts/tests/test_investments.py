"""Conto investimento e spostamenti fra conti (ADR 0030)."""

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Account, AccountTransfer
from apps.conftest import AccountFactory
from apps.ingestion.models import StatementImport, StatementLine
from apps.transactions.models import Transaction

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture
def money(tracker, user):
    return SimpleNamespace(
        bank=AccountFactory(tracker=tracker, owner=user, name="BBVA", current_balance=D("1000")),
        fund=AccountFactory(
            tracker=tracker, owner=user, name="Trade Republic", kind="investment",
            current_balance=D("550"), contributed=D("500"),
        ),
    )


@pytest.fixture
def move(api, user, tracker):
    def _move(source, target, amount, day=None, by=None):
        return api(by or user).post(
            reverse("accounttransfer-list", args=[tracker.pk]),
            {"from_account": str(source.pk), "to_account": str(target.pk), "amount": amount,
             "date": (day or timezone.localdate()).isoformat()},
            format="json",
        )

    return _move


def figures(api, user, tracker):
    return api(user).get(reverse("tracker-reconciliation", args=[tracker.pk])).data


def test_il_mercato_non_crea_scarto(api, user, tracker, money):
    before = figures(api, user, tracker)
    assert (before["accounts_balance"], before["investment_gain"]) == ("1500.00", "50.00")
    url = reverse("account-detail", args=[tracker.pk, money.fund.pk])
    assert api(user).patch(url, {"current_balance": "700"}, format="json").status_code == 200
    after = figures(api, user, tracker)
    assert after["delta"] == before["delta"]
    assert after["investment_gain"] == "200.00"


def test_spostare_soldi_non_e_una_spesa(api, user, tracker, money, move):
    before = figures(api, user, tracker)
    response = move(money.bank, money.fund, "200")
    assert response.status_code == 201, response.data
    money.bank.refresh_from_db(), money.fund.refresh_from_db()
    assert money.bank.current_balance == D("800.00")
    assert (money.fund.current_balance, money.fund.contributed) == (D("750.00"), D("700.00"))
    after = figures(api, user, tracker)
    assert (after["delta"], after["investment_gain"]) == (before["delta"], "50.00")
    assert not Transaction.objects.exists()

    detail = reverse("accounttransfer-detail", args=[tracker.pk, response.data["id"]])
    assert api(user).delete(detail).status_code == 204
    money.bank.refresh_from_db(), money.fund.refresh_from_db()
    assert money.bank.current_balance == D("1000.00")
    assert (money.fund.current_balance, money.fund.contributed) == (D("550.00"), D("500.00"))


def test_vendere_tutto_lascia_il_guadagno(api, user, tracker, money, move):
    before = figures(api, user, tracker)["delta"]
    move(money.fund, money.bank, "550")
    money.fund.refresh_from_db()
    assert (money.fund.current_balance, money.fund.contributed) == (D("0.00"), D("-50.00"))
    after = figures(api, user, tracker)
    assert (after["delta"], after["investment_gain"]) == (before, "50.00")


def test_spostamenti_non_validi(tracker, user, partner, money, move):
    other = AccountFactory(tracker=tracker, owner=partner)
    foreign = AccountFactory(owner=user)
    assert move(money.bank, money.bank, "10").status_code == 400
    assert move(money.bank, other, "10").status_code == 400
    assert move(money.bank, foreign, "10").status_code == 400
    assert move(money.bank, money.fund, "0").status_code == 400
    tomorrow = timezone.localdate() + timedelta(days=1)
    assert move(money.bank, money.fund, "10", tomorrow).status_code == 400
    assert not AccountTransfer.objects.exists()


def test_versato_alla_creazione_e_al_cambio_di_tipo(api, user, tracker, money):
    url = reverse("account-list", args=[tracker.pk])
    body = {"owner": str(user.pk), "kind": "investment", "current_balance": "300"}
    client = api(user)
    assert client.post(url, {**body, "name": "A"}, format="json").data["contributed"] == "300.00"
    created = client.post(url, {**body, "name": "B", "contributed": "250"}, format="json")
    assert created.data["contributed"] == "250.00"
    detail = reverse("account-detail", args=[tracker.pk, money.bank.pk])
    assert client.patch(detail, {"contributed": "9"}, format="json").data["contributed"] == "0.00"
    changed = client.patch(detail, {"kind": "investment"}, format="json").data
    assert changed["contributed"] == "1000.00"


@pytest.fixture
def draft(tracker, user, money):
    return StatementImport.objects.create(
        tracker=tracker, source="bank", uploaded_by=user, account=money.bank,
        default_payer=user, status="ready", filename="BBVA",
    )


def test_la_riga_della_banca_si_riconosce_e_si_toglie(
    api, user, tracker, money, move, draft
):
    today = timezone.localdate()

    def line(kind="expense", position=0):
        return StatementLine.objects.create(
            statement=draft, position=position, date=today, title="TRADE REPUBLIC",
            amount=D("200"), type=kind, paid_by=user,
        )

    out, back = line(), line("income", 1)
    transfer = move(money.bank, money.fund, "200", today - timedelta(days=2)).data
    out.refresh_from_db(), back.refresh_from_db()
    assert str(out.account_transfer_id) == transfer["id"]
    assert back.account_transfer_id is None

    rows = api(user).get(reverse("statement-detail", args=[tracker.pk, draft.pk])).data["lines"]
    assert rows[0]["own_transfer"] == {
        "account_name": "Trade Republic", "date": transfer["date"], "recorded": True,
    }
    url = reverse("statement-own-transfers", args=[tracker.pk, draft.pk])
    assert [r["id"] for r in api(user).post(url).data["lines"]] == [str(back.pk)]
    # Una seconda uscita uguale non e' piu' quello spostamento.
    line()
    rows = api(user).get(reverse("statement-detail", args=[tracker.pk, draft.pk])).data["lines"]
    assert all(r["own_transfer"] is None for r in rows)


def test_annullato_lo_spostamento_la_riga_torna_normale(api, user, tracker, money, move, draft):
    line = StatementLine.objects.create(
        statement=draft, date=timezone.localdate(), title="X", amount=D("200"), type="expense",
        paid_by=user,
    )
    transfer = move(money.bank, money.fund, "200").data
    api(user).delete(reverse("accounttransfer-detail", args=[tracker.pk, transfer["id"]]))
    line.refresh_from_db()
    assert line.account_transfer_id is None
    assert Account.objects.get(pk=money.bank.pk).current_balance == D("1000.00")
