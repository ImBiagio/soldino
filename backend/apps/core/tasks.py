from __future__ import annotations

import smtplib

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMultiAlternatives


@shared_task(
    autoretry_for=(OSError, smtplib.SMTPException),
    retry_backoff=30,
    max_retries=4,
)
def deliver_email(subject: str, text: str, html: str, to: str) -> None:
    """Invio vero: se l'SMTP e' giu' riprova con attesa crescente (30 s, 1, 2, 4 min)."""
    message = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, [to])
    message.attach_alternative(html, "text/html")
    message.send()


@shared_task
def deliver_push(user_id: str, title: str, body: str, path: str, tag: str) -> int:
    """La notifica a tutti i dispositivi della persona: fuori dalla richiesta."""
    from django.contrib.auth import get_user_model

    from apps.users import push

    user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
    return push.send(user, title, body, url=path, tag=tag) if user else 0
