"""Budget, spese al volo e avvisi (ADR 0028)."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest import mock

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from apps.budgets.models import Budget, BudgetAlert, QuickSpend
from apps.budgets.services.alerts import check_budgets
from apps.budgets.services.status import budgets_status
from apps.conftest import AccountFactory, CategoryFactory
from apps.ingestion.models import StatementImport, StatementLine
from apps.transactions.models import Transaction

pytestmark = pytest.mark.django_db
D = Decimal
MARCH = date(2026, 3, 1)


def at(day, hour=12, month=3):
    return timezone.make_aware(datetime(2026, month, day, hour))


@pytest.fixture
def groceries(tracker):
    return CategoryFactory(tracker=tracker, name="Spesa")


@pytest.fixture
def budget(tracker, groceries):
    budget = Budget.objects.create(tracker=tracker, category=groceries, amount=D("400"))
    Budget.objects.filter(pk=budget.pk).update(created_at=at(1, month=1))
    budget.refresh_from_db()
    return budget


@pytest.fixture
def spend(user):
    def _spend(budget, amount, when, by=None):
        return QuickSpend.objects.create(
            budget=budget, user=by or user, amount=D(amount), spent_at=when
        )

    return _spend


@pytest.fixture
def expense(tracker, user, groceries, make_expense):
    """Una spesa con la data e il momento di registrazione voluti."""

    def _expense(amount, day, *, recorded=None, **kwargs):
        tx = make_expense(tracker, paid_by=kwargs.pop("paid_by", user), amount=amount,
                          tx_date=day, category=kwargs.pop("category", groceries), **kwargs)
        recorded = recorded or at(28)
        Transaction.objects.filter(pk=tx.pk).update(created_at=recorded)
        return tx

    return _expense


def status_of(tracker, month=MARCH):
    [status] = budgets_status(tracker, month)
    return status


def test_conta_movimenti_e_spese_al_volo_del_mese(tracker, budget, spend, expense):
    expense("50.00", date(2026, 3, 2))
    expense("70.00", date(2026, 2, 20))
    expense("30.00", date(2026, 3, 2), category=CategoryFactory(tracker=tracker))
    spend(budget, "10", at(20))
    spend(budget, "99", at(20, month=2))
    status = status_of(tracker)
    assert (status.registered, status.quick) == (D("50.00"), D("10.00"))
    assert (status.spent, status.remaining, status.percent) == (D("60.00"), D("340.00"), 15)


def test_il_movimento_vero_sostituisce_la_spesa_al_volo(tracker, budget, spend, expense):
    tap = spend(budget, "20", at(5))
    tx = expense("18.50", date(2026, 3, 5))
    status = status_of(tracker)
    assert status.spent == D("18.50")
    assert status.spends == [(tap, tx.pk)]


@pytest.mark.parametrize(
    "amount,day",
    [
        ("60.00", date(2026, 3, 5)),  # importo lontano
        ("20.00", date(2026, 3, 12)),  # troppi giorni dopo
        ("20.00", date(2026, 3, 3)),  # troppo prima
    ],
)
def test_un_movimento_diverso_non_sostituisce(tracker, budget, spend, expense, amount, day):
    spend(budget, "20", at(5))
    expense(amount, day)
    assert status_of(tracker).spent == D(amount) + 20


def test_un_movimento_gia_registrato_non_mangia_il_tocco(tracker, budget, spend, expense):
    """Chi preme il tasto deve sempre vedere il contatore scendere."""
    expense("20.00", date(2026, 3, 5), recorded=at(5, 9))
    spend(budget, "20", at(5, 18))
    assert status_of(tracker).spent == D("40.00")


def test_abbinamento_uno_a_uno_e_il_piu_vicino(tracker, budget, spend, expense):
    ten, twenty = spend(budget, "10", at(5)), spend(budget, "20", at(5))
    tx = expense("18.50", date(2026, 3, 5))
    status = status_of(tracker)
    assert {s.pk: m for s, m in status.spends} == {twenty.pk: tx.pk, ten.pk: None}
    assert status.spent == D("28.50")


def test_il_movimento_di_un_altra_persona_non_sostituisce(
    tracker, partner, budget, spend, expense
):
    spend(budget, "20", at(5))
    expense("20.00", date(2026, 3, 5), paid_by=partner)
    assert status_of(tracker).spent == D("40.00")


def test_a_cavallo_di_due_mesi_non_conta_due_volte(tracker, budget, spend, expense):
    spend(budget, "20", at(31))
    expense("20.00", date(2026, 4, 1), recorded=at(2, month=4))
    assert status_of(tracker).spent == D("0.00")
    assert status_of(tracker, date(2026, 4, 1)).spent == D("20.00")


def test_budget_di_una_persona_conta_la_sua_quota(
    tracker, user, partner, budget, groceries, expense
):
    Budget.objects.create(tracker=tracker, category=groceries, user=user, amount=D("100"))
    expense("50.00", date(2026, 3, 2), splits=[
        {"user": user.pk, "share_pct": D("50")}, {"user": partner.pk, "share_pct": D("50")},
    ])
    expense("30.00", date(2026, 3, 3), paid_by=partner)
    spent = {s.budget.user_id: s.spent for s in budgets_status(tracker, MARCH)}
    assert spent == {None: D("80.00"), user.pk: D("25.00")}


def test_le_righe_da_rivedere_si_vedono_ma_non_scalano(tracker, user, budget, groceries):
    statement = StatementImport.objects.create(
        tracker=tracker, source="bank", uploaded_by=user, default_payer=user, status="ready",
        account=AccountFactory(tracker=tracker, owner=user),
    )
    StatementLine.objects.create(
        statement=statement, date=date(2026, 3, 4), title="Coop", amount=D("12"),
        type="expense", category=groceries, paid_by=user,
    )
    status = status_of(tracker)
    assert (status.spent, status.to_review) == (D("0.00"), D("12.00"))


# --------------------------------------------------------------------- API --


def test_crud_e_stato(api, user, tracker, groceries):
    client, url = api(user), reverse("budget-list", args=[tracker.pk])
    created = client.post(url, {"category": str(groceries.pk), "amount": "300",
                                "quick_amounts": [20, 5, 5]}, format="json")
    assert created.status_code == 201, created.data
    assert created.data["quick_amounts"] == [5, 20]
    again = client.post(url, {"category": str(groceries.pk), "amount": "1"}, format="json")
    assert again.status_code == 400
    spends = reverse("budget-spends", args=[tracker.pk, created.data["id"]])
    assert client.post(spends, {"amount": "20"}, format="json").status_code == 201
    [row] = client.get(url).data["budgets"]
    assert (row["spent"], row["remaining"], row["quick"]) == ("20.00", "280.00", "20.00")
    detail = reverse("budget-spend-detail",
                     args=[tracker.pk, row["id"], row["spends"][0]["id"]])
    assert client.delete(detail).status_code == 204
    assert client.get(url).data["budgets"][0]["spent"] == "0.00"
    assert not Transaction.objects.exists()
    assert client.get(url, {"month": "boh"}).status_code == 400


def test_solo_categorie_di_spesa_del_tracker(api, user, tracker):
    url = reverse("budget-list", args=[tracker.pk])
    for category in (CategoryFactory(), CategoryFactory(tracker=tracker, type="income")):
        response = api(user).post(url, {"category": str(category.pk), "amount": "1"},
                                  format="json")
        assert response.status_code == 400


def test_lo_stesso_invio_ripetuto_conta_una_volta(api, user, partner, tracker, budget):
    url = reverse("budget-spends", args=[tracker.pk, budget.pk])
    body = {"id": "11111111-1111-4111-8111-111111111111", "amount": "10"}
    assert api(user).post(url, body, format="json").status_code == 201
    assert api(user).post(url, body, format="json").status_code == 200
    assert QuickSpend.objects.count() == 1
    # Annullata e poi rimandata dalla coda: resta annullata.
    QuickSpend.objects.get().delete()
    assert api(user).post(url, body, format="json").status_code == 200
    assert not QuickSpend.objects.exists()
    assert api(partner).post(url, body, format="json").status_code == 400


def test_orologio_del_telefono_avanti(api, user, tracker, budget):
    url = reverse("budget-spends", args=[tracker.pk, budget.pk])
    future = (timezone.now() + timedelta(days=3)).isoformat()
    api(user).post(url, {"amount": "10", "spent_at": future}, format="json")
    assert QuickSpend.objects.get().spent_at <= timezone.now()


def test_non_si_segna_sul_budget_di_un_altro(api, user, partner, tracker, groceries, spend,
                                             budget):
    mine = Budget.objects.create(tracker=tracker, category=groceries, user=user, amount=D("10"))
    url = reverse("budget-spends", args=[tracker.pk, mine.pk])
    assert api(partner).post(url, {"amount": "1"}, format="json").status_code == 403
    tap = spend(budget, "5", timezone.now())
    url = reverse("budget-spend-detail", args=[tracker.pk, budget.pk, tap.pk])
    assert api(partner).delete(url).status_code == 404


def test_i_budget_seguono_la_copia_del_tracker(api, user, tracker, budget):
    response = api(user).post(reverse("tracker-duplicate", args=[tracker.pk]),
                              {"name": "2027"}, format="json")
    copy = Budget.objects.get(tracker_id=response.data["id"])
    assert copy.amount == D("400.00")
    assert copy.category.tracker_id == copy.tracker_id


# ------------------------------------------------------------------ avvisi --


@pytest.fixture
def alerts(tracker, django_capture_on_commit_callbacks):
    def _alerts(today):
        mail.outbox.clear()
        with mock.patch("apps.users.push.send", return_value=1), \
                django_capture_on_commit_callbacks(execute=True):
            check_budgets(tracker, today)
        return sorted((m.to[0], m.subject) for m in mail.outbox)

    return _alerts


def test_ogni_soglia_avvisa_una_volta(tracker, user, partner, budget, expense, alerts):
    today = date(2026, 3, 20)
    expense("300.00", date(2026, 3, 2))
    assert alerts(today) == []
    expense("30.00", date(2026, 3, 3))
    everyone = sorted([user.email, partner.email])
    assert alerts(today) == [(e, "Budget Spesa al 82%") for e in everyone]
    assert "Spesi 330,00 € su 400,00 € a marzo." in mail.outbox[0].body
    assert alerts(today) == []
    expense("90.00", date(2026, 3, 4))
    assert alerts(today) == [(e, "Budget Spesa finito") for e in everyone]
    assert alerts(today) == []


def test_due_soglie_insieme_un_avviso_solo(user, budget, expense, alerts):
    expense("500.00", date(2026, 3, 2))
    assert alerts(date(2026, 3, 20)) == [(user.email, "Budget Spesa finito")]
    assert BudgetAlert.objects.count() == 2


def test_il_budget_personale_avvisa_solo_lui(tracker, user, partner, groceries, expense, alerts):
    budget = Budget.objects.create(tracker=tracker, category=groceries, user=partner,
                                   amount=D("10"))
    Budget.objects.filter(pk=budget.pk).update(created_at=at(1))
    expense("10.00", date(2026, 3, 2), paid_by=partner)
    assert [to for to, _subject in alerts(date(2026, 3, 20))] == [partner.email]


def test_a_inizio_mese_guarda_anche_quello_chiuso(budget, expense, alerts):
    expense("500.00", date(2026, 3, 30))
    assert alerts(date(2026, 4, 9)) == []
    assert len(alerts(date(2026, 4, 2))) == 1
    assert "a marzo" in mail.outbox[0].body


def test_cambiare_il_limite_fa_ripartire_gli_avvisi(api, user, tracker, budget, expense, alerts):
    expense("400.00", date(2026, 3, 2))
    assert len(alerts(date(2026, 3, 20))) == 1
    api(user).patch(reverse("budget-detail", args=[tracker.pk, budget.pk]),
                    {"amount": "450"}, format="json")
    assert alerts(date(2026, 3, 20)) == [(user.email, "Budget Spesa al 88%")]


def test_registrare_una_spesa_fa_partire_il_controllo(
    tracker, user, groceries, make_expense, django_capture_on_commit_callbacks
):
    Budget.objects.create(tracker=tracker, category=groceries, amount=D("10"))
    with mock.patch("apps.users.push.send", return_value=1), \
            django_capture_on_commit_callbacks(execute=True):
        for _ in range(3):
            make_expense(tracker, paid_by=user, amount="20.00", category=groceries,
                         tx_date=timezone.localdate())
    assert [m.subject for m in mail.outbox] == ["Budget Spesa finito"]
