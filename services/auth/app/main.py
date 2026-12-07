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
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from fortuna_common import billing, notify, outbox
from fortuna_common.access import PAID, api_monthly_quota, api_per_minute, new_api_key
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
    plan: Literal["free", "pro", "business"]


class CheckoutIn(BaseModel):
    plan: Literal["pro", "business"]
    interval: Literal["month", "year"] = "month"


class AlertIn(BaseModel):
    by_email: bool = True
    discord_webhook: str | None = Field(None, max_length=300)
    sms_number: str | None = Field(None, max_length=20)
    only_buys: bool = False
    only_open_market: bool = False  # achats/ventes au marché libre seulement (hors attributions, plans 10b5-1)
    min_convergence: int = Field(0, ge=0, le=50)  # score de convergence minimal du titre (0 = pas de filtre)
    only_committee: bool = False  # élus : seulement un secteur régulé par une de leurs commissions
    by_telegram: bool = False     # Business : bot Telegram de marque blanche (user_branding)


class DiscordTestIn(BaseModel):
    webhook: str = Field(max_length=300)


class DigestIn(BaseModel):
    email: EmailStr | None = None   # sans compte ; connecté : l'e-mail du compte
    lang: Literal["fr", "en"] = "fr"


class BrandingIn(BaseModel):
    brand_name: str | None = Field(None, max_length=40)
    telegram_bot_token: str | None = Field(None, max_length=80)  # vide = garder l'actuel ; "-" = supprimer
    telegram_chat_id: str | None = Field(None, max_length=40)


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
    """Pro ou Business (Business = tout Pro + API, marque blanche, exports massifs)."""
    if user["plan"] not in PAID:
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, {"code": "pro_required", "message": "Fonction réservée au plan Pro"})
    return user


def require_business(user: dict = Depends(current_user)) -> dict:
    if user["plan"] != "business":
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED,
                            {"code": "business_required", "message": "Fonction réservée au plan Business"})
    return user


PLAN_RANK = {"free": 0, "pro": 1, "business": 2}
PRO_MAX_WEBHOOKS = 3  # Pro : 3 webhooks Discord distincts ; Business : illimité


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
    if u["is_admin"] and _demo_admin() and u["plan"] == "free":
        # compte de démonstration : chaque connexion repart en Pro (le sélecteur a pu le basculer en gratuit)
        conn.execute(text("UPDATE users SET plan='pro', plan_since=now() WHERE id=:id"), {"id": u["id"]})
        u = {**u, "plan": "pro"}
    return {"token": make_token(u["id"]), "user": _public_user(u), "settings": _settings(conn, u["id"])}


@app.get("/me")
def me(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    return {"user": _public_user(user), "settings": _settings(conn, user["id"])}


def _apply_plan(conn: Connection, uid: int, plan: str, **extra) -> None:
    conn.execute(text("""UPDATE users SET plan=:p, plan_since=CASE WHEN plan<>:p THEN now() ELSE plan_since END,
                                billing_interval=COALESCE(:i, billing_interval), plan_until=:until,
                                stripe_customer_id=COALESCE(:c, stripe_customer_id),
                                stripe_subscription_id=COALESCE(:s, stripe_subscription_id)
                         WHERE id=:id"""),
                 {"p": plan, "id": uid, "i": extra.get("interval"), "until": extra.get("until"),
                  "c": extra.get("customer"), "s": extra.get("subscription")})


@app.put("/plan")
def set_plan(body: PlanIn, user: dict = Depends(current_user), conn: Connection = Depends(db)):
    """Abonnement simulé (BILLING_MODE=simulation) : passage à un palier supérieur sans paiement.
    Un abonné ne redescend pas lui-même (la fin d'abonnement vient du prestataire de paiement, à l'échéance) ;
    seul le compte de démonstration (admin) choisit librement son palier pour tester les trois niveaux."""
    if billing.mode() != "simulation":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Changement de plan via le prestataire de paiement uniquement")
    if PLAN_RANK[body.plan] < PLAN_RANK[user["plan"]] and not (user["is_admin"] and _demo_admin()):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            {"code": "downgrade_not_allowed", "message": "Abonnement actif : retour à un palier inférieur impossible"})
    _apply_plan(conn, user["id"], body.plan)
    return {**_public_user(user), "plan": body.plan}


