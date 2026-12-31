"""I posti di chi deve ancora entrare (ADR 0027)."""

from datetime import date
from decimal import Decimal

import pytest
from django.core import mail
from django.urls import reverse

from apps.budgets.models import Budget, BudgetAlert
from apps.budgets.services.alerts import check_budgets
from apps.conftest import CategoryFactory, UserFactory
from apps.recurring.models import RecurringRule
from apps.trackers.models import Membership, Tracker
from apps.transactions.models import Settlement, Transaction
from apps.users.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def make_group(api, user):
    def _make(people):
        response = api(user).post(
            reverse("tracker-list"),
            {"name": "Vacanza", "kind": "group", "people": people},
            format="json",
        )
        assert response.status_code == 201, response.data
        tracker = Tracker.objects.get(pk=response.data["id"])
        tracker.join_code = f"codice-{tracker.pk.hex[:8]}"
        tracker.save()
        return tracker

    return _make


def places(tracker):
    return list(
        Membership.objects.filter(tracker=tracker, is_placeholder=True).select_related("user")
    )


def spend(api, user, tracker, amount="100.00", **body):
    response = api(user).post(
        reverse("transaction-list", args=[tracker.pk]),
        {
            "type": "expense",
            "date": "2026-12-20",
            "title": "Cena",
            "amount": amount,
            "paid_by": str(user.pk),
            **(body if "splits_input" in body else {"split_mode": "default", **body}),
        },
        format="json",
    )
    assert response.status_code == 201, response.data
    return Transaction.objects.get(pk=response.data["id"])


def shares(tx):
    return {s.user_id: s.share_amount for s in tx.splits.all()}


def set_people(api, user, tracker, people):
    return api(user).patch(
        reverse("tracker-detail", args=[tracker.pk]), {"people": people}, format="json"
    )


def join(api, person, tracker, **body):
    return api(person).post(
        reverse("join-accept", args=[tracker.join_code]), body, format="json"
    )


def test_divide_per_tutti_prima_che_entrino(api, user, make_group):
    tracker = make_group(4)
    tx = spend(api, user, tracker)
    assert sorted(shares(tx).values()) == [Decimal("25.00")] * 4

    data = api(user).get(reverse("tracker-balances", args=[tracker.pk])).data
    mine = next(b for b in data["balances"] if b["user"]["id"] == str(user.pk))
    assert mine["net"] == "75.00"
    assert [t["amount"] for t in data["suggested_transfers"]] == ["25.00"] * 3
    # L'email inventata non esce dall'API.
    assert "posti.invalid" not in str(data)
    assert "posti.invalid" not in str(
        api(user).get(reverse("tracker-detail", args=[tracker.pk])).data
    )


def test_senza_numero_c_e_solo_chi_crea(api, user):
    response = api(user).post(reverse("tracker-list"), {"name": "Io"}, format="json")
    assert len(response.data["members"]) == 1


def test_chi_entra_dal_link_prende_il_posto(api, user, make_group):
    tracker = make_group(3)
    first, second = places(tracker)
    tx = spend(api, user, tracker, "90.00")
    paid = spend(api, user, tracker, "30.00", paid_by=str(first.user_id))
    Settlement.objects.create(
        tracker=tracker, from_user=first.user, to_user=user, amount=5, date=date(2026, 12, 21)
    )
    rule = RecurringRule.objects.create(
        tracker=tracker, type="expense", title="Box", amount=10, paid_by=first.user,
        frequency="monthly", next_run=date(2027, 1, 1),
        split_template=[{"user": str(first.user_id), "share_pct": "100.00"}],
    )
    before = api(user).get(reverse("tracker-balances", args=[tracker.pk])).data["balances"]

    anna = UserFactory()
    # Un posto non si prende di nascosto: chi entra dice chi e'.
    assert join(api, anna, tracker).status_code == 400
    response = join(api, anna, tracker, place=str(first.pk))
    assert response.status_code == 200, response.data
    assert response.data["is_placeholder"] is False

    assert shares(tx)[anna.pk] == Decimal("30.00")
    paid.refresh_from_db()
    rule.refresh_from_db()
    assert paid.paid_by == anna and rule.paid_by == anna
    assert rule.split_template[0]["user"] == str(anna.pk)
    assert not User.objects.filter(pk=first.user_id).exists()

    # Stessi saldi, stesso ordine: e' cambiato solo chi sono.
    after = api(user).get(reverse("tracker-balances", args=[tracker.pk])).data["balances"]
    assert [b["net"] for b in after] == [b["net"] for b in before]
    assert [b["user"]["id"] for b in after] == [
        str(user.pk), str(anna.pk), str(second.user_id)
    ]
    # Rientrare non prende un secondo posto, e il link lo porta dritto dentro.
    preview = api(anna).get(reverse("join-preview", args=[tracker.join_code])).data
    assert preview["member"] == "active" and preview["tracker_id"] == str(tracker.pk)
    assert preview["places"] == []
    assert join(api, anna, tracker).status_code == 200
    assert len(places(tracker)) == 1


