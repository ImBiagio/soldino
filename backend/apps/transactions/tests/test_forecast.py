from datetime import date
from decimal import Decimal as D

import pytest
from django.urls import reverse

from apps.transactions.models import Transaction
from apps.transactions.services.reports import forecast
from apps.transactions.services.splits import sync_splits

from ...conftest import CategoryFactory

# Novembre ha 30 giorni: il 15 e' passato esattamente meta' mese.
TODAY = date(2026, 11, 15)


@pytest.fixture
def make_income(db):
    def _make(tracker, *, paid_by, amount, tx_date, splits=None):
        tx = Transaction.objects.create(
            tracker=tracker,
            type=Transaction.Type.INCOME,
            date=tx_date,
            title="Stipendio",
            amount=D(amount),
            paid_by=paid_by,
            created_by=paid_by,
        )
        sync_splits(tx, splits or [{"user": paid_by.pk, "share_pct": D(100)}])
        return tx

    return _make


@pytest.fixture
def three_months(tracker, user, make_expense, make_income):
    """Agosto, settembre e ottobre completi, poi meta' novembre."""
    food = CategoryFactory(tracker=tracker, name="Spesa")
    for month, expense in ((8, "1500.00"), (9, "1000.00"), (10, "500.00")):
        make_income(tracker, paid_by=user, amount="2000.00", tx_date=date(2026, month, 1))
        make_expense(tracker, paid_by=user, amount=expense, tx_date=date(2026, month, 10))
    make_expense(tracker, paid_by=user, amount="300.00", tx_date=date(2026, 8, 20), category=food)
    make_income(tracker, paid_by=user, amount="300.00", tx_date=date(2026, 8, 20))
    make_expense(tracker, paid_by=user, amount="200.00", tx_date=date(2026, 11, 3), category=food)
    make_expense(tracker, paid_by=user, amount="400.00", tx_date=date(2026, 11, 5))
    # Il futuro non e' ancora successo: non entra in nessuna cifra.
    make_expense(tracker, paid_by=user, amount="999.00", tx_date=date(2026, 12, 1))
    return food


def test_media_dei_mesi_completi_e_mese_in_corso(tracker, three_months):
    result = forecast(tracker.pk, today=TODAY, lookback=6, horizon=2)

    # Sei mesi chiesti, ma il tracker parte ad agosto: i mesi prima non contano.
    assert result["months_used"] == 3
    assert [row["month"] for row in result["history"]] == ["2026-08", "2026-09", "2026-10"]
    assert [row["net"] for row in result["history"]] == ["500.00", "1000.00", "1500.00"]
    assert result["average"] == {
        "income": "2100.00",
        "expense": "1100.00",
        "net": "1000.00",
        "savings_rate": 48,
    }

    current = result["current_month"]
    assert current["month"] == "2026-11"
    assert current["elapsed_pct"] == 50
    assert current["expense"] == "600.00"
    assert current["expected_expense"] == "550.00"
    # Gia' speso piu' del solito, e mancano ancora quindici giorni medi.
    assert current["projected_expense"] == "1150.00"
    assert current["projected_income"] == "1050.00"
    assert current["projected_net"] == "-100.00"
    assert current["savings_rate"] == -10


def test_proiezione_del_patrimonio(tracker, three_months):
    result = forecast(tracker.pk, today=TODAY, lookback=6, horizon=2)

    # 6300 di entrate, 3900 di uscite fino a oggi (il 1/12 non c'e').
    assert result["balance_today"] == "2400.00"
    # Fine novembre e' mezzo mese medio piu' in la', poi un mese alla volta.
    assert [p["month"] for p in result["projection"]] == ["2026-11", "2026-12", "2027-01"]
    assert [p["balance"] for p in result["projection"]] == ["2900.00", "3900.00", "4900.00"]
    assert [p["low"] for p in result["projection"]] == ["2650.00", "3150.00", "3650.00"]
    assert [p["high"] for p in result["projection"]] == ["3150.00", "4650.00", "6150.00"]
    assert result["saved_in_horizon"] == "2000.00"


def test_categorie_media_e_mese_in_corso(tracker, three_months):
    rows = forecast(tracker.pk, today=TODAY)["by_category"]
    food = next(row for row in rows if row["category_name"] == "Spesa")
    assert food["category_id"] == str(three_months.pk)
    assert (food["average"], food["current"], food["expected"]) == ("100.00", "200.00", "50.00")
    other = next(row for row in rows if row["category_id"] is None)
    assert (other["average"], other["current"]) == ("1000.00", "400.00")


def test_lookback_corto_guarda_solo_gli_ultimi_mesi(tracker, three_months):
    result = forecast(tracker.pk, today=TODAY, lookback=1, horizon=1)
    assert result["months_used"] == 1
    assert result["average"]["net"] == "1500.00"


def test_un_mese_vuoto_dopo_il_primo_movimento_conta(tracker, user, make_expense):
    make_expense(tracker, paid_by=user, amount="300.00", tx_date=date(2026, 9, 10))
    result = forecast(tracker.pk, today=TODAY, lookback=6)
    assert result["months_used"] == 2
    assert result["average"]["expense"] == "150.00"
    assert result["average"]["savings_rate"] is None


def test_tracker_vuoto(tracker):
    result = forecast(tracker.pk, today=TODAY, horizon=3)
    assert result["months_used"] == 0
    assert result["history"] == []
    assert result["average"]["net"] == "0.00"
    assert {p["balance"] for p in result["projection"]} == {"0.00"}
    assert result["current_month"]["savings_rate"] is None


def test_per_persona_conta_la_quota(tracker, user, partner, make_expense, make_income):
    half = [{"user": user.pk, "share_pct": D(50)}, {"user": partner.pk, "share_pct": D(50)}]
    make_expense(tracker, paid_by=user, amount="400.00", splits=half, tx_date=date(2026, 10, 2))
    make_income(tracker, paid_by=partner, amount="1000.00", tx_date=date(2026, 10, 1))

    mine = forecast(tracker.pk, today=TODAY, user_id=user.pk)
    theirs = forecast(tracker.pk, today=TODAY, user_id=partner.pk)
    assert mine["average"]["expense"] == "200.00"
    assert mine["average"]["income"] == "0.00"
    assert theirs["average"] == {
        "income": "1000.00",
        "expense": "200.00",
        "net": "800.00",
        "savings_rate": 80,
    }
    # Il patrimonio e' quello della curva: la quota, non quanto ha pagato.
    assert mine["balance_today"] == "-200.00"
    assert theirs["balance_today"] == "800.00"


def test_api_forecast(api, user, other_user, tracker, three_months):
    url = reverse("tracker-forecast", args=[tracker.pk])
    response = api(user).get(url, {"lookback": 3, "horizon": 12, "user_id": str(user.pk)})
    assert response.status_code == 200
    assert response.data["lookback"] == 3
    assert len(response.data["projection"]) == 13

    assert api(other_user).get(url).status_code in (403, 404)
    for params in ({"lookback": 0}, {"horizon": 25}, {"user_id": "x"}):
        assert api(user).get(url, params).status_code == 400
