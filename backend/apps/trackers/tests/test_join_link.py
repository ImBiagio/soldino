import pytest
from django.urls import reverse

from apps.conftest import UserFactory
from apps.trackers.models import Membership

pytestmark = pytest.mark.django_db


def _create_link(api, owner, tracker, role="editor"):
    response = api(owner).post(
        reverse("tracker-join-link", args=[tracker.pk]), {"role": role}, format="json"
    )
    assert response.status_code == 200, response.data
    return response.data["url"]


def _code(url):
    return url.rsplit("/", 1)[1]


def test_il_proprietario_crea_il_link(api, user, tracker):
    url = _create_link(api, user, tracker)
    assert url.startswith("https://app.test/entra/")
    got = api(user).get(reverse("tracker-join-link", args=[tracker.pk]))
    assert got.data == {"url": url, "role": "editor"}


def test_link_spento_di_default(api, user, tracker):
    got = api(user).get(reverse("tracker-join-link", args=[tracker.pk]))
    assert got.data["url"] is None


@pytest.mark.parametrize("method", ["get", "post", "patch", "delete"])
def test_solo_il_proprietario_gestisce_il_link(api, tracker, partner, other_user, method):
    url = reverse("tracker-join-link", args=[tracker.pk])
    assert getattr(api(partner), method)(url).status_code == 403
    assert getattr(api(other_user), method)(url).status_code in (403, 404)


def test_mai_proprietario_dal_link(api, user, tracker):
    response = api(user).post(
        reverse("tracker-join-link", args=[tracker.pk]), {"role": "owner"}, format="json"
    )
    assert response.status_code == 400


def test_anteprima_pubblica(api, user, tracker):
    code = _code(_create_link(api, user, tracker, role="viewer"))
    response = api().get(reverse("join-preview", args=[code]))
    assert response.status_code == 200
    assert response.data["tracker_name"] == tracker.name
    assert response.data["role"] == "viewer"
    assert response.data["members"] == 1


def test_chiunque_entra_col_ruolo_del_link(api, user, tracker):
    code = _code(_create_link(api, user, tracker, role="viewer"))
    newcomer = UserFactory()
    response = api(newcomer).post(reverse("join-accept", args=[code]))
    assert response.status_code == 200, response.data
    assert response.data["tracker_id"] == str(tracker.pk)
    membership = Membership.objects.get(tracker=tracker, user=newcomer)
    assert membership.status == Membership.Status.ACTIVE
    assert membership.role == Membership.Role.VIEWER
    # Rientrare col link non crea doppioni.
    assert api(newcomer).post(reverse("join-accept", args=[code])).status_code == 200
    assert Membership.objects.filter(tracker=tracker, user=newcomer).count() == 1


def test_serve_il_login_per_entrare(api, user, tracker):
    code = _code(_create_link(api, user, tracker))
    assert api().post(reverse("join-accept", args=[code])).status_code == 401


def test_invito_per_email_in_sospeso_diventa_attivo(api, user, tracker):
    newcomer = UserFactory()
    pending = Membership.objects.create(
        tracker=tracker, invited_email=newcomer.email, role=Membership.Role.VIEWER
    )
    code = _code(_create_link(api, user, tracker, role="editor"))
    assert api(newcomer).post(reverse("join-accept", args=[code])).status_code == 200
    pending.refresh_from_db()
    assert pending.user == newcomer
    assert pending.status == Membership.Status.ACTIVE
    assert pending.role == Membership.Role.VIEWER


def test_chi_e_stato_tolto_non_rientra(api, user, tracker, partner):
    Membership.objects.filter(tracker=tracker, user=partner).update(
        status=Membership.Status.REVOKED
    )
    code = _code(_create_link(api, user, tracker))
    assert api(partner).post(reverse("join-accept", args=[code])).status_code == 403


def test_rigenerare_o_spegnere_invalida_il_vecchio(api, user, tracker):
    old = _code(_create_link(api, user, tracker))
    new = _code(_create_link(api, user, tracker))
    assert old != new
    assert api().get(reverse("join-preview", args=[old])).status_code == 400
    assert api().get(reverse("join-preview", args=[new])).status_code == 200

    off = api(user).delete(reverse("tracker-join-link", args=[tracker.pk]))
    assert off.data["url"] is None
    newcomer = UserFactory()
    assert api(newcomer).post(reverse("join-accept", args=[new])).status_code == 400


def test_tracker_archiviato_non_accetta(api, user, tracker):
    code = _code(_create_link(api, user, tracker))
    api(user).post(reverse("tracker-archive", args=[tracker.pk]))
    assert api(UserFactory()).post(reverse("join-accept", args=[code])).status_code == 400


def test_cambiare_ruolo_tiene_il_link(api, user, tracker):
    url = _create_link(api, user, tracker)
    response = api(user).patch(
        reverse("tracker-join-link", args=[tracker.pk]), {"role": "viewer"}, format="json"
    )
    assert response.data == {"url": url, "role": "viewer"}
