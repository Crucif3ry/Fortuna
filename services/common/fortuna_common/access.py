"""Offre Gratuit / Pro / Business : identification du visiteur (jeton JWT ou clé API), limites du plan gratuit et
quotas de l'API Business.

Partagé par `api` (application des limites) et `auth` (émission des jetons et des clés)."""
from __future__ import annotations

import hashlib
import os
import secrets
from dataclasses import dataclass

import jwt
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .config import get_settings

FREE_HISTORY_DAYS = 30      # historique des opérations visible en gratuit
FREE_POSITIONS = 10         # lignes de portefeuille visibles en gratuit
FREE_PROFILES = 10          # gratuit : Top 10 des personnalités (fiches complètes)
API_KEY_PREFIX = "sk_live_"  # clés de l'API Business (les anciennes clés ftn_ restent vérifiées par empreinte)
PLANS = ("free", "pro", "business")
PAID = ("pro", "business")


def api_monthly_quota() -> int:
    return int(os.environ.get("API_MONTHLY_QUOTA", "100000"))


def api_per_minute() -> int:
    return int(os.environ.get("API_PER_MINUTE", "60"))


@dataclass(frozen=True)
class Viewer:
    user_id: int | None = None
    plan: str = "free"
    via: str = "anonymous"   # anonymous | token | api_key
    key_id: int | None = None

    @property
    def pro(self) -> bool:
        """Fonctions Pro : plan Pro ou Business (Business = tout Pro + API, exports massifs, marque blanche)."""
        return self.plan in PAID

    @property
    def business(self) -> bool:
        return self.plan == "business"


ANONYMOUS = Viewer()


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_api_key() -> tuple[str, str, str]:
    """(clé en clair — montrée une seule fois, préfixe affichable, empreinte stockée)."""
    key = API_KEY_PREFIX + secrets.token_urlsafe(32)
    return key, key[:12], hash_key(key)


def user_id_from_token(token: str) -> int | None:
    try:
        payload = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
        return int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def resolve_viewer(conn: Connection, authorization: str | None, api_key: str | None) -> Viewer:
    """Jeton `Authorization: Bearer …` (application web) ou en-tête `X-API-Key` (console développeur).
    Un jeton invalide ou expiré vaut visiteur anonyme (plan gratuit) : les pages publiques restent accessibles."""
    if api_key:
        row = conn.execute(text("""
            UPDATE api_keys k SET last_used_at = now() FROM users u
            WHERE k.key_hash = :h AND k.revoked_at IS NULL AND u.id = k.user_id
            RETURNING k.id AS key_id, u.id, u.plan"""), {"h": hash_key(api_key.strip())}).first()
        if row and row.plan == "business":
            # une clé ne donne accès qu'aux données payantes tant que l'abonnement Business est actif
            return Viewer(row.id, row.plan, "api_key", row.key_id)
        return ANONYMOUS
    if authorization and authorization.lower().startswith("bearer "):
        uid = user_id_from_token(authorization[7:].strip())
        if uid is not None:
            row = conn.execute(text("SELECT id, plan FROM users WHERE id = :id"), {"id": uid}).first()
            if row:
                return Viewer(row.id, row.plan, "token")
    return ANONYMOUS


class QuotaExceeded(Exception):
    def __init__(self, code: str, message: str, headers: dict[str, str]):
        super().__init__(message)
        self.code, self.message, self.headers = code, message, headers


def count_api_call(conn: Connection, key_id: int, user_id: int) -> dict[str, str]:
    """Compte un appel d'une clé API (compteurs en base, partagés entre les instances de l'API) et applique les
    quotas Business, par compte (toutes ses clés) : `API_PER_MINUTE` (60) par minute, `API_MONTHLY_QUOTA` (100 000)
    par mois civil. Retourne les en-têtes X-RateLimit-* ; lève QuotaExceeded (HTTP 429) au-delà."""
    first = conn.execute(text("""
        INSERT INTO api_usage_minute (key_id, minute, n) VALUES (:k, date_trunc('minute', now()), 1)
        ON CONFLICT (key_id, minute) DO UPDATE SET n = api_usage_minute.n + 1 RETURNING n"""), {"k": key_id}).scalar_one()
    conn.execute(text("""
        INSERT INTO api_usage (key_id, period, n) VALUES (:k, date_trunc('month', now())::date, 1)
        ON CONFLICT (key_id, period) DO UPDATE SET n = api_usage.n + 1"""), {"k": key_id})
    if first == 1:  # une fois par minute et par clé : on oublie les minutes écoulées
        conn.execute(text("DELETE FROM api_usage_minute WHERE key_id = :k AND minute < now() - interval '1 hour'"),
                     {"k": key_id})
    row = conn.execute(text("""
        SELECT (SELECT COALESCE(sum(m.n), 0) FROM api_usage_minute m JOIN api_keys k ON k.id = m.key_id
                WHERE k.user_id = :u AND m.minute = date_trunc('minute', now())) AS minute,
               (SELECT COALESCE(sum(a.n), 0) FROM api_usage a JOIN api_keys k ON k.id = a.key_id
                WHERE k.user_id = :u AND a.period = date_trunc('month', now())::date) AS month"""), {"u": user_id}).one()
    minute, month = int(row.minute), int(row.month)
    per_min, per_month = api_per_minute(), api_monthly_quota()
    headers = {"X-RateLimit-Limit": str(per_month), "X-RateLimit-Remaining": str(max(per_month - month, 0)),
               "X-RateLimit-Limit-Minute": str(per_min), "X-RateLimit-Remaining-Minute": str(max(per_min - minute, 0))}
    if minute > per_min:
        raise QuotaExceeded("rate_limited", f"Plus de {per_min} requêtes par minute", headers | {"Retry-After": "60"})
    if month > per_month:
        raise QuotaExceeded("quota_exceeded", f"Quota mensuel de {per_month} requêtes atteint", headers)
    return headers


# Top 10 gratuit : profils épinglés, puis les plus suivis, puis les plus gros portefeuilles / flux déclarés
FREE_TOP_SQL = f"""
    SELECT p.id FROM persons p LEFT JOIN person_stats st ON st.person_id = p.id
    LEFT JOIN (SELECT person_id, count(*) AS n FROM user_favorites GROUP BY 1) f ON f.person_id = p.id
    ORDER BY p.free_pinned DESC, COALESCE(f.n, 0) DESC,
             COALESCE(st.total_value_usd, 0) + COALESCE(st.buy_volume_usd, 0) + COALESCE(st.sell_volume_usd, 0) DESC,
             p.id
    LIMIT {FREE_PROFILES}"""


def free_profile_ids(conn: Connection) -> set[int]:
    return {r[0] for r in conn.execute(text(FREE_TOP_SQL))}