def test_si_sceglie_il_posto(api, user, make_group):
    tracker = make_group(3)
    first, second = places(tracker)
    anna, bruno = UserFactory(), UserFactory()
    preview = reverse("join-preview", args=[tracker.join_code])
    data = api(anna).get(preview).data
    assert data["members"] == 1 and data["free_places"] == 2
    assert data["member"] is None and data["tracker_id"] is None
    assert [p["id"] for p in data["places"]] == [str(first.pk), str(second.pk)]
    # Senza login si sa quanti sono, non come si chiamano.
    anonymous = api().get(preview).data
    assert anonymous["free_places"] == 2 and anonymous["places"] == []

    tx = spend(api, user, tracker, "90.00")
    assert join(api, anna, tracker, place=str(second.pk)).status_code == 200
    assert set(shares(tx)) == {user.pk, first.user_id, anna.pk}
    # Gia' preso: lo si dice, non se ne prende un altro di nascosto.
    assert join(api, bruno, tracker, place=str(second.pk)).status_code == 400
    assert not Membership.objects.filter(tracker=tracker, user=bruno).exists()


def test_il_posto_di_un_altro_tracker_non_vale(api, make_group):
    tracker, other = make_group(2), make_group(2)
    assert join(api, UserFactory(), tracker, place=str(places(other)[0].pk)).status_code == 400
    assert len(places(other)) == 1


def test_finiti_i_posti_si_entra_lo_stesso(api, make_group):
    tracker = make_group(2)
    assert join(api, UserFactory(), tracker, place=str(places(tracker)[0].pk)).status_code == 200
    assert join(api, UserFactory(), tracker).status_code == 200
    assert tracker.active_members().count() == 3


def test_nuovo_membro_non_prende_posti(api, user, make_group):
    tracker = make_group(2)
    tx = spend(api, user, tracker)
    anna = UserFactory()
    assert join(api, anna, tracker, new_member=True).status_code == 200
    # Una persona in piu': il posto resta di chi deve ancora entrare.
    assert len(places(tracker)) == 1 and tracker.active_members().count() == 3
    assert anna.pk not in shares(tx)


def test_invito_per_email_entra_come_se_stesso(api, user, make_group):
    tracker = make_group(3)
    anna = UserFactory()
    tx = spend(api, user, tracker)
    invite = api(user).post(
        reverse("tracker-invite", args=[tracker.pk]),
        {"email": anna.email, "role": "viewer"}, format="json",
    ).data
    token = invite["invite_url"].rsplit("/", 1)[1]
    # La mail e' gia' fra i membri: niente "Chi sei?", ne' dall'invito ne' dal link.
    assert "places" not in api(anna).get(reverse("invite-preview", args=[token])).data
    preview = api(anna).get(reverse("join-preview", args=[tracker.join_code])).data
    assert preview["member"] == "pending" and preview["places"] == []
    assert preview["role"] == "viewer"
    response = join(api, anna, tracker)
    assert response.status_code == 200, response.data
    membership = Membership.objects.get(tracker=tracker, user=anna)
    assert str(membership.pk) == invite["id"] and membership.role == "viewer"
    # Entra come se stessa: i posti restano di chi e' stato aggiunto a mano.
    assert len(places(tracker)) == 2 and anna.pk not in shares(tx)
    assert api(anna).post(reverse("invite-accept", args=[token])).status_code == 200
    assert tracker.active_members().count() == 4


def test_uno_in_meno_e_la_sua_parte_si_ridivide(api, user, make_group):
    tracker = make_group(3)
    first, second = places(tracker)
    tx = spend(api, user, tracker)  # 33,34 / 33,33 / 33,33
    exact = spend(api, user, tracker, "10.00", splits_input=[
        {"user": str(user.pk), "share_amount": "1.01"},
        {"user": str(first.user_id), "share_amount": "3.03"},
        {"user": str(second.user_id), "share_amount": "5.96"},
    ])
    response = set_people(api, user, tracker, 2)
    assert response.status_code == 200, response.data
    assert len(response.data["members"]) == 2
    assert shares(tx) == {user.pk: Decimal("50.00"), first.user_id: Decimal("50.00")}
    assert shares(exact) == {user.pk: Decimal("2.50"), first.user_id: Decimal("7.50")}


def test_uno_in_piu_vale_da_adesso(api, user, make_group):
    tracker = make_group(2)
    old = spend(api, user, tracker)
    response = set_people(api, user, tracker, 4)
    assert len(response.data["members"]) == 4
    assert [m["display_name"] for m in response.data["members"]][1:] == [
        "Persona 2", "Persona 3", "Persona 4"
    ]
    assert len(shares(old)) == 2
    assert len(shares(spend(api, user, tracker))) == 4


