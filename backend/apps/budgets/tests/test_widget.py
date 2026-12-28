"""Widget Android: collegamento, budget e spese al volo (ADR 0031)."""

from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.budgets.models import Budget, QuickSpend, WidgetDevice
from apps.conftest import CategoryFactory, TrackerFactory
from apps.trackers.models import Membership

pytestmark = pytest.mark.django_db
UID = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def budget(tracker):
    return Budget.objects.create(
        tracker=tracker, category=CategoryFactory(tracker=tracker, name="Spesa"),
        amount=Decimal("100"),
    )


@pytest.fixture
def phone(api, user):
    code = api(user).post(reverse("widget-devices")).data["code"]
    token = APIClient().post(
        reverse("widget-link"), {"code": code.lower(), "name": "Pixel"}, format="json"
    ).data["token"]
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Widget {token}")
    return client


def spend(client, budget, **extra):
    body = {"id": UID, "budget": str(budget.pk), "amount": "10",
            "spent_at": timezone.now().isoformat(), **extra}
    return client.post(reverse("widget-spends"), body, format="json")


def test_il_codice_vale_una_volta_e_il_token_non_si_salva(api, user):
    code = api(user).post(reverse("widget-devices")).data["code"]
    link = reverse("widget-link")
    first = APIClient().post(link, {"code": code}, format="json")
    assert first.status_code == 201
    assert APIClient().post(link, {"code": code}, format="json").status_code == 400
    assert WidgetDevice.objects.get().token_hash != first.data["token"]


def test_budget_e_spesa_al_volo_dal_telefono(phone, budget):
    assert spend(phone, budget).status_code == 201
    assert spend(phone, budget).status_code == 200  # rimandata dalla coda
    [row] = phone.get(reverse("widget-budgets")).data["budgets"]
    assert (row["name"], row["limit"], row["spent"]) == ("Spesa", "100.00", "10.00")
    assert (row["can_spend"], row["personal"]) == (True, False)
    url = reverse("widget-spend", args=[UID])
    assert phone.delete(url).status_code == 204
    assert phone.delete(url).status_code == 204
    assert not QuickSpend.objects.exists()


def test_il_token_apre_solo_il_widget(phone, tracker, api, user):
    assert phone.get(reverse("transaction-list", args=[tracker.pk])).status_code == 401
    assert phone.get(reverse("widget-devices")).status_code == 401
    # E la sessione dell'app non passa dagli endpoint del widget.
    assert APIClient().get(reverse("widget-budgets")).status_code == 401


def test_scollegato_non_entra_piu(phone, api, user, partner):
    device = WidgetDevice.objects.get()
    url = reverse("widget-device", args=[device.pk])
    api(partner).delete(url)
    assert phone.get(reverse("widget-budgets")).status_code == 200
    api(user).delete(url)
    assert phone.get(reverse("widget-budgets")).status_code == 401


def test_vede_solo_i_budget_che_lo_riguardano(phone, tracker, user, partner, budget, other_user):
    category = CategoryFactory(tracker=tracker)
    theirs = Budget.objects.create(tracker=tracker, category=category, user=partner, amount=9)
    foreign = TrackerFactory(owner=other_user)
    hidden = Budget.objects.create(
        tracker=foreign, category=CategoryFactory(tracker=foreign), amount=9
    )
    rows = phone.get(reverse("widget-budgets")).data["budgets"]
    assert [row["id"] for row in rows] == [str(budget.pk)]
    assert spend(phone, theirs).status_code == 403
    assert spend(phone, hidden).status_code == 404
    Membership.objects.filter(tracker=tracker, user=user).update(role="viewer")
    assert spend(phone, budget).status_code == 404
    assert phone.get(reverse("widget-budgets")).data["budgets"][0]["can_spend"] is False
