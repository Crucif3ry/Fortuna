"""Service de comptes : inscription, connexion (JWT), profil, réglages, personnes suivies."""
from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from fortuna_common.config import get_settings
from fortuna_common.db import fetch_all, fetch_one, get_engine
from fortuna_common.logs import setup_logging

setup_logging()
log = logging.getLogger("auth")
settings = get_settings()
if settings.jwt_secret in ("change-me", "") or len(settings.jwt_secret) < 32:
    log.warning("JWT_SECRET faible ou par défaut : définissez un secret aléatoire d'au moins 32 caractères")

app = FastAPI(title="Fortuna Auth", version="1.0", root_path="/auth", docs_url="/docs", openapi_url="/openapi.json")
hasher = PasswordHasher()
bearer = HTTPBearer(auto_error=False)

# limitation simple des tentatives de connexion (par IP, en mémoire)
_attempts: dict[str, deque] = defaultdict(deque)
_lock = threading.Lock()
MAX_ATTEMPTS, WINDOW = 10, 300


def db():
    with get_engine().begin() as conn:
        yield conn


# ---------------------------------------------------------------- modèles
class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=2, max_length=60)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class ProfileIn(BaseModel):
    display_name: str = Field(min_length=2, max_length=60)


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class SettingsIn(BaseModel):
    currency: Literal["USD", "EUR", "CAD", "GBP", "CHF"] = "USD"
    theme: Literal["system", "light", "dark"] = "system"
    default_country: Literal["ALL", "US", "CA", "FR", "IT", "GB", "DE", "ES"] = "ALL"
    hide_small_positions: bool = False
    email_alerts: bool = False
    language: Literal["fr", "en"] = "fr"


# ---------------------------------------------------------------- jetons
def make_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": str(user_id), "iat": now, "exp": now + timedelta(hours=settings.jwt_ttl_hours)},
                      settings.jwt_secret, algorithm="HS256")


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer), conn: Connection = Depends(db)) -> dict:
    if not creds:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentification requise")
    try:
        payload = jwt.decode(creds.credentials, settings.jwt_secret, algorithms=["HS256"])
        uid = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Jeton invalide ou expiré")
    user = fetch_one(conn, "SELECT id, email, display_name, created_at FROM users WHERE id=:id", id=uid)
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Compte introuvable")
    return user


def _settings(conn: Connection, uid: int) -> dict:
    s = fetch_one(conn, """SELECT currency, theme, default_country, hide_small_positions, email_alerts, language
                           FROM user_settings WHERE user_id=:id""", id=uid)
    return s or SettingsIn().model_dump()


def _rate_limit(request: Request) -> None:
    ip = request.headers.get("x-real-ip") or (request.client.host if request.client else "?")
    now = time.monotonic()
    with _lock:
        q = _attempts[ip]
        while q and now - q[0] > WINDOW:
            q.popleft()
        if len(q) >= MAX_ATTEMPTS:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Trop de tentatives, réessayez plus tard")
        q.append(now)


# ---------------------------------------------------------------- routes
@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/register", status_code=201)
def register(body: RegisterIn, request: Request, conn: Connection = Depends(db)):
    _rate_limit(request)
    try:
        uid = conn.execute(text("""INSERT INTO users (email, password_hash, display_name)
                                   VALUES (lower(:e), :h, :n) RETURNING id"""),
                           {"e": body.email, "h": hasher.hash(body.password), "n": body.display_name.strip()}).scalar_one()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Un compte existe déjà avec cet e-mail")
    conn.execute(text("INSERT INTO user_settings (user_id) VALUES (:id)"), {"id": uid})
    return {"token": make_token(uid), "user": {"id": uid, "email": body.email.lower(), "display_name": body.display_name.strip()},
            "settings": _settings(conn, uid)}


@app.post("/login")
def login(body: LoginIn, request: Request, conn: Connection = Depends(db)):
    _rate_limit(request)
    u = fetch_one(conn, "SELECT id, email, display_name, password_hash FROM users WHERE email=lower(:e)", e=body.email)
    try:
        if not u:
            raise VerifyMismatchError
        hasher.verify(u["password_hash"], body.password)
    except (VerifyMismatchError, InvalidHashError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "E-mail ou mot de passe incorrect")
    if hasher.check_needs_rehash(u["password_hash"]):
        conn.execute(text("UPDATE users SET password_hash=:h WHERE id=:id"), {"h": hasher.hash(body.password), "id": u["id"]})
    conn.execute(text("UPDATE users SET last_login_at=now() WHERE id=:id"), {"id": u["id"]})
    return {"token": make_token(u["id"]), "user": {"id": u["id"], "email": u["email"], "display_name": u["display_name"]},
            "settings": _settings(conn, u["id"])}


