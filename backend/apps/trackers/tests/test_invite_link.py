import pytest
from django.urls import reverse

from apps.trackers.models import Membership

pytestmark = pytest.mark.django_db


def _invite(api, owner, tracker, email="nuovo@soldino.test"):
    return api(owner).post(
        reverse("tracker-invite", args=[tracker.pk]),
        {"email": email, "role": "editor", "default_share_pct": "50.00"},
        format="json",
    )


def test_invito_restituisce_il_link(api, user, tracker, mailoutbox,
                                    django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        response = _invite(api, user, tracker)
    assert response.status_code == 201, response.data
    url = response.data["invite_url"]
    assert url.startswith("https://app.test/inviti/")
    # Lo stesso link che arriva per email.
    assert url in mailoutbox[0].body


def test_link_di_un_invito_in_sospeso_si_riapre_e_funziona(api, user, tracker, other_user):
    membership_id = _invite(api, user, tracker, other_user.email).data["id"]
    response = api(user).get(
        reverse("membership-invite-link", args=[tracker.pk, membership_id])
    )
    assert response.status_code == 200
    token = response.data["invite_url"].rsplit("/", 1)[1]

    accepted = api(other_user).post(reverse("invite-accept", args=[token]))
    assert accepted.status_code == 200, accepted.data
    assert Membership.objects.get(pk=membership_id).status == Membership.Status.ACTIVE


def test_solo_il_proprietario_vede_il_link(api, user, tracker, partner):
    membership_id = _invite(api, user, tracker).data["id"]
    response = api(partner).get(
        reverse("membership-invite-link", args=[tracker.pk, membership_id])
    )
    assert response.status_code == 403


def test_niente_link_per_chi_ha_gia_accettato(api, user, tracker, partner):
    membership = Membership.objects.get(tracker=tracker, user=partner)
    response = api(user).get(
        reverse("membership-invite-link", args=[tracker.pk, membership.pk])
    )
    assert response.status_code == 400


def test_estraneo_non_vede_il_link(api, user, tracker, other_user):
    membership_id = _invite(api, user, tracker).data["id"]
    response = api(other_user).get(
        reverse("membership-invite-link", args=[tracker.pk, membership_id])
    )
    assert response.status_code in (403, 404)
