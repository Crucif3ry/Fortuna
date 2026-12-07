"""Service de comptes : inscription, connexion (JWT), profil, réglages, personnes suivies."""
from __future__ import annotations

import logging
import os
import secrets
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

from fortuna_common import notify
from fortuna_common.access import new_api_key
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
    email: str = Field(min_length=1, max_length=254)  # e-mail ou identifiant court (compte de démo « admin »)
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


class PlanIn(BaseModel):
    plan: Literal["free", "pro"]


class AlertIn(BaseModel):
    by_email: bool = True
    discord_webhook: str | None = Field(None, max_length=300)
    sms_number: str | None = Field(None, max_length=20)
    only_buys: bool = False
    only_open_market: bool = False  # achats/ventes au marché libre seulement (hors attributions, plans 10b5-1)
    min_convergence: int = Field(0, ge=0, le=50)  # score de convergence minimal du titre (0 = pas de filtre)
    only_committee: bool = False  # élus : seulement un secteur régulé par une de leurs commissions


class DiscordTestIn(BaseModel):
    webhook: str = Field(max_length=300)


class ApiKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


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
    user = fetch_one(conn, """SELECT u.id, u.email, u.display_name, u.created_at, u.plan, u.plan_since, u.username, u.is_admin,
                                     a.avatar_key
                              FROM users u LEFT JOIN user_avatars a ON a.user_id = u.id WHERE u.id=:id""", id=uid)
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


def require_pro(user: dict = Depends(current_user)) -> dict:
    if user["plan"] != "pro":
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, {"code": "pro_required", "message": "Fonction réservée au plan Pro"})
    return user


def _public_user(u: dict) -> dict:
    out = {k: u.get(k) for k in ("id", "email", "display_name", "plan", "username", "is_admin")}
    out["avatar_url"] = f"/auth/avatars/{u['avatar_key']}.jpg" if u.get("avatar_key") else None
    return out


def _demo_admin() -> bool:
    return os.environ.get("DEMO_ADMIN", "false").lower() == "true"


@app.on_event("startup")
def seed_demo_admin() -> None:
    """Compte de démonstration admin / admin (plan Pro) si DEMO_ADMIN=true. À désactiver en production."""
    if not _demo_admin():
        return
    pwd = os.environ.get("DEMO_ADMIN_PASSWORD", "admin")
    try:
        with get_engine().begin() as conn:
            row = fetch_one(conn, "SELECT id, password_hash FROM users WHERE lower(username) = 'admin'")
            if row:
                try:
                    hasher.verify(row["password_hash"], pwd)
                    ok = True
                except (VerifyMismatchError, InvalidHashError):
                    ok = False
                conn.execute(text(f"""UPDATE users SET plan='pro', is_admin=TRUE, plan_since=COALESCE(plan_since, now())
                                      {'' if ok else ', password_hash=:h'} WHERE id=:id"""),
                             {"id": row["id"], "h": hasher.hash(pwd)})
            else:
                uid = conn.execute(text("""INSERT INTO users (email, password_hash, display_name, username, plan, plan_since, is_admin)
                                           VALUES ('admin@fortuna.local', :h, 'Admin', 'admin', 'pro', now(), TRUE)
                                           ON CONFLICT DO NOTHING RETURNING id"""), {"h": hasher.hash(pwd)}).scalar()
                if uid:
                    conn.execute(text("INSERT INTO user_settings (user_id) VALUES (:id) ON CONFLICT DO NOTHING"), {"id": uid})
        log.warning("Compte de démonstration « admin » (plan Pro) actif : DEMO_ADMIN=false en production")
    except Exception:  # noqa: BLE001 — base pas encore migrée : on réessaiera au prochain démarrage
        log.exception("Création du compte de démonstration impossible")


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
    user = {"id": uid, "email": body.email.lower(), "display_name": body.display_name.strip(), "plan": "free",
            "username": None, "is_admin": False, "avatar_key": None}
    return {"token": make_token(uid), "user": _public_user(user), "settings": _settings(conn, uid)}