def test_chi_ha_pagato_non_si_toglie(api, user, make_group):
    tracker = make_group(3)
    _first, second = places(tracker)
    spend(api, user, tracker, paid_by=str(second.user_id))
    # C'e' un altro posto da togliere: si toglie quello.
    assert set_people(api, user, tracker, 2).status_code == 200
    assert [p.pk for p in places(tracker)] == [second.pk]
    assert set_people(api, user, tracker, 1).status_code == 400
    url = reverse("membership-detail", args=[tracker.pk, second.pk])
    assert api(user).delete(url).status_code == 400
    assert [p.pk for p in places(tracker)] == [second.pk]


def test_una_spesa_tutta_sua_blocca(api, user, make_group):
    tracker = make_group(2)
    place = places(tracker)[0]
    tx = spend(api, user, tracker, split_mode="others")
    assert shares(tx) == {place.user_id: Decimal("100.00")}
    assert set_people(api, user, tracker, 1).status_code == 400
    assert shares(tx) == {place.user_id: Decimal("100.00")}


def test_togliere_un_posto_aggiorna_le_ricorrenze(api, user, make_group):
    tracker = make_group(3)
    first, second = places(tracker)
    rule = RecurringRule.objects.create(
        tracker=tracker, type="expense", title="Box", amount=10, paid_by=user,
        frequency="monthly", next_run=date(2027, 1, 1),
        split_template=[
            {"user": str(pk), "share_pct": "33.33"}
            for pk in (user.pk, first.user_id, second.user_id)
        ],
    )
    url = reverse("membership-detail", args=[tracker.pk, first.pk])
    assert api(user).delete(url).status_code == 204
    rule.refresh_from_db()
    assert [row["user"] for row in rule.split_template] == [str(user.pk), str(second.user_id)]


def test_mai_meno_di_chi_c_e_gia(api, user, tracker, partner):
    assert set_people(api, user, tracker, 1).status_code == 400
    assert set_people(api, user, tracker, 0).status_code == 400
    assert set_people(api, user, tracker, 51).status_code == 400
    assert set_people(api, partner, tracker, 5).status_code == 403
    assert tracker.active_members().count() == 2


def test_nome_del_posto(api, user, make_group):
    tracker = make_group(2)
    place = places(tracker)[0]
    url = reverse("membership-detail", args=[tracker.pk, place.pk])
    assert api(user).patch(url, {"place_name": "Marco"}, format="json").data[
        "display_name"
    ] == "Marco"
    # Il nome di una persona vera sta su cornhub.
    mine = Membership.objects.get(tracker=tracker, user=user)
    url = reverse("membership-detail", args=[tracker.pk, mine.pk])
    assert api(user).patch(url, {"place_name": "X"}, format="json").status_code == 400


def test_duplicare_rifa_i_posti(api, user, make_group):
    tracker = make_group(3)
    response = api(user).post(
        reverse("tracker-duplicate", args=[tracker.pk]), {"name": "Copia"}, format="json"
    )
    copy = Tracker.objects.get(pk=response.data["id"])
    assert len(places(copy)) == 2
    assert not {p.user_id for p in places(copy)} & {p.user_id for p in places(tracker)}


def test_budget_personale_di_un_posto(api, user, make_group):
    tracker = make_group(3)
    first, second = places(tracker)
    food, fun = CategoryFactory(tracker=tracker), CategoryFactory(tracker=tracker)
    mine = Budget.objects.create(tracker=tracker, category=food, user=first.user, amount=50)
    Budget.objects.create(tracker=tracker, category=fun, user=second.user, amount=50)

    copy_id = api(user).post(
        reverse("tracker-duplicate", args=[tracker.pk]), {"name": "Copia"}, format="json"
    ).data["id"]
    copied = set(Budget.objects.filter(tracker=copy_id).values_list("user_id", flat=True))
    assert copied == {p.user_id for p in places(Tracker.objects.get(pk=copy_id))}

    # Chi entra eredita il budget del suo posto; tolto un posto, sparisce anche il budget.
    anna = UserFactory()
    assert join(api, anna, tracker, place=str(first.pk)).status_code == 200
    mine.refresh_from_db()
    assert mine.user == anna
    assert set_people(api, user, tracker, 2).status_code == 200
    assert not Budget.objects.filter(tracker=tracker, category=fun).exists()


def test_nessun_avviso_ai_posti_liberi(
    api, user, make_group, django_capture_on_commit_callbacks
):
    tracker = make_group(3)
    food = CategoryFactory(tracker=tracker)
    Budget.objects.create(tracker=tracker, category=food, amount=10)
    spend(api, user, tracker, category=str(food.pk), date=date.today().isoformat())
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        BudgetAlert.objects.all().delete()
        assert check_budgets(tracker) == 1
    assert {to for m in mail.outbox for to in m.to} <= {user.email}
