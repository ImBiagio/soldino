"""Notifiche push sul telefono (ADR 0028)."""

from __future__ import annotations

from unittest import mock

import pytest
from django.test import override_settings

from apps.users import push
from apps.users.models import PushSubscription

SUB = {"endpoint": "https://push.test/abc", "keys": {"p256dh": "chiave", "auth": "segreto"}}
KEYS = {"VAPID_PUBLIC_KEY": "pubblica", "VAPID_PRIVATE_KEY": "privata"}


@pytest.mark.django_db
def test_push_off_without_keys(api, user):
    r = api(user).get("/api/push")
    assert r.json() == {"enabled": False, "public_key": "", "devices": 0}
    assert push.send(user, "Titolo", "Testo") == 0


@pytest.mark.django_db
@override_settings(**KEYS)
def test_subscribe_and_unsubscribe(api, user, other_user):
    client = api(user)
    assert client.get("/api/push").json() == {
        "enabled": True, "public_key": "pubblica", "devices": 0,
    }
    assert client.post("/api/push", SUB, format="json").json()["devices"] == 1
    # Di nuovo (chiavi rinnovate): stesso dispositivo.
    assert client.post("/api/push", SUB, format="json").json()["devices"] == 1
    # Lo stesso telefono con un altro account passa all'altro account.
    assert api(other_user).post("/api/push", SUB, format="json").json()["devices"] == 1
    assert client.get("/api/push").json()["devices"] == 0
    r = api(other_user).delete("/api/push", {"endpoint": SUB["endpoint"]}, format="json")
    assert r.json()["devices"] == 0
    r = client.post("/api/push", {"endpoint": SUB["endpoint"]}, format="json")
    assert r.status_code == 400


@pytest.mark.django_db
@override_settings(**KEYS)
def test_send_drops_expired_subscriptions(user):
    from pywebpush import WebPushException

    ok = PushSubscription.objects.create(user=user, endpoint="https://push.test/ok",
                                         p256dh="k", auth="a")
    PushSubscription.objects.create(user=user, endpoint="https://push.test/gone",
                                    p256dh="k", auth="a")

    def fake(subscription_info, **kwargs):
        if subscription_info["endpoint"].endswith("gone"):
            raise WebPushException("gone", response=mock.Mock(status_code=410))
        assert '"url": "/liste/1"' in kwargs["data"]

    with mock.patch("pywebpush.webpush", side_effect=fake):
        assert push.send(user, "Conti letti", "Testo", url="/liste/1") == 1
    assert list(PushSubscription.objects.all()) == [ok]