@app.post("/login")
def login(body: LoginIn, request: Request, conn: Connection = Depends(db)):
    _rate_limit(request)
    ident = body.email.strip()
    u = fetch_one(conn, """SELECT u.id, u.email, u.display_name, u.password_hash, u.plan, u.username, u.is_admin, a.avatar_key
                           FROM users u LEFT JOIN user_avatars a ON a.user_id = u.id
                           WHERE u.email = lower(:e) OR (u.username IS NOT NULL AND lower(u.username) = lower(:e))""", e=ident)
    try:
        if not u:
            raise VerifyMismatchError
        hasher.verify(u["password_hash"], body.password)
    except (VerifyMismatchError, InvalidHashError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "E-mail ou mot de passe incorrect")
    if hasher.check_needs_rehash(u["password_hash"]):
        conn.execute(text("UPDATE users SET password_hash=:h WHERE id=:id"), {"h": hasher.hash(body.password), "id": u["id"]})
    conn.execute(text("UPDATE users SET last_login_at=now() WHERE id=:id"), {"id": u["id"]})
    if u["is_admin"] and _demo_admin() and u["plan"] != "pro":
        # compte de démonstration : chaque connexion repart en Pro (le toggle a pu le basculer en gratuit)
        conn.execute(text("UPDATE users SET plan='pro', plan_since=now() WHERE id=:id"), {"id": u["id"]})
        u = {**u, "plan": "pro"}
    return {"token": make_token(u["id"]), "user": _public_user(u), "settings": _settings(conn, u["id"])}


