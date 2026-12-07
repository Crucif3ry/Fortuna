"""Envoi des messages : e-mail (Resend, sinon SMTP), SMS (Twilio), webhook Discord, bot Telegram.

E-mail et SMS ne partent que si un fournisseur est configuré (RESEND_API_KEY ou SMTP_*, TWILIO_*) ; sinon
`NotConfigured` est levée et `fortuna_common.outbox` garde le message dans la boîte d'envoi de démonstration. Discord
et Telegram ne visent que leurs hôtes officiels (pas de requête vers une adresse arbitraire fournie par l'utilisateur) ;
le jeton d'un bot Telegram n'apparaît jamais dans un message d'erreur."""
from __future__ import annotations

import json
import os
import re
import smtplib
from email.message import EmailMessage
from urllib.parse import urlparse

import httpx

DISCORD_HOSTS = {"discord.com", "discordapp.com", "ptb.discord.com", "canary.discord.com"}
_DISCORD_PATH = re.compile(r"^/api/webhooks/\d{5,30}/[A-Za-z0-9_\-]{20,120}$")
_PHONE = re.compile(r"^\+[1-9]\d{7,14}$")
_TG_TOKEN = re.compile(r"^\d{5,12}:[A-Za-z0-9_\-]{30,50}$")
_TG_CHAT = re.compile(r"^(-?\d{3,20}|@[A-Za-z][A-Za-z0-9_]{4,31})$")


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


def is_telegram_token(token: str | None) -> bool:
    return bool(token and _TG_TOKEN.match(token.strip()))


def is_telegram_chat(chat: str | None) -> bool:
    return bool(chat and _TG_CHAT.match(chat.strip()))


def demo_outbox() -> bool:
    """Sans fournisseur, les messages sont gardés dans la boîte d'envoi de démo (page admin) au lieu d'être perdus."""
    return os.environ.get("DEMO_OUTBOX", "true").lower() == "true"


def email_provider() -> str | None:
    return "resend" if os.environ.get("RESEND_API_KEY") else "smtp" if os.environ.get("SMTP_HOST") else None


def sms_configured() -> bool:
    return all(os.environ.get(k) for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM"))


def send_discord(url: str, content: str, timeout: float = 10.0, username: str | None = None,
                 image: bytes | None = None, filename: str = "fortuna.png") -> None:
    """Message sur un webhook Discord ; `username` = nom affiché (marque blanche), `image` = carte PNG jointe."""
    if not is_discord_webhook(url):
        raise ValueError("URL de webhook Discord invalide")
    payload = {"content": content[:1900], "username": (username or "Fortuna")[:80]}
    if image:
        payload["attachments"] = [{"id": 0, "filename": filename}]
        r = httpx.post(url.strip(), data={"payload_json": json.dumps(payload)},
                       files={"files[0]": (filename, image, "image/png")}, timeout=timeout, follow_redirects=False)
    else:
        r = httpx.post(url.strip(), json=payload, timeout=timeout, follow_redirects=False)
    if r.status_code >= 300:
        raise RuntimeError(f"Discord a répondu HTTP {r.status_code}")


def send_telegram(token: str, chat_id: str, text: str, image: bytes | None = None, timeout: float = 15.0) -> None:
    """Bot Telegram de l'abonné (marque blanche) : carte PNG + légende, sinon message texte."""
    if not (is_telegram_token(token) and is_telegram_chat(chat_id)):
        raise ValueError("Jeton de bot ou identifiant de discussion Telegram invalide")
    base = f"https://api.telegram.org/bot{token.strip()}"
    try:
        if image:
            r = httpx.post(f"{base}/sendPhoto", data={"chat_id": chat_id.strip(), "caption": text[:1024]},
                           files={"photo": ("fortuna.png", image, "image/png")}, timeout=timeout, follow_redirects=False)
        else:
            r = httpx.post(f"{base}/sendMessage", json={"chat_id": chat_id.strip(), "text": text[:4000],
                                                        "disable_web_page_preview": True},
                           timeout=timeout, follow_redirects=False)
    except httpx.HTTPError as e:  # l'URL contient le jeton : message d'erreur sans elle
        raise RuntimeError(f"Telegram injoignable ({type(e).__name__})") from None
    if r.status_code >= 300:
        try:
            why = r.json().get("description", "")[:120]
        except ValueError:
            why = ""
        raise RuntimeError(f"Telegram a répondu HTTP {r.status_code} {why}".strip())


def send_email(to: str, subject: str, body: str, html: str | None = None,
               headers: dict[str, str] | None = None) -> None:
    """E-mail texte (+ HTML) : Resend si RESEND_API_KEY, sinon SMTP si SMTP_HOST, sinon NotConfigured."""
    sender = os.environ.get("EMAIL_FROM") or os.environ.get("SMTP_FROM", "alerts@fortuna.local")
    if os.environ.get("RESEND_API_KEY"):
        data = {"from": sender, "to": [to], "subject": subject, "text": body}
        if html:
            data["html"] = html
        if headers:
            data["headers"] = headers
        r = httpx.post("https://api.resend.com/emails", json=data, timeout=15,
                       headers={"Authorization": f"Bearer {os.environ['RESEND_API_KEY']}"})
        if r.status_code >= 300:
            raise RuntimeError(f"Resend a répondu HTTP {r.status_code}")
        return
    host = os.environ.get("SMTP_HOST")
    if not host:
        raise NotConfigured("Ni RESEND_API_KEY ni SMTP_HOST")
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    for k, v in (headers or {}).items():
        msg[k] = v
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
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