# ---------------------------------------------------------------- facturation (Stripe, ou simulation)
def _public_url() -> str:
    return os.environ.get("PUBLIC_URL", "http://localhost:8080").rstrip("/")


@app.get("/billing")
def billing_info(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    u = fetch_one(conn, """SELECT plan, plan_since, billing_interval, plan_until, stripe_customer_id IS NOT NULL AS has_customer
                           FROM users WHERE id=:id""", id=user["id"])
    return {**u, "mode": billing.mode(), "stripe_ready": billing.stripe_ready(),
            "prices_eur": {"pro_month": 10, "pro_year": 100, "business_month": 149}}


@app.post("/billing/checkout")
def billing_checkout(body: CheckoutIn, user: dict = Depends(current_user), conn: Connection = Depends(db)):
    """Abonnement : session Stripe Checkout (URL de paiement) ; en simulation, le palier est appliqué tout de suite."""
    if body.plan == "business" and body.interval != "month":
        raise HTTPException(422, "Business : abonnement mensuel uniquement")
    if PLAN_RANK[body.plan] <= PLAN_RANK[user["plan"]] and not (user["is_admin"] and _demo_admin()):
        raise HTTPException(409, {"code": "already_subscribed", "message": "Palier déjà actif ou supérieur"})
    if not billing.stripe_ready():
        if billing.mode() != "simulation":
            raise HTTPException(503, "Paiement indisponible : STRIPE_SECRET_KEY manquant")
        _apply_plan(conn, user["id"], body.plan, interval=body.interval)
        return {"mode": "simulation", "plan": body.plan, "url": None}
    price = billing.price_id(body.plan, body.interval)
    if not price:
        raise HTTPException(503, f"Prix Stripe non configuré pour {body.plan}/{body.interval}")
    cust = fetch_one(conn, "SELECT stripe_customer_id FROM users WHERE id=:id", id=user["id"])["stripe_customer_id"]
    try:
        sess = billing.checkout_session(price=price, user_id=user["id"], email=user["email"], customer=cust,
                                        success_url=f"{_public_url()}/reglages?abonnement=ok",
                                        cancel_url=f"{_public_url()}/tarifs")
    except Exception as e:  # noqa: BLE001
        log.exception("Stripe Checkout")
        raise HTTPException(502, f"Stripe indisponible : {e}")
    return {"mode": "stripe", "plan": body.plan, "url": sess["url"]}


@app.post("/billing/portal")
def billing_portal(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    """Portail client Stripe (carte, facture, résiliation)."""
    cust = fetch_one(conn, "SELECT stripe_customer_id FROM users WHERE id=:id", id=user["id"])["stripe_customer_id"]
    if not billing.stripe_ready() or not cust:
        raise HTTPException(409, {"code": "no_subscription", "message": "Aucun abonnement Stripe sur ce compte"})
    try:
        return {"url": billing.portal_session(customer=cust, return_url=f"{_public_url()}/reglages")["url"]}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Stripe indisponible : {e}")


def _billing_user(conn: Connection, obj: dict) -> int | None:
    ref = obj.get("client_reference_id") or (obj.get("metadata") or {}).get("user_id")
    if ref and str(ref).isdigit() and fetch_one(conn, "SELECT 1 AS ok FROM users WHERE id=:id", id=int(ref)):
        return int(ref)
    if obj.get("customer"):
        row = fetch_one(conn, "SELECT id FROM users WHERE stripe_customer_id=:c", c=obj["customer"])
        return row["id"] if row else None
    return None


@app.post("/billing/webhook")
async def billing_webhook(request: Request, conn: Connection = Depends(db)):
    """Webhook Stripe : seule source de vérité de `users.plan` une fois le paiement branché. Signature vérifiée
    (STRIPE_WEBHOOK_SECRET, 5 min de tolérance), événements idempotents (`billing_events`)."""
    import json

    secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
    if not secret:
        raise HTTPException(503, "Webhook Stripe non configuré (STRIPE_WEBHOOK_SECRET)")
    payload = await request.body()
    if not billing.verify_signature(payload, request.headers.get("stripe-signature"), secret):
        raise HTTPException(400, "Signature Stripe invalide")
    evt = json.loads(payload)
    obj = (evt.get("data") or {}).get("object") or {}
    uid = _billing_user(conn, obj)
    first = conn.execute(text("""INSERT INTO billing_events (id, type, user_id) VALUES (:id, :t, :u)
                                 ON CONFLICT (id) DO NOTHING RETURNING id"""),
                         {"id": evt.get("id"), "t": evt.get("type"), "u": uid}).scalar()
    if not first:
        return {"received": True, "duplicate": True}
    etype = evt.get("type", "")
    if uid is None:
        log.warning("Webhook Stripe %s : utilisateur introuvable", etype)
        return {"received": True, "user": None}
    if etype == "checkout.session.completed" and obj.get("subscription"):
        sub = billing.get_subscription(obj["subscription"])
        state = billing.subscription_state({**sub, "customer": sub.get("customer") or obj.get("customer")})
    elif etype in ("customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted"):
        state = billing.subscription_state(obj)
        if etype == "customer.subscription.deleted":
            state["plan"] = "free"
    else:
        return {"received": True, "ignored": etype}
    _apply_plan(conn, uid, state["plan"], interval=state["interval"], until=state["until"],
                customer=state["customer"], subscription=state["subscription"])
    log.info("Abonnement Stripe : utilisateur %s → %s (%s)", uid, state["plan"], etype)
    return {"received": True, "plan": state["plan"]}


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
               a.by_email, a.discord_webhook, a.sms_number, a.by_telegram, a.only_buys, a.only_open_market, a.min_convergence, a.only_committee, a.created_at, a.last_checked_at,
               (SELECT json_agg(d ORDER BY d.created_at DESC) FROM (
                    SELECT channel, status, detail, n_transactions, created_at FROM alert_deliveries
                    WHERE alert_id = a.id ORDER BY created_at DESC LIMIT 5) d) AS deliveries
        FROM user_alerts a JOIN persons p ON p.id = a.person_id WHERE a.user_id = :u ORDER BY a.created_at DESC""",
        u=user["id"])
    tg = fetch_one(conn, """SELECT telegram_bot_token IS NOT NULL AND telegram_chat_id IS NOT NULL AS ok
                            FROM user_branding WHERE user_id = :u""", u=user["id"])
    return {"alerts": rows, "channels": {"email": bool(notify.email_provider()), "sms": notify.sms_configured(),
                                         "discord": True, "telegram": bool(tg and tg["ok"]),
                                         "demo_outbox": notify.demo_outbox()}}


def _check_alert(body: AlertIn) -> AlertIn:
    hook = (body.discord_webhook or "").strip() or None
    sms = (body.sms_number or "").replace(" ", "") or None
    if hook and not notify.is_discord_webhook(hook):
        raise HTTPException(422, "Webhook Discord invalide (https://discord.com/api/webhooks/…)")
    if sms and not notify.is_phone(sms):
        raise HTTPException(422, "Numéro au format international requis (+33612345678)")
    if not (body.by_email or hook or sms or body.by_telegram):
        raise HTTPException(422, "Choisissez au moins un canal")
    return AlertIn(by_email=body.by_email, discord_webhook=hook, sms_number=sms, only_buys=body.only_buys,
                   only_open_market=body.only_open_market, min_convergence=body.min_convergence,
                   only_committee=body.only_committee, by_telegram=body.by_telegram)


@app.put("/alerts/{slug}")
def put_alert(slug: str, body: AlertIn, user: dict = Depends(require_pro), conn: Connection = Depends(db)):
    p = fetch_one(conn, "SELECT id FROM persons WHERE slug=:s", s=slug)
    if not p:
        raise HTTPException(404, "Personne introuvable")
    b = _check_alert(body)
    if b.by_telegram and user["plan"] != "business":
        raise HTTPException(402, {"code": "business_required", "message": "Bot Telegram : plan Business"})
    if b.discord_webhook and user["plan"] != "business":
        hooks = {r["discord_webhook"] for r in fetch_all(conn, """SELECT DISTINCT discord_webhook FROM user_alerts
            WHERE user_id=:u AND discord_webhook IS NOT NULL AND person_id <> :p""", u=user["id"], p=p["id"])}
        if b.discord_webhook not in hooks and len(hooks) >= PRO_MAX_WEBHOOKS:
            raise HTTPException(409, {"code": "webhook_limit",
                                      "message": f"Plan Pro : {PRO_MAX_WEBHOOKS} webhooks Discord distincts au plus (Business : illimité)"})
    conn.execute(text("""
        INSERT INTO user_alerts (user_id, person_id, by_email, discord_webhook, sms_number, only_buys, only_open_market,
                                 min_convergence, only_committee, by_telegram)
        VALUES (:u, :p, :e, :d, :s, :b, :om, :mc, :oc, :tg)
        ON CONFLICT (user_id, person_id) DO UPDATE SET by_email=EXCLUDED.by_email, discord_webhook=EXCLUDED.discord_webhook,
            sms_number=EXCLUDED.sms_number, only_buys=EXCLUDED.only_buys, only_open_market=EXCLUDED.only_open_market,
            min_convergence=EXCLUDED.min_convergence, only_committee=EXCLUDED.only_committee, by_telegram=EXCLUDED.by_telegram"""),
        {"u": user["id"], "p": p["id"], "e": b.by_email, "d": b.discord_webhook, "s": b.sms_number, "b": b.only_buys,
         "om": b.only_open_market, "mc": b.min_convergence, "oc": b.only_committee, "tg": b.by_telegram})
    return b.model_dump()


@app.delete("/alerts/{slug}", status_code=204)
def delete_alert(slug: str, user: dict = Depends(current_user), conn: Connection = Depends(db)):
    conn.execute(text("""DELETE FROM user_alerts WHERE user_id=:u AND person_id=(SELECT id FROM persons WHERE slug=:s)"""),
                 {"u": user["id"], "s": slug})
    return Response(status_code=204)


@app.post("/alerts/test-discord")
def test_discord(body: DiscordTestIn, request: Request, user: dict = Depends(require_pro), conn: Connection = Depends(db)):
    _rate_limit(request)
    if not notify.is_discord_webhook(body.webhook):
        raise HTTPException(422, "Webhook Discord invalide (https://discord.com/api/webhooks/…)")
    brand, card = None, None
    if user["plan"] == "business":
        row = fetch_one(conn, "SELECT brand_name FROM user_branding WHERE user_id = :u", u=user["id"])
        brand = row["brand_name"] if row else None
        card = _sample_card(brand)
    msg = (f"✅ {brand or 'Fortuna'} : test d'alerte pour {user['display_name']}. "
           "Les nouvelles opérations des personnalités suivies arriveront ici.")
    st, detail = outbox.deliver("discord", lambda: notify.send_discord(body.webhook, msg, username=brand, image=card),
                                recipient="Discord", body=msg, user_id=user["id"], kind="test", image=card)
    if st == "failed":
        raise HTTPException(502, f"Échec de l'envoi : {detail}")
    return {"ok": True}


def _sample_card(brand: str | None) -> bytes | None:
    try:
        from fortuna_common.cards import CardRow, compact, render_card

        return render_card(title="Exemple : Nancy Pelosi", subtitle="Carte de test — vos alertes ressembleront à ceci",
                           kicker="Test", brand=brand,
                           rows=[CardRow("BUY", "Achat · NVDA · NVIDIA Corp", compact(750_000), "05/12/2026", "Convergence 9"),
                                 CardRow("SELL", "Vente · AAPL · Apple Inc.", compact(32_500), "02/12/2026")],
                           footer="Source officielle : STOCK Act (House Clerk)",
                           disclaimer="Exemple fictif. Pas un conseil en investissement.")
    except Exception:  # noqa: BLE001
        log.exception("Carte de test")
        return None


# ---------------------------------------------------------------- marque blanche (Business)
def _mask(token: str | None) -> str | None:
    return f"{token.split(':')[0]}:…{token[-4:]}" if token else None


@app.get("/branding")
def get_branding(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    row = fetch_one(conn, "SELECT brand_name, telegram_bot_token, telegram_chat_id FROM user_branding WHERE user_id=:u",
                    u=user["id"]) or {}
    return {"brand_name": row.get("brand_name"), "telegram_chat_id": row.get("telegram_chat_id"),
            "telegram_token_hint": _mask(row.get("telegram_bot_token")), "plan": user["plan"]}


@app.put("/branding")
def put_branding(body: BrandingIn, user: dict = Depends(require_business), conn: Connection = Depends(db)):
    """Nom affiché (Discord, Telegram, cartes PNG) et bot Telegram de l'abonné. Le jeton n'est jamais renvoyé."""
    token = (body.telegram_bot_token or "").strip()
    chat = (body.telegram_chat_id or "").strip() or None
    if token and token != "-" and not notify.is_telegram_token(token):
        raise HTTPException(422, "Jeton de bot Telegram invalide (format 123456789:AA…, fourni par @BotFather)")
    if chat and not notify.is_telegram_chat(chat):
        raise HTTPException(422, "Identifiant de discussion Telegram invalide (-100… ou @canal)")
    conn.execute(text("""
        INSERT INTO user_branding (user_id, brand_name, telegram_bot_token, telegram_chat_id)
        VALUES (:u, :n, NULLIF(NULLIF(:t, ''), '-'), :c)
        ON CONFLICT (user_id) DO UPDATE SET brand_name = EXCLUDED.brand_name, telegram_chat_id = EXCLUDED.telegram_chat_id,
            telegram_bot_token = CASE WHEN :t = '-' THEN NULL WHEN :t = '' THEN user_branding.telegram_bot_token
                                      ELSE EXCLUDED.telegram_bot_token END,
            updated_at = now()"""),
        {"u": user["id"], "n": (body.brand_name or "").strip() or None, "t": token, "c": chat})
    return get_branding(user, conn)


@app.post("/branding/test-telegram")
def test_telegram(request: Request, user: dict = Depends(require_business), conn: Connection = Depends(db)):
    _rate_limit(request)
    row = fetch_one(conn, "SELECT brand_name, telegram_bot_token, telegram_chat_id FROM user_branding WHERE user_id=:u",
                    u=user["id"])
    if not row or not row["telegram_bot_token"] or not row["telegram_chat_id"]:
        raise HTTPException(409, {"code": "telegram_not_configured", "message": "Renseignez le jeton du bot et la discussion"})
    card = _sample_card(row["brand_name"])
    msg = f"✅ {row['brand_name'] or 'Fortuna'} : test du bot Telegram. Les alertes arriveront ici avec leur carte."
    st, detail = outbox.deliver("telegram", lambda: notify.send_telegram(row["telegram_bot_token"], row["telegram_chat_id"],
                                                                        msg, image=card),
                                recipient=f"Telegram {row['telegram_chat_id']}", body=msg, user_id=user["id"], kind="test",
                                image=card)
    if st == "failed":
        raise HTTPException(502, f"Échec de l'envoi : {detail}")
    return {"ok": True, "status": st}


# ---------------------------------------------------------------- récap hebdomadaire (gratuit)
def _digest_status(conn: Connection, email: str) -> dict:
    row = fetch_one(conn, """SELECT confirmed_at, unsubscribed_at, lang FROM digest_subscribers WHERE email = lower(:e)""",
                    e=email)
    if not row or row["unsubscribed_at"]:
        return {"subscribed": False, "pending": False}
    return {"subscribed": row["confirmed_at"] is not None, "pending": row["confirmed_at"] is None, "lang": row["lang"]}


def _optional_user(request: Request, conn: Connection) -> dict | None:
    auth = request.headers.get("authorization") or ""
    if not auth.lower().startswith("bearer "):
        return None
    try:
        uid = int(jwt.decode(auth[7:], settings.jwt_secret, algorithms=["HS256"])["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None
    return fetch_one(conn, "SELECT id, email FROM users WHERE id = :id", id=uid)


@app.get("/digest")
def digest_status(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    return _digest_status(conn, user["email"])


@app.post("/digest/subscribe")
def digest_subscribe(body: DigestIn, request: Request, conn: Connection = Depends(db)):
    """Inscription au « Récap des Insiders ». Connecté : e-mail du compte, inscription immédiate. Sans compte : un
    e-mail de confirmation (double opt-in) part d'abord ; rien n'est envoyé tant que le lien n'est pas ouvert."""
    user = _optional_user(request, conn)
    if not user:
        _rate_limit(request)
        if not body.email:
            raise HTTPException(422, "E-mail requis")
    email = (user["email"] if user else str(body.email)).lower()
    token = secrets.token_urlsafe(24)
    row = conn.execute(text("""
        INSERT INTO digest_subscribers (email, user_id, lang, token, confirmed_at)
        VALUES (:e, CAST(:u AS bigint), :l, :t, CASE WHEN CAST(:u AS bigint) IS NULL THEN NULL ELSE now() END)
        ON CONFLICT (email) DO UPDATE SET lang = EXCLUDED.lang, unsubscribed_at = NULL,
            user_id = COALESCE(digest_subscribers.user_id, EXCLUDED.user_id),
            confirmed_at = COALESCE(digest_subscribers.confirmed_at, EXCLUDED.confirmed_at)
        RETURNING token, confirmed_at"""), {"e": email, "u": user["id"] if user else None, "l": body.lang, "t": token}).first()
    if row.confirmed_at is None:
        link = f"{_public_url()}/auth/digest/confirm?token={row.token}"
        fr = body.lang == "fr"
        subject = "Confirmez votre inscription au Récap des Insiders" if fr else "Confirm your Insiders Recap subscription"
        msg = ((f"Bonjour,\n\nPour recevoir chaque lundi « Le Récap des Insiders », confirmez votre inscription :\n{link}\n\n"
                "Si vous n'êtes pas à l'origine de cette demande, ignorez ce message.") if fr else
               (f"Hello,\n\nTo receive \u201cThe Insiders Recap\u201d every Monday, confirm your subscription:\n{link}\n\n"
                "If you did not ask for this, just ignore this email."))
        outbox.deliver("email", lambda: notify.send_email(email, subject, msg), recipient=email, body=msg,
                       subject=subject, kind="confirm")
    return _digest_status(conn, email)


@app.get("/digest/confirm")
def digest_confirm(token: str = Query(..., max_length=64), conn: Connection = Depends(db)):
    n = conn.execute(text("""UPDATE digest_subscribers SET confirmed_at = COALESCE(confirmed_at, now()), unsubscribed_at = NULL
                             WHERE token = :t"""), {"t": token}).rowcount
    return RedirectResponse(f"/recap?abonnement={'confirme' if n else 'invalide'}", status_code=303)


def _unsubscribe(conn: Connection, token: str) -> int:
    return conn.execute(text("UPDATE digest_subscribers SET unsubscribed_at = now() WHERE token = :t AND unsubscribed_at IS NULL"),
                        {"t": token}).rowcount


@app.get("/digest/unsubscribe")
def digest_unsubscribe(token: str = Query(..., max_length=64), conn: Connection = Depends(db)):
    """Lien de désinscription en un clic (présent dans chaque numéro)."""
    _unsubscribe(conn, token)
    return RedirectResponse("/recap?abonnement=desinscrit", status_code=303)


@app.post("/digest/unsubscribe", status_code=204)
def digest_unsubscribe_post(token: str = Query(..., max_length=64), conn: Connection = Depends(db)):
    """Désinscription « One-Click » (RFC 8058, en-tête List-Unsubscribe-Post) depuis le client de messagerie."""
    _unsubscribe(conn, token)
    return Response(status_code=204)


@app.delete("/digest", status_code=204)
def digest_leave(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    conn.execute(text("UPDATE digest_subscribers SET unsubscribed_at = now() WHERE email = lower(:e)"), {"e": user["email"]})
    return Response(status_code=204)


# ---------------------------------------------------------------- boîte d'envoi de démonstration (admin)
def require_admin(user: dict = Depends(current_user)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(403, "Réservé à l'administrateur")
    return user


@app.get("/admin/outbox")
def admin_outbox(limit: int = Query(50, ge=1, le=200), channel: str | None = Query(None, max_length=10),
                 user: dict = Depends(require_admin), conn: Connection = Depends(db)):
    """Messages sortants (envoyés, gardés faute de fournisseur, en échec), du plus récent au plus ancien."""
    return fetch_all(conn, """
        SELECT o.id, o.channel, o.kind, o.recipient, o.subject, o.body, o.html IS NOT NULL AS has_html,
               o.image IS NOT NULL AS has_image, o.status, o.detail, o.created_at
        FROM outbox o WHERE (CAST(:c AS text) IS NULL OR o.channel = :c)
        ORDER BY o.created_at DESC, o.id DESC LIMIT :l""", c=channel, l=limit)


@app.get("/admin/outbox/{oid}/html")
def admin_outbox_html(oid: int, user: dict = Depends(require_admin), conn: Connection = Depends(db)):
    row = fetch_one(conn, "SELECT html FROM outbox WHERE id = :i", i=oid)
    if not row or not row["html"]:
        raise HTTPException(404, "Pas de version HTML")
    # affiché dans une iframe sandbox : aucun script, aucune ressource externe chargée
    return Response(row["html"], media_type="text/html; charset=utf-8",
                    headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"})


@app.get("/admin/outbox/{oid}/image.png")
def admin_outbox_image(oid: int, user: dict = Depends(require_admin), conn: Connection = Depends(db)):
    row = fetch_one(conn, "SELECT image FROM outbox WHERE id = :i", i=oid)
    if not row or not row["image"]:
        raise HTTPException(404, "Pas d'image")
    return Response(bytes(row["image"]), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


# ---------------------------------------------------------------- console développeur (Business)
@app.get("/api-keys")
def list_keys(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    return fetch_all(conn, """
        SELECT k.id, k.name, k.prefix, k.created_at, k.last_used_at, k.revoked_at,
               COALESCE(u.n, 0)::int AS month_requests
        FROM api_keys k LEFT JOIN api_usage u ON u.key_id = k.id AND u.period = date_trunc('month', now())::date
        WHERE k.user_id=:u ORDER BY k.created_at DESC""", u=user["id"])


@app.get("/api-usage")
def api_usage(user: dict = Depends(current_user), conn: Connection = Depends(db)):
    """Consommation du mois (toutes les clés du compte) face au quota Business."""
    n = fetch_one(conn, """SELECT COALESCE(sum(u.n), 0)::bigint AS n FROM api_usage u JOIN api_keys k ON k.id = u.key_id
                           WHERE k.user_id=:u AND u.period = date_trunc('month', now())::date""", u=user["id"])["n"]
    return {"month_requests": n, "monthly_quota": api_monthly_quota(), "per_minute": api_per_minute(),
            "plan": user["plan"]}


@app.post("/api-keys", status_code=201)
def create_key(body: ApiKeyIn, user: dict = Depends(require_business), conn: Connection = Depends(db)):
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
