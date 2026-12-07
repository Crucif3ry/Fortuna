"""Boîte d'envoi : chaque message sortant (alerte, récap, confirmation, test) passe par `deliver`.

Envoyé → `sent` ; fournisseur absent → `outbox` (gardé pour la page de démo admin, rien n'est envoyé ; dès qu'une clé
Resend / un SMTP / Twilio est renseigné, les messages partent sans autre changement) ; erreur → `failed`.
Si DEMO_OUTBOX=false, un message sans fournisseur est seulement journalisé `not_configured` (pas conservé)."""
from __future__ import annotations

import logging
from collections.abc import Callable

from sqlalchemy import text

from fortuna_common import notify
from fortuna_common.db import transaction

log = logging.getLogger("outbox")
KEEP_DAYS = 30


def deliver(channel: str, send: Callable[[], None], *, recipient: str, body: str, user_id: int | None = None,
            kind: str = "alert", subject: str | None = None, html: str | None = None,
            image: bytes | None = None) -> tuple[str, str | None]:
    try:
        send()
        status, detail = "sent", None
    except notify.NotConfigured as e:
        status, detail = ("outbox" if notify.demo_outbox() else "not_configured"), str(e)
    except Exception as e:  # noqa: BLE001 — un canal en échec ne bloque pas les autres
        status, detail = "failed", str(e)[:300]
        log.warning("Envoi %s (%s) : %s", channel, kind, detail)
    if status != "not_configured":
        with transaction() as c:
            c.execute(text("""INSERT INTO outbox (user_id, channel, kind, recipient, subject, body, html, image, status, detail)
                              VALUES (:u, :ch, :k, :r, :s, :b, :h, :img, :st, :d)"""),
                      {"u": user_id, "ch": channel, "k": kind, "r": recipient, "s": subject, "b": body, "h": html,
                       "img": image, "st": status, "d": detail})
    return status, detail


def prune(days: int = KEEP_DAYS) -> int:
    with transaction() as c:
        return c.execute(text("DELETE FROM outbox WHERE created_at < now() - make_interval(days => :d)"),
                         {"d": days}).rowcount
