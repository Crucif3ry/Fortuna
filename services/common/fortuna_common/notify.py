"""Envoi des alertes : webhook Discord, e-mail (SMTP) et SMS (Twilio).

E-mail et SMS ne partent que si le fournisseur est configuré (variables SMTP_* / TWILIO_*) ; sinon l'envoi est
journalisé « not_configured » sans erreur. Le webhook Discord est restreint aux URL officielles de Discord
(pas de requête vers une adresse arbitraire fournie par l'utilisateur)."""
from __future__ import annotations

import os
import re
import smtplib
from email.message import EmailMessage
from urllib.parse import urlparse

import httpx

DISCORD_HOSTS = {"discord.com", "discordapp.com", "ptb.discord.com", "canary.discord.com"}
_DISCORD_PATH = re.compile(r"^/api/webhooks/\d{5,30}/[A-Za-z0-9_\-]{20,120}$")
_PHONE = re.compile(r"^\+[1-9]\d{7,14}$")


class NotConfigured(Exception):
    pass


def is_discord_webhook(url: str | None) -> bool:
    if not url:
        return False
    u = urlparse(url.strip())
    return u.scheme == "https" and (u.hostname or "") in DISCORD_HOSTS and bool(_DISCORD_PATH.match(u.path)) \
        and not u.port and not u.username


def is_phone(number: str | None) -> bool:
    return bool(number and _PHONE.match(number.strip()))


def send_discord(url: str, content: str, timeout: float = 10.0) -> None:
    if not is_discord_webhook(url):
        raise ValueError("URL de webhook Discord invalide")
    r = httpx.post(url.strip(), json={"content": content[:1900], "username": "Fortuna"}, timeout=timeout,
                   follow_redirects=False)
    if r.status_code >= 300:
        raise RuntimeError(f"Discord a répondu HTTP {r.status_code}")


def send_email(to: str, subject: str, body: str) -> None:
    host = os.environ.get("SMTP_HOST")
    if not host:
        raise NotConfigured("SMTP_HOST non défini")
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM", "alerts@fortuna.local")
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    port = int(os.environ.get("SMTP_PORT", "587"))
    with smtplib.SMTP(host, port, timeout=15) as s:
        if os.environ.get("SMTP_STARTTLS", "true").lower() == "true":
            s.starttls()
        if os.environ.get("SMTP_USER"):
            s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        s.send_message(msg)


def send_sms(to: str, body: str) -> None:
    sid, token, sender = (os.environ.get(k) for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM"))
    if not (sid and token and sender):
        raise NotConfigured("TWILIO_* non défini")
    if not is_phone(to):
        raise ValueError("Numéro au format international requis (+33…)")
    r = httpx.post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                   data={"To": to, "From": sender, "Body": body[:600]}, auth=(sid, token), timeout=15)
    if r.status_code >= 300:
        raise RuntimeError(f"Twilio a répondu HTTP {r.status_code}")
