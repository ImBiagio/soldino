"""Notifiche push sul telefono (Web Push, ADR 0028).

L'app e' una PWA: il service worker (``frontend/public/sw.js``) riceve il
messaggio anche ad app chiusa e mostra la notifica. Il server firma ogni
invio con la coppia di chiavi VAPID dell'app (``VAPID_PRIVATE_KEY``; la
pubblica la usa il browser per iscriversi): niente Firebase ne' account
esterni, il servizio push del browser (Google, Apple, Mozilla) consegna e
basta. Senza chiavi nel ``.env`` le notifiche sono spente e si va avanti con
la sola mail.
"""

from __future__ import annotations

import json
import logging

from django.conf import settings

from .models import PushSubscription

logger = logging.getLogger(__name__)

# Il servizio push tiene il messaggio al massimo un giorno se il telefono e'
# spento: dopo, l'avviso della mattina non serve piu'.
TTL = 24 * 60 * 60


def is_enabled() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def send(user, title: str, body: str, url: str = "/", tag: str = "") -> int:
    """Manda la notifica a tutti i dispositivi dell'utente; quanti l'hanno
    presa. ``tag``: una notifica nuova con lo stesso tag sostituisce quella
    vecchia invece di accumularsi. Un dispositivo che va in errore non ferma
    gli altri."""
    if not is_enabled():
        return 0
    from pywebpush import WebPushException, webpush

    payload = json.dumps({"title": title, "body": body, "url": url, "tag": tag})
    sent = 0
    for sub in PushSubscription.objects.filter(user=user):
        try:
            webpush(
                subscription_info={
                    "endpoint": sub.endpoint,
                    "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
                },
                data=payload,
                vapid_private_key=settings.VAPID_PRIVATE_KEY,
                vapid_claims={"sub": settings.VAPID_SUBJECT},
                ttl=TTL,
                timeout=10,
            )
            sent += 1
        except WebPushException as exc:
            status = getattr(exc.response, "status_code", None)
            if status in (404, 410):
                # Iscrizione scaduta o app disinstallata: non tornera'.
                sub.delete()
            else:
                logger.warning("notifica push non consegnata (%s)", status)
        except Exception:
            logger.exception("notifica push non riuscita")
    return sent