@app.get("/me")
def me(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    return {"user": _public_user(user), "settings": _settings(conn, user["id"])}


@app.put("/plan")
def set_plan(body: PlanIn, user: dict = Depends(current_user), conn: Connection = Depends(db)):
    """Abonnement simulé (BILLING_MODE=simulation) : bascule Free / Pro pour tester les limites des deux plans.
    Avec un vrai prestataire de paiement, ce changement serait fait par son webhook, pas par l'utilisateur."""
    if os.environ.get("BILLING_MODE", "simulation") != "simulation":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Changement de plan via le prestataire de paiement uniquement")
    if user["plan"] == "pro" and body.plan != "pro":
        # un abonné Pro ne repasse pas lui-même en gratuit : la fin d'abonnement viendra du prestataire de paiement
        # (résiliation à l'échéance), jamais d'un clic dans l'interface
        raise HTTPException(status.HTTP_409_CONFLICT,
                            {"code": "downgrade_not_allowed", "message": "Abonnement Pro actif : retour au gratuit impossible"})
    conn.execute(text("UPDATE users SET plan=:p, plan_since=CASE WHEN plan<>:p THEN now() ELSE plan_since END WHERE id=:id"),
                 {"p": body.plan, "id": user["id"]})
    return {**_public_user(user), "plan": body.plan}


@app.patch("/me")
def update_me(body: ProfileIn, user: dict = Depends(current_user), conn: Connection = Depends(db)):
    conn.execute(text("UPDATE users SET display_name=:n WHERE id=:id"), {"n": body.display_name.strip(), "id": user["id"]})
    return {**_public_user(user), "display_name": body.display_name.strip()}


# ---------------------------------------------------------------- photo de profil
AVATAR_MAX_BYTES = 5 * 1024 * 1024
AVATAR_SIZE = 256


def make_avatar(data: bytes) -> bytes:
    """Vignette carrée JPEG : l'image envoyée est entièrement décodée puis ré-encodée (métadonnées EXIF, GPS,
    contenu caché supprimés) ; refus des formats non image et des images démesurées (bombe de décompression)."""
    from io import BytesIO

    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = 40_000_000
    try:
        with Image.open(BytesIO(data)) as im:
            if im.format not in {"JPEG", "PNG", "WEBP", "GIF"}:
                raise ValueError(im.format)
            im = ImageOps.exif_transpose(im).convert("RGB")
            w, h = im.size
            side = min(w, h)
            im = im.crop(((w - side) // 2, (h - side) // 2, (w + side) // 2, (h + side) // 2))
            im = im.resize((AVATAR_SIZE, AVATAR_SIZE), Image.LANCZOS)
            out = BytesIO()
            im.save(out, "JPEG", quality=86, optimize=True)
            return out.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Image invalide (JPEG, PNG, WebP ou GIF)") from e


@app.put("/me/avatar")
async def upload_avatar(request: Request, user: dict = Depends(current_user)):
    """Photo de profil : corps brut de la requête = fichier image (Content-Type image/*), 5 Mo max."""
    if not request.headers.get("content-type", "").startswith("image/"):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Envoyer une image (image/jpeg, image/png…)")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > AVATAR_MAX_BYTES:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Image trop lourde (5 Mo max)")
    jpeg = make_avatar(bytes(data))
    key = secrets.token_urlsafe(18)
    with get_engine().begin() as conn:
        conn.execute(text("""INSERT INTO user_avatars (user_id, avatar_key, image) VALUES (:u, :k, :i)
                             ON CONFLICT (user_id) DO UPDATE SET avatar_key=EXCLUDED.avatar_key, image=EXCLUDED.image,
                                                                 updated_at=now()"""),
                     {"u": user["id"], "k": key, "i": jpeg})
    return _public_user({**user, "avatar_key": key})


@app.delete("/me/avatar")
def delete_avatar(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    conn.execute(text("DELETE FROM user_avatars WHERE user_id=:u"), {"u": user["id"]})
    return _public_user({**user, "avatar_key": None})


@app.get("/avatars/{key}.jpg")
def get_avatar(key: str, conn: Connection = Depends(db)):
    """Image publique (balise <img>) : la clé change à chaque envoi, donc mise en cache longue et immuable."""
    row = fetch_one(conn, "SELECT image FROM user_avatars WHERE avatar_key=:k", k=key[:64])
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Photo introuvable")
    return Response(bytes(row["image"]), media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"})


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


# ---------------------------------------------------------------- alertes (Pro)
@app.get("/alerts")
def list_alerts(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    rows = fetch_all(conn, """
        SELECT p.slug, p.full_name, p.country, p.category,
               (CASE WHEN EXISTS (SELECT 1 FROM person_photos ph WHERE ph.person_id = p.id)
                     THEN '/api/persons/' || p.slug || '/photo' END) AS photo_url,
               a.by_email, a.discord_webhook, a.sms_number, a.only_buys, a.only_open_market, a.min_convergence, a.only_committee, a.created_at, a.last_checked_at,
               (SELECT json_agg(d ORDER BY d.created_at DESC) FROM (
                    SELECT channel, status, detail, n_transactions, created_at FROM alert_deliveries
                    WHERE alert_id = a.id ORDER BY created_at DESC LIMIT 5) d) AS deliveries
        FROM user_alerts a JOIN persons p ON p.id = a.person_id WHERE a.user_id = :u ORDER BY a.created_at DESC""",
        u=user["id"])
    return {"alerts": rows, "channels": {"email": bool(os.environ.get("SMTP_HOST")),
                                         "sms": bool(os.environ.get("TWILIO_ACCOUNT_SID")), "discord": True}}


def _check_alert(body: AlertIn) -> AlertIn:
    hook = (body.discord_webhook or "").strip() or None
    sms = (body.sms_number or "").replace(" ", "") or None
    if hook and not notify.is_discord_webhook(hook):
        raise HTTPException(422, "Webhook Discord invalide (https://discord.com/api/webhooks/…)")
    if sms and not notify.is_phone(sms):
        raise HTTPException(422, "Numéro au format international requis (+33612345678)")
    if not (body.by_email or hook or sms):
        raise HTTPException(422, "Choisissez au moins un canal")
    return AlertIn(by_email=body.by_email, discord_webhook=hook, sms_number=sms, only_buys=body.only_buys,
                   only_open_market=body.only_open_market, min_convergence=body.min_convergence,
                   only_committee=body.only_committee)


@app.put("/alerts/{slug}")
def put_alert(slug: str, body: AlertIn, user: dict = Depends(require_pro), conn: Connection = Depends(db)):
    p = fetch_one(conn, "SELECT id FROM persons WHERE slug=:s", s=slug)
    if not p:
        raise HTTPException(404, "Personne introuvable")
    b = _check_alert(body)
    conn.execute(text("""
        INSERT INTO user_alerts (user_id, person_id, by_email, discord_webhook, sms_number, only_buys, only_open_market,
                                 min_convergence, only_committee)
        VALUES (:u, :p, :e, :d, :s, :b, :om, :mc, :oc)
        ON CONFLICT (user_id, person_id) DO UPDATE SET by_email=EXCLUDED.by_email, discord_webhook=EXCLUDED.discord_webhook,
            sms_number=EXCLUDED.sms_number, only_buys=EXCLUDED.only_buys, only_open_market=EXCLUDED.only_open_market,
            min_convergence=EXCLUDED.min_convergence, only_committee=EXCLUDED.only_committee"""),
        {"u": user["id"], "p": p["id"], "e": b.by_email, "d": b.discord_webhook, "s": b.sms_number, "b": b.only_buys,
         "om": b.only_open_market, "mc": b.min_convergence, "oc": b.only_committee})
    return b.model_dump()


@app.delete("/alerts/{slug}", status_code=204)
def delete_alert(slug: str, user: dict = Depends(current_user), conn: Connection = Depends(db)):
    conn.execute(text("""DELETE FROM user_alerts WHERE user_id=:u AND person_id=(SELECT id FROM persons WHERE slug=:s)"""),
                 {"u": user["id"], "s": slug})
    return Response(status_code=204)


@app.post("/alerts/test-discord")
def test_discord(body: DiscordTestIn, request: Request, user: dict = Depends(require_pro)):
    _rate_limit(request)
    if not notify.is_discord_webhook(body.webhook):
        raise HTTPException(422, "Webhook Discord invalide (https://discord.com/api/webhooks/…)")
    try:
        notify.send_discord(body.webhook, f"✅ Fortuna : test d'alerte pour {user['display_name']}. "
                                          "Les nouvelles opérations des personnalités suivies arriveront ici.")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Échec de l'envoi : {e}")
    return {"ok": True}


# ---------------------------------------------------------------- console développeur (Pro)
@app.get("/api-keys")
def list_keys(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    return fetch_all(conn, """SELECT id, name, prefix, created_at, last_used_at, revoked_at FROM api_keys
                              WHERE user_id=:u ORDER BY created_at DESC""", u=user["id"])


@app.post("/api-keys", status_code=201)
def create_key(body: ApiKeyIn, user: dict = Depends(require_pro), conn: Connection = Depends(db)):
    n = fetch_one(conn, "SELECT count(*)::int AS n FROM api_keys WHERE user_id=:u AND revoked_at IS NULL", u=user["id"])["n"]
    if n >= 5:
        raise HTTPException(409, "5 clés actives maximum : révoquez-en une")
    key, prefix, digest = new_api_key()
    row = fetch_one(conn, """INSERT INTO api_keys (user_id, name, prefix, key_hash) VALUES (:u, :n, :p, :h)
                             RETURNING id, name, prefix, created_at, last_used_at, revoked_at""",
                    u=user["id"], n=body.name.strip(), p=prefix, h=digest)
    return {**row, "key": key}  # la clé en clair n'est renvoyée qu'ici, une seule fois


@app.delete("/api-keys/{key_id}", status_code=204)
def revoke_key(key_id: int, user: dict = Depends(current_user), conn: Connection = Depends(db)):
    conn.execute(text("UPDATE api_keys SET revoked_at=now() WHERE id=:k AND user_id=:u AND revoked_at IS NULL"),
                 {"k": key_id, "u": user["id"]})
    return Response(status_code=204)
