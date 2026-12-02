"""Offre Free / Pro : identification du visiteur (jeton JWT ou clé API) et limites du plan gratuit.

Partagé par `api` (application des limites) et `auth` (émission des jetons et des clés)."""
from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass

import jwt
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .config import get_settings

FREE_HISTORY_DAYS = 30      # historique des opérations visible en gratuit
FREE_POSITIONS = 10         # lignes de portefeuille visibles en gratuit
API_KEY_PREFIX = "ftn_"


@dataclass(frozen=True)
class Viewer:
    user_id: int | None = None
    plan: str = "free"
    via: str = "anonymous"   # anonymous | token | api_key

    @property
    def pro(self) -> bool:
        return self.plan == "pro"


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
            RETURNING u.id, u.plan"""), {"h": hash_key(api_key.strip())}).first()
        if row:
            # une clé ne donne accès qu'aux données Pro tant que l'abonnement est actif
            return Viewer(row.id, row.plan, "api_key")
        return ANONYMOUS
    if authorization and authorization.lower().startswith("bearer "):
        uid = user_id_from_token(authorization[7:].strip())
        if uid is not None:
            row = conn.execute(text("SELECT id, plan FROM users WHERE id = :id"), {"id": uid}).first()
            if row:
                return Viewer(row.id, row.plan, "token")
    return ANONYMOUS
