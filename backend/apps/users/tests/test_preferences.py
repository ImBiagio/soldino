"""Preferenze dell'utente salvate su /api/me: ordine e voci nascoste del menu."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.django_db


def test_ordine_del_menu_si_salva(user, api):
    client = api(user)
    response = client.patch(
        "/api/me", {"nav_order": ["conti", "oggi", "da-rivedere"]}, format="json"
    )
    assert response.status_code == 200
    assert response.data["nav_order"] == ["conti", "oggi", "da-rivedere"]
    user.refresh_from_db()
    assert user.nav_order == ["conti", "oggi", "da-rivedere"]
    assert client.get("/api/me").data["nav_order"] == ["conti", "oggi", "da-rivedere"]


def test_voci_nascoste_si_salvano_senza_toccare_l_ordine(user, api):
    client = api(user)
    client.patch("/api/me", {"nav_order": ["conti", "oggi"]}, format="json")
    response = client.patch("/api/me", {"nav_hidden": ["grafici", "banca"]}, format="json")
    assert response.status_code == 200
    data = client.get("/api/me").data
    assert data["nav_hidden"] == ["grafici", "banca"]
    assert data["nav_order"] == ["conti", "oggi"]

    assert client.patch("/api/me", {"nav_hidden": []}, format="json").status_code == 200
    assert client.get("/api/me").data["nav_hidden"] == []


@pytest.mark.parametrize("field", ["nav_order", "nav_hidden"])
@pytest.mark.parametrize(
    "value",
    [
        "conti",
        ["conti", "conti"],
        ["Conti"],
        ["<script>"],
        [1, 2],
        [f"voce-{n}" for n in range(31)],
    ],
)
def test_menu_rifiuta_valori_sporchi(user, api, field, value):
    response = api(user).patch("/api/me", {field: value}, format="json")
    assert response.status_code == 400
    assert field in response.data
