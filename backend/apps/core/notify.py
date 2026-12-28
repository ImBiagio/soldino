"""Avvisi a una persona: notifica sul telefono e mail, secondo le sue scelte (ADR 0028)."""

from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import formats

from .methods import send_email

SYMBOLS = {"EUR": "€", "USD": "$", "GBP": "£"}


def format_money(amount: Decimal, currency: str = "EUR") -> str:
    """Importo per mail e notifiche, nella lingua attiva: ``1.234,56 €``."""
    number = formats.number_format(amount, decimal_pos=2, use_l10n=True, force_grouping=True)
    return f"{number} {SYMBOLS.get(currency, currency)}"


def notify(
    user,
    *,
    title: str,
    body: str,
    path: str,
    tag: str,
    cta_label: str,
    rows: list[tuple[str, str]] | None = None,
    note: str = "",
) -> None:
    """Manda l'avviso sui canali accesi, dopo il commit e dal worker.

    La notifica si legge anche a schermo bloccato: ``title`` e ``body`` non
    devono contenere saldi. Il dettaglio sta in ``rows``, che va solo nella mail.
    I testi arrivano gia' nella lingua del destinatario
    (``translation.override`` attorno a chi li scrive).
    """
    from .tasks import deliver_push

    if user.is_placeholder:
        return  # un posto libero (ADR 0027): non c'e' nessuno da avvisare
    if user.notify_push:
        user_id = str(user.pk)
        transaction.on_commit(lambda: deliver_push.delay(user_id, title, body, path, tag))
    if user.notify_email and user.email:
        send_email(
            user.email,
            title,
            name=user.display_name or user.email.split("@")[0],
            intro=body,
            rows=rows,
            cta_label=cta_label,
            cta_url=f"{settings.FRONTEND_BASE_URL.rstrip('/')}{path}",
            note=note,
        )
