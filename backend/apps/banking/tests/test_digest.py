"""Il riepilogo della lettura programmata (ADR 0027)."""

from datetime import timedelta
from unittest import mock

import pytest
from django.core import mail
from django.utils import timezone

from apps.banking.models import BankAccount, BankConnection
from apps.banking.services.enablebanking import BankingError
from apps.banking.tasks import sync_all_bank_accounts
from apps.conftest import AccountFactory

from .test_banking import app, fake, linked, pem, tx  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def push():
    with mock.patch("apps.users.push.send", return_value=1) as send:
        yield send


@pytest.fixture
def run(django_capture_on_commit_callbacks):
    def _run(**kwargs):
        with django_capture_on_commit_callbacks(execute=True):
            return sync_all_bank_accounts(**kwargs)

    return _run


@pytest.fixture
def second(linked):  # noqa: F811
    account = AccountFactory(tracker=linked.account.tracker, owner=linked.account.owner,
                             name="Hype")
    return BankAccount.objects.create(connection=linked.connection, uid="uid-2", account=account)


def test_un_solo_riepilogo_per_due_conti(linked, second, fake, push, run):  # noqa: F811
    fake.transactions_data = [tx("a", "10.00")]
    assert run() == {"queued": 2}
    [message] = mail.outbox
    assert message.subject == "2 conti letti"
    assert "BBVA: 999,00 € · 1 da rivedere" in message.body
    assert "Hype: 999,00 €" in message.body
    push.assert_called_once()
    _user, title, body = push.call_args.args
    assert title == "2 conti letti"
    assert body == "2 da rivedere."
    # A schermo bloccato la notifica si legge: i saldi non ci vanno.
    assert "999" not in body
    assert push.call_args.kwargs["url"].endswith("/da-rivedere")


def test_un_conto_in_errore_non_ferma_gli_altri(linked, second, fake, push, run):  # noqa: F811
    good = fake.balances

    def balances(uid):
        if uid == "uid-1":
            raise BankingError("banca giu'")
        return good(uid)

    fake.balances = balances
    run()
    [message] = mail.outbox
    assert message.subject == "1 conto letto"
    assert "BBVA: Lettura non riuscita: banca giu'" in message.body
    assert "Hype: 999,00 €" in message.body


def test_anche_un_errore_imprevisto_non_ferma_gli_altri(
    linked, second, fake, push, run  # noqa: F811
):
    good = fake.balances
    fake.balances = lambda uid: 1 / 0 if uid == "uid-1" else good(uid)
    run()
    assert "BBVA: Lettura non riuscita: errore imprevisto" in mail.outbox[0].body


def test_solo_se_c_e_qualcosa_di_nuovo(user, linked, fake, push, run):  # noqa: F811
    user.notify_only_news = True
    user.save()
    run()
    assert mail.outbox == []
    push.assert_not_called()


def test_senza_novita_avvisa_comunque_di_default(linked, fake, push, run):  # noqa: F811
    run()
    assert push.call_args.args[2] == "Nessun movimento nuovo."


def test_canali_spenti(user, linked, fake, push, run):  # noqa: F811
    user.notify_email = False
    user.save()
    run()
    assert mail.outbox == []
    push.assert_called_once()
    user.notify_push = False
    user.save()
    BankAccount.objects.update(last_synced_at=None)
    run()
    push.assert_called_once()


def test_consenso_in_scadenza_avvisa_anche_senza_letture(linked, fake, push, run):  # noqa: F811
    now = timezone.now()
    BankAccount.objects.update(last_synced_at=now)
    BankConnection.objects.update(valid_until=now + timedelta(days=7))
    assert run() == {"queued": 0}
    [message] = mail.outbox
    assert message.subject == "Consenso della banca in scadenza"
    assert "fra 7 giorni" in message.body
    mail.outbox.clear()
    BankConnection.objects.update(valid_until=now + timedelta(days=5))
    run()
    assert mail.outbox == []


def test_preferenze_dal_profilo(api, user):
    response = api(user).patch("/api/me", {"notify_only_news": True}, format="json")
    assert response.json()["notify_only_news"] is True
    assert response.json()["notify_email"] is True