@app.get("/me")
def me(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    return {"user": user, "settings": _settings(conn, user["id"])}


@app.patch("/me")
def update_me(body: ProfileIn, user: dict = Depends(current_user), conn: Connection = Depends(db)):
    conn.execute(text("UPDATE users SET display_name=:n WHERE id=:id"), {"n": body.display_name.strip(), "id": user["id"]})
    return {**user, "display_name": body.display_name.strip()}


@app.put("/password", status_code=204)
def change_password(body: PasswordIn, user: dict = Depends(current_user), conn: Connection = Depends(db)):
    h = fetch_one(conn, "SELECT password_hash FROM users WHERE id=:id", id=user["id"])["password_hash"]
    try:
        hasher.verify(h, body.current_password)
    except (VerifyMismatchError, InvalidHashError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Mot de passe actuel incorrect")
    conn.execute(text("UPDATE users SET password_hash=:h WHERE id=:id"), {"h": hasher.hash(body.new_password), "id": user["id"]})
    return Response(status_code=204)


@app.delete("/me", status_code=204)
def delete_me(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    conn.execute(text("DELETE FROM users WHERE id=:id"), {"id": user["id"]})
    return Response(status_code=204)


@app.get("/settings")
def get_settings_route(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    return _settings(conn, user["id"])


@app.put("/settings")
def put_settings(body: SettingsIn, user: dict = Depends(current_user), conn: Connection = Depends(db)):
    conn.execute(text("""
        INSERT INTO user_settings (user_id, currency, theme, default_country, hide_small_positions, email_alerts, language)
        VALUES (:id, :currency, :theme, :default_country, :hide_small_positions, :email_alerts, :language)
        ON CONFLICT (user_id) DO UPDATE SET currency=EXCLUDED.currency, theme=EXCLUDED.theme,
            default_country=EXCLUDED.default_country, hide_small_positions=EXCLUDED.hide_small_positions,
            email_alerts=EXCLUDED.email_alerts, language=EXCLUDED.language, updated_at=now()"""),
        {"id": user["id"], **body.model_dump()})
    return body.model_dump()


@app.get("/favorites")
def favorites(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    return fetch_all(conn, """
        SELECT p.slug, p.full_name,
               (CASE WHEN EXISTS (SELECT 1 FROM person_photos ph WHERE ph.person_id = p.id)
                     THEN '/api/persons/' || p.slug || '/photo' END) AS photo_url, p.country, p.category, p.role, p.organization,
               COALESCE(s.total_value_usd, 0)::float AS total_value_usd, s.perf_pct::float AS perf_pct,
               s.last_activity, f.created_at
        FROM user_favorites f JOIN persons p ON p.id = f.person_id LEFT JOIN person_stats s ON s.person_id = p.id
        WHERE f.user_id = :id ORDER BY f.created_at DESC""", id=user["id"])


@app.put("/favorites/{slug}", status_code=204)
def add_favorite(slug: str, user: dict = Depends(current_user), conn: Connection = Depends(db)):
    p = fetch_one(conn, "SELECT id FROM persons WHERE slug=:s", s=slug)
    if not p:
        raise HTTPException(404, "Personne introuvable")
    conn.execute(text("INSERT INTO user_favorites (user_id, person_id) VALUES (:u, :p) ON CONFLICT DO NOTHING"),
                 {"u": user["id"], "p": p["id"]})
    return Response(status_code=204)


@app.delete("/favorites/{slug}", status_code=204)
def remove_favorite(slug: str, user: dict = Depends(current_user), conn: Connection = Depends(db)):
    conn.execute(text("""DELETE FROM user_favorites WHERE user_id=:u
                         AND person_id=(SELECT id FROM persons WHERE slug=:s)"""), {"u": user["id"], "s": slug})
    return Response(status_code=204)
