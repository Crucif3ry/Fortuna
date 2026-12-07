"""Facturation Stripe, prête à brancher : signature des webhooks, correspondance prix → plan, Checkout et portail client.

Sans clé (`BILLING_MODE=simulation`, défaut) : rien n'est appelé, l'abonnement est simulé par `PUT /auth/plan`.
Avec une clé : `BILLING_MODE=stripe`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` et les identifiants de prix
`STRIPE_PRICE_PRO_MONTHLY`, `STRIPE_PRICE_PRO_YEARLY`, `STRIPE_PRICE_BUSINESS_MONTHLY` (tableau de bord Stripe →
Produits). Le webhook (`POST /auth/billing/webhook`) est alors la seule source de vérité de `users.plan`.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from datetime import datetime, timezone

import httpx

STRIPE_API = "https://api.stripe.com/v1"
# (plan, périodicité) → variable d'environnement du prix Stripe
PRICE_ENV = {("pro", "month"): "STRIPE_PRICE_PRO_MONTHLY", ("pro", "year"): "STRIPE_PRICE_PRO_YEARLY",
             ("business", "month"): "STRIPE_PRICE_BUSINESS_MONTHLY"}
# statuts d'abonnement qui ouvrent l'accès (past_due : Stripe relance le paiement, l'accès reste ouvert)
ACTIVE_STATUSES = {"active", "trialing", "past_due"}


def mode() -> str:
    return os.environ.get("BILLING_MODE", "simulation")


def stripe_ready() -> bool:
    return mode() == "stripe" and bool(os.environ.get("STRIPE_SECRET_KEY"))


def price_id(plan: str, interval: str) -> str | None:
    env = PRICE_ENV.get((plan, interval))
    return os.environ.get(env) or None if env else None


def plan_for_price(price: str | None) -> tuple[str, str] | None:
    """Identifiant de prix Stripe → (plan, périodicité), d'après les variables d'environnement."""
    if not price:
        return None
    for key, env in PRICE_ENV.items():
        if os.environ.get(env) == price:
            return key
    return None


def verify_signature(payload: bytes, header: str | None, secret: str, tolerance: int = 300,
                     now: float | None = None) -> bool:
    """En-tête `Stripe-Signature: t=<horodatage>,v1=<hmac>[,v1=…]` : HMAC-SHA256 de « t.corps » avec le secret
    du webhook, comparaison à temps constant, horodatage à moins de `tolerance` secondes (rejeu)."""
    if not header or not secret:
        return False
    parts: dict[str, list[str]] = {}
    for item in header.split(","):
        k, _, v = item.strip().partition("=")
        parts.setdefault(k, []).append(v)
    try:
        ts = int(parts["t"][0])
    except (KeyError, ValueError):
        return False
    if abs((now if now is not None else time.time()) - ts) > tolerance:
        return False
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, sig) for sig in parts.get("v1", []))


def sign(payload: bytes, secret: str, ts: int | None = None) -> str:
    """En-tête Stripe-Signature valide (tests et rejeu manuel d'un événement)."""
    ts = int(time.time()) if ts is None else ts
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={sig}"


def subscription_state(sub: dict) -> dict:
    """Abonnement Stripe → état à écrire dans `users` : plan (free si inactif ou prix inconnu), périodicité, fin de
    période payée, identifiants client / abonnement."""
    items = (sub.get("items") or {}).get("data") or []
    price = ((items[0].get("price") or {}).get("id")) if items else None
    mapped = plan_for_price(price)
    active = sub.get("status") in ACTIVE_STATUSES and mapped is not None
    end = sub.get("current_period_end") or (items[0].get("current_period_end") if items else None)
    return {"plan": mapped[0] if active else "free", "interval": mapped[1] if mapped else None,
            "until": datetime.fromtimestamp(end, timezone.utc) if end else None,
            "customer": sub.get("customer"), "subscription": sub.get("id")}


def _post(path: str, data: dict) -> dict:
    r = httpx.post(f"{STRIPE_API}{path}", data=data, timeout=20,
                   auth=(os.environ["STRIPE_SECRET_KEY"], ""))
    r.raise_for_status()
    return r.json()


def get_subscription(sub_id: str) -> dict:
    r = httpx.get(f"{STRIPE_API}/subscriptions/{sub_id}", timeout=20, auth=(os.environ["STRIPE_SECRET_KEY"], ""))
    r.raise_for_status()
    return r.json()


def checkout_session(*, price: str, user_id: int, email: str, customer: str | None, success_url: str,
                     cancel_url: str) -> dict:
    """Session Stripe Checkout (abonnement) ; l'utilisateur est retrouvé au webhook par `client_reference_id`."""
    data = {"mode": "subscription", "line_items[0][price]": price, "line_items[0][quantity]": "1",
            "client_reference_id": str(user_id), "success_url": success_url, "cancel_url": cancel_url,
            "allow_promotion_codes": "true", "metadata[user_id]": str(user_id),
            "subscription_data[metadata][user_id]": str(user_id)}
    if customer:
        data["customer"] = customer
    else:
        data["customer_email"] = email
    return _post("/checkout/sessions", data)


def portal_session(*, customer: str, return_url: str) -> dict:
    """Portail client Stripe : changer de carte, de formule, résilier (la fin d'abonnement arrive par webhook)."""
    return _post("/billing_portal/sessions", {"customer": customer, "return_url": return_url})
