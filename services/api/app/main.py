"""API publique en lecture : personnes, portefeuilles, transactions, recherche par nom ou par action."""
from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.engine import Connection

from fortuna_common.access import (FREE_HISTORY_DAYS, FREE_POSITIONS, FREE_PROFILES, QuotaExceeded, Viewer,
                                   count_api_call, free_profile_ids, resolve_viewer)
from fortuna_common.db import fetch_all, fetch_one, get_engine
from fortuna_common.logs import setup_logging
from fortuna_common.fr_indices import classify as fr_index, members as fr_members
from fortuna_common.pea import pea_eligible
from fortuna_common.sqlfrag import EST_AMOUNT, TX_USD
from fortuna_common.copytrade import Target, allocate, orders_text
from fortuna_common.replay import Event, aligned, replay_index, total_return

setup_logging()
app = FastAPI(title="Fortuna API", version="1.0", root_path="/api", docs_url="/docs", openapi_url="/openapi.json")

Country = Literal["US", "CA", "FR", "IT", "GB", "DE", "ES"]
Category = Literal["politician", "investor", "executive"]

SOURCES = {
    "us_house": {"label": "STOCK Act — Chambre des représentants", "url": "https://disclosures-clerk.house.gov/"},
    "us_senate": {"label": "STOCK Act — Sénat", "url": "https://efdsearch.senate.gov/"},
    "sec_13f": {"label": "SEC Form 13F", "url": "https://www.sec.gov/edgar"},
    "sec_form4": {"label": "SEC Form 4", "url": "https://www.sec.gov/edgar"},
    "fr_hatvp": {"label": "HATVP — déclarations d'intérêts", "url": "https://www.hatvp.fr/open-data/"},
    "fr_amf": {"label": "AMF — déclarations des dirigeants", "url": "https://bdif.amf-france.org/"},
    "us_oge": {"label": "OGE — Periodic Transaction Reports (278-T)",
               "url": "https://extapps2.oge.gov/Web/OGE.nsf/Officials%20Individual%20Disclosures%20Search%20Collection?OpenForm"},
    "uk_parliament": {"label": "UK Parliament — Register of Members' Financial Interests",
                      "url": "https://interests-api.parliament.uk/"},
    "de_bafin": {"label": "BaFin — Directors' Dealings", "url": "https://portal.mvp.bafin.de/database/DealingsInfo/"},
    "es_cnmv": {"label": "CNMV — Notificaciones de directivos",
                "url": "https://www.cnmv.es/portal/Consultas/Directivos-Consulta.aspx"},
}

# commission de l'élu dont la juridiction couvre le secteur du titre (badge « Commission ») : à joindre après
# `securities s`, colonnes committee_fr / committee_en (NULL sinon)
COMMITTEE_JOIN = """LEFT JOIN LATERAL (
    SELECT COALESCE(c.label_fr, c.name) AS committee_fr, COALESCE(c.label_en, c.name) AS committee_en
    FROM person_committees pc JOIN committees c ON c.id = pc.committee_id
    WHERE pc.person_id = t.person_id AND t.tx_type IN ('BUY', 'SELL') AND s.sector = ANY(c.sectors)
    ORDER BY pc.rank NULLS LAST LIMIT 1) cm ON TRUE"""

# « achat réel » : achat au marché libre (Form 4 code P, BaFin/CNMV/AMF hors souscription, élus), hors plan 10b5-1
REAL_BUY = "(t.open_market AND t.tx_type = 'BUY')"


def db():
    with get_engine().connect() as conn:
        yield conn


def viewer(response: Response, conn: Connection = Depends(db), authorization: str | None = Header(None),
           x_api_key: str | None = Header(None)) -> Viewer:
    v = resolve_viewer(conn, authorization, x_api_key)
    if v.key_id is not None:  # clé API Business : quotas (par minute et par mois), en-têtes X-RateLimit-*
        try:
            response.headers.update(count_api_call(conn, v.key_id, v.user_id))
        except QuotaExceeded as e:
            conn.commit()
            raise HTTPException(429, {"code": e.code, "message": e.message}, headers=e.headers)
    conn.commit()  # last_used_at et compteurs de la clé API
    return v


def require_pro(v: Viewer = Depends(viewer)) -> Viewer:
    if not v.pro:
        raise HTTPException(402, {"code": "pro_required", "message": "Fonction réservée au plan Pro"})
    return v


def require_business(v: Viewer = Depends(viewer)) -> Viewer:
    if not v.business:
        raise HTTPException(402, {"code": "business_required", "message": "Fonction réservée au plan Business"})
    return v


def free_ids(conn: Connection, v: Viewer) -> set[int] | None:
    """Gratuit : identifiants du Top 10 (fiches complètes) ; None = toutes les fiches (Pro / Business)."""
    return None if v.pro else free_profile_ids(conn)


def check_profile(conn: Connection, p: dict, v: Viewer) -> dict:
    """Données détaillées d'une fiche hors Top 10 : HTTP 402 en gratuit (jamais envoyées)."""
    ids = free_ids(conn, v)
    if ids is not None and p["id"] not in ids:
        raise HTTPException(402, {"code": "profile_locked",
                                  "message": f"Le plan gratuit donne accès au Top {FREE_PROFILES} des personnalités"})
    return p


def history_cutoff(v: Viewer) -> date | None:
    """Plan gratuit : opérations des 30 derniers jours seulement (les plus anciennes ne sont pas envoyées)."""
    return None if v.pro else date.today() - timedelta(days=FREE_HISTORY_DAYS)


@app.get("/plan")
def plan(v: Viewer = Depends(viewer)):
    return {"plan": v.plan, "via": v.via, "free_history_days": FREE_HISTORY_DAYS, "free_positions": FREE_POSITIONS,
            "free_profiles": FREE_PROFILES}


# URL versionnée (date de mise en cache) : le navigateur et nginx la gardent un an sans revalider
PHOTO = """(SELECT '/api/persons/' || p.slug || '/photo?v=' || extract(epoch FROM ph.fetched_at)::bigint
            FROM person_photos ph WHERE ph.person_id = p.id)"""
PERSON_COLS = f"""p.id, p.slug, p.full_name, p.category, p.country, p.role, p.organization, p.party,
    {PHOTO} AS photo_url,
    COALESCE(s.total_value_usd, 0)::float AS total_value_usd, COALESCE(s.total_cost_usd, 0)::float AS total_cost_usd,
    COALESCE(s.unrealized_usd, 0)::float AS unrealized_usd, COALESCE(s.realized_usd, 0)::float AS realized_usd,
    s.perf_pct::float AS perf_pct, COALESCE(s.n_positions, 0) AS n_positions,
    COALESCE(s.n_transactions, 0) AS n_transactions, s.last_activity, s.top_sector,
    COALESCE(s.unlisted_value_usd, 0)::float AS unlisted_value_usd, p.is_entity, p.photo_source,
    COALESCE(s.n_buys, 0) AS n_buys, COALESCE(s.n_sells, 0) AS n_sells,
    COALESCE(s.buy_volume_usd, 0)::float AS buy_volume_usd, COALESCE(s.sell_volume_usd, 0)::float AS sell_volume_usd,
    s.first_activity, COALESCE(s.n_declared_holdings, 0) AS n_declared_holdings,
    COALESCE(s.profile_kind, 'empty') AS profile_kind, COALESCE(s.has_floor_values, FALSE) AS has_floor_values,
    s.perf_1m::float AS perf_1m, s.perf_1y::float AS perf_1y, s.perf_3y::float AS perf_3y, s.perf_5y::float AS perf_5y,
    s.perf_coverage_pct::float AS perf_coverage_pct"""

NAME_MATCH = """(f_unaccent(lower(p.full_name)) LIKE '%' || f_unaccent(lower(:q)) || '%'
                 OR f_unaccent(lower(p.full_name)) % f_unaccent(lower(:q))
                 OR f_unaccent(lower(COALESCE(p.organization, ''))) LIKE '%' || f_unaccent(lower(:q)) || '%')"""

SEC_MATCH = """(upper(s.ticker) = upper(:q) OR upper(s.market_symbol) = upper(:q)
                OR f_unaccent(lower(s.name)) LIKE '%' || f_unaccent(lower(:q)) || '%')"""


def _person(conn: Connection, slug: str, v: Viewer | None = None) -> dict:
    """Fiche d'une personne ; avec `v`, refuse (402) les données détaillées d'une fiche hors Top 10 en gratuit."""
    p = fetch_one(conn, f"SELECT {PERSON_COLS} FROM persons p LEFT JOIN person_stats s ON s.person_id=p.id "
                        "WHERE p.slug=:slug", slug=slug)
    if not p:
        raise HTTPException(404, "Personne introuvable")
    return check_profile(conn, p, v) if v is not None else p


@app.get("/health")
def health(conn: Connection = Depends(db)):
    fetch_one(conn, "SELECT 1 AS ok")
    return {"status": "ok"}


@app.get("/overview")
def overview(conn: Connection = Depends(db)):
    counts = fetch_all(conn, "SELECT country, category, count(*)::int AS n FROM persons GROUP BY 1, 2 ORDER BY 1, 2")
    totals = fetch_one(conn, """SELECT (SELECT count(*) FROM persons)::int AS persons,
                                       (SELECT count(*) FROM transactions)::int AS transactions,
                                       (SELECT count(*) FROM holdings)::int AS holdings,
                                       (SELECT count(*) FROM securities)::int AS securities""")
    runs = fetch_all(conn, """SELECT DISTINCT ON (source) source, status, finished_at, inserted, message
                              FROM ingest_runs ORDER BY source, started_at DESC""")
    for r in runs:
        r["label"] = SOURCES.get(r["source"], {}).get("label", r["source"])
    return {"totals": totals, "counts": counts, "sources": runs}


@app.get("/persons")
def list_persons(
    conn: Connection = Depends(db),
    q: str | None = Query(None, max_length=100),
    country: Country | None = None,
    category: Category | None = None,
    sort: Literal["value", "perf", "perf_1m", "perf_1y", "perf_3y", "perf_5y", "activity", "name", "volume"] = "value",
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
    v: Viewer = Depends(viewer),
):
    where, params = ["TRUE"], {"limit": limit, "offset": offset}
    if q:
        where.append(NAME_MATCH)
        params["q"] = q.strip()
    if country:
        where.append("p.country = :country")
        params["country"] = country
    if category:
        where.append("p.category = :category")
        params["category"] = category
    order = {
        "value": "COALESCE(s.total_value_usd, 0) DESC, p.full_name",
        "perf": "s.perf_pct DESC NULLS LAST, p.full_name",
        "perf_1m": "s.perf_1m DESC NULLS LAST, p.full_name",
        "perf_1y": "s.perf_1y DESC NULLS LAST, p.full_name",
        "perf_3y": "s.perf_3y DESC NULLS LAST, p.full_name",
        "perf_5y": "s.perf_5y DESC NULLS LAST, p.full_name",
        "activity": "s.last_activity DESC NULLS LAST, p.full_name",
        "name": "p.full_name",
        "volume": "COALESCE(s.buy_volume_usd, 0) + COALESCE(s.sell_volume_usd, 0) DESC, p.full_name",
    }[sort]
    if q:
        order = f"similarity(f_unaccent(lower(p.full_name)), f_unaccent(lower(:q))) DESC, {order}"
    w = " AND ".join(where)
    rows = fetch_all(conn, f"""SELECT {PERSON_COLS} FROM persons p LEFT JOIN person_stats s ON s.person_id = p.id
                               WHERE {w} ORDER BY {order} LIMIT :limit OFFSET :offset""", **params)
    total = fetch_one(conn, f"SELECT count(*)::int AS n FROM persons p WHERE {w}",
                      **{k: x for k, x in params.items() if k not in ("limit", "offset")})["n"]
    ids = free_ids(conn, v)
    for r in rows:  # gratuit : les fiches hors Top 10 sont listées, mais verrouillées
        r["locked"] = ids is not None and r["id"] not in ids
    return {"total": total, "items": rows, "free_profiles": FREE_PROFILES if ids is not None else None}


@app.get("/persons/{slug}")
def get_person(slug: str, conn: Connection = Depends(db), v: Viewer = Depends(viewer)):
    p = _person(conn, slug)
    ids = free_ids(conn, v)
    p["locked"] = ids is not None and p["id"] not in ids
    if p["locked"]:
        # fiche hors Top 10 en gratuit : identité et compteurs seulement (ni valorisation ni performance)
        for k in ("total_value_usd", "total_cost_usd", "unrealized_usd", "realized_usd", "unlisted_value_usd",
                  "buy_volume_usd", "sell_volume_usd", "perf_pct", "perf_1m", "perf_1y", "perf_3y", "perf_5y",
                  "perf_coverage_pct", "top_sector"):
            p[k] = None
    srcs = fetch_all(conn, """SELECT source, count(*)::int AS n, max(d) AS last FROM (
                                SELECT source, tx_date AS d FROM transactions WHERE person_id=:id
                                UNION ALL SELECT source, as_of_date FROM holdings WHERE person_id=:id) x
                              GROUP BY source ORDER BY source""", id=p["id"])
    for s in srcs:
        s.update(SOURCES.get(s["source"], {"label": s["source"], "url": None}))
    p["sources"] = srcs
    # élus américains : commissions plénières (congress-legislators) et secteurs qu'elles régulent
    p["committees"] = fetch_all(conn, """
        SELECT c.id, c.chamber, c.name, COALESCE(c.label_fr, c.name) AS label_fr, COALESCE(c.label_en, c.name) AS label_en,
               c.sectors, pc.role
        FROM person_committees pc JOIN committees c ON c.id = pc.committee_id
        WHERE pc.person_id = :id ORDER BY cardinality(c.sectors) = 0, pc.rank NULLS LAST, c.id""", id=p["id"])
    return p


@app.get("/persons/{slug}/photo")
def person_photo(slug: str, request: Request, s: Literal["sm", "lg"] = "lg", v: int | None = None,
                 conn: Connection = Depends(db)):
    """Portrait en cache : `s=sm` vignette 96 px (listes), sinon 320 px. Avec `v` (version), cache immuable."""
    row = fetch_one(conn, """SELECT ph.content_type, CASE WHEN :sm THEN COALESCE(ph.data_sm, ph.data) ELSE ph.data END AS data,
                                    extract(epoch FROM ph.fetched_at)::bigint AS ver
                             FROM person_photos ph JOIN persons p ON p.id = ph.person_id WHERE p.slug = :slug""",
                    slug=slug, sm=s == "sm")
    if not row:
        raise HTTPException(404, "Pas de photo")
    etag = f'"{row["ver"]}-{s}"'
    cache = "public, max-age=31536000, immutable" if v == row["ver"] else "public, max-age=86400"
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": cache})
    return Response(content=bytes(row["data"]), media_type=row["content_type"], headers={"Cache-Control": cache, "ETag": etag})


def _pea(rows: list[dict], v: Viewer) -> list[dict]:
    """Badge « PEA* » (Pro) : éligibilité indicative d'après l'ISIN (fortuna_common/pea.py) ; gratuit : non envoyé."""
    for r in rows:
        r["pea_eligible"] = pea_eligible(r.get("isin"), r.get("country"), r.get("name") or r.get("security_name")) \
            if v.pro and r.get("security_id", r.get("ticker")) is not None else None
    return rows


def _positions(conn: Connection, pid: int) -> list[dict]:
    return fetch_all(conn, """
        SELECT s.id AS security_id, s.ticker, s.market_symbol, s.name, COALESCE(s.sector, 'Non classé') AS sector,
               s.country, s.currency, s.isin, pos.shares::float, pos.avg_cost_usd::float, pos.cost_usd::float,
               pos.price_usd::float, pos.value_usd::float, pos.unrealized_usd::float, pos.realized_usd::float,
               pos.perf_pct::float, pos.weight_pct::float, pos.basis, pos.as_of, pos.first_date, pos.is_floor
        FROM positions pos JOIN securities s ON s.id = pos.security_id
        WHERE pos.person_id = :id AND pos.value_usd > 0
        ORDER BY pos.value_usd DESC""", id=pid)


@app.get("/persons/{slug}/positions")
def person_positions(slug: str, conn: Connection = Depends(db), v: Viewer = Depends(viewer)):
    """Gratuit : les FREE_POSITIONS plus grosses lignes, le reste agrégé (montant total, sans le détail)."""
    p = _person(conn, slug, v)
    rows = _pea(_positions(conn, p["id"]), v)
    if v.pro or len(rows) <= FREE_POSITIONS:
        return {"items": rows, "locked": 0, "locked_value_usd": 0.0}
    rest = rows[FREE_POSITIONS:]
    return {"items": rows[:FREE_POSITIONS], "locked": len(rest), "locked_value_usd": sum(r["value_usd"] or 0 for r in rest)}


@app.get("/persons/{slug}/activity")
def person_activity(slug: str, conn: Connection = Depends(db), v: Viewer = Depends(viewer)):
    """Flux déclarés : achats/ventes par mois, titres les plus échangés, répartition sectorielle des opérations.
    Rend lisibles les profils dont seul le flux d'opérations est connu (STOCK Act, OGE, BaFin, CNMV…)."""
    p = _person(conn, slug, v)
    monthly = fetch_all(conn, f"""
        SELECT to_char(date_trunc('month', t.tx_date), 'YYYY-MM') AS month,
               COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'BUY'), 0)::float AS buy_usd,
               COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'SELL'), 0)::float AS sell_usd,
               count(*) FILTER (WHERE t.tx_type = 'BUY')::int AS n_buys,
               count(*) FILTER (WHERE t.tx_type = 'SELL')::int AS n_sells
        FROM transactions t WHERE t.person_id = :id AND t.tx_type IN ('BUY', 'SELL')
          AND t.tx_date > (SELECT max(tx_date) FROM transactions WHERE person_id = :id) - interval '3 years'
        GROUP BY 1 ORDER BY 1""", id=p["id"])
    top = fetch_all(conn, f"""
        SELECT COALESCE(s.ticker, '') AS ticker, s.market_symbol,
               COALESCE(s.name, split_part(t.asset_description, ' — ', 1)) AS name, s.sector,
               count(*) FILTER (WHERE t.tx_type = 'BUY')::int AS n_buys,
               count(*) FILTER (WHERE t.tx_type = 'SELL')::int AS n_sells,
               COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'BUY'), 0)::float AS buy_usd,
               COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'SELL'), 0)::float AS sell_usd,
               max(t.tx_date) AS last_date
        FROM transactions t LEFT JOIN securities s ON s.id = t.security_id
        WHERE t.person_id = :id AND t.tx_type IN ('BUY', 'SELL')
        GROUP BY 1, 2, 3, 4
        ORDER BY COALESCE(sum({TX_USD}), 0) DESC, count(*) DESC LIMIT 25""", id=p["id"])
    sectors = fetch_all(conn, f"""
        SELECT COALESCE(s.sector, 'Non classé') AS sector,
               COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'BUY'), 0)::float AS buy_usd,
               COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'SELL'), 0)::float AS sell_usd,
               count(*)::int AS n
        FROM transactions t LEFT JOIN securities s ON s.id = t.security_id
        WHERE t.person_id = :id AND t.tx_type IN ('BUY', 'SELL') AND t.security_id IS NOT NULL
        GROUP BY 1 ORDER BY COALESCE(sum({TX_USD}), 0) DESC""", id=p["id"])
    n_traded = fetch_one(conn, """SELECT count(DISTINCT t.security_id)::int AS n FROM transactions t
                                  WHERE t.person_id = :id AND t.tx_type IN ('BUY', 'SELL') AND t.security_id IS NOT NULL""",
                         id=p["id"])["n"]
    return {"monthly": monthly, "top": top, "sectors": sectors, "n_traded": n_traded}


@app.get("/persons/{slug}/sectors")
def person_sectors(slug: str, conn: Connection = Depends(db), v: Viewer = Depends(viewer)):
    p = _person(conn, slug, v)
    return fetch_all(conn, """
        WITH held AS (
            SELECT COALESCE(s.sector, 'Non classé') AS sector, sum(pos.value_usd) AS value_usd, count(*) AS n
            FROM positions pos JOIN securities s ON s.id = pos.security_id
            WHERE pos.person_id = :id AND pos.value_usd > 0
            GROUP BY 1),
        buys AS (
            SELECT COALESCE(s.sector, 'Non classé') AS sector, count(*) AS n
            FROM transactions t JOIN securities s ON s.id = t.security_id
            WHERE t.person_id = :id AND t.tx_type = 'BUY'
            GROUP BY 1)
        SELECT h.sector, h.value_usd::float AS value_usd, h.n::int AS n_positions,
               (h.value_usd * 100 / NULLIF(sum(h.value_usd) OVER (), 0))::float AS weight_pct,
               COALESCE(b.n, 0)::int AS n_buys
        FROM held h LEFT JOIN buys b ON b.sector = h.sector
        ORDER BY h.value_usd DESC""", id=p["id"])


@app.get("/persons/{slug}/transactions")
def person_transactions(
    slug: str,
    conn: Connection = Depends(db),
    tx_type: Literal["BUY", "SELL", "EXCHANGE", "GRANT", "EXERCISE", "GIFT", "OTHER"] | None = Query(None, alias="type"),
    real: bool = Query(False, description="achats réels : achats au marché libre seulement (hors attributions, exercices, "
                                          "souscriptions, plans 10b5-1)"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    v: Viewer = Depends(viewer),
):
    p = _person(conn, slug, v)
    cutoff = history_cutoff(v)
    params = {"id": p["id"], "limit": limit, "offset": offset, "t": tx_type, "cut": cutoff}
    filt = "AND t.tx_type = :t" if tx_type else ""
    if real:
        filt += f" AND {REAL_BUY}"
    locked = 0
    if cutoff:
        locked = fetch_one(conn, f"SELECT count(*)::int n FROM transactions t WHERE t.person_id=:id {filt} AND t.tx_date < :cut",
                           **params)["n"]
        filt += " AND t.tx_date >= :cut"
    items = fetch_all(conn, f"""
        SELECT t.id, t.tx_date, t.filed_date, t.tx_type, t.source, t.source_url, t.shares::float, t.price::float,
               t.open_market, t.is_planned,
               t.amount_min::float, t.amount_max::float, t.amount::float, t.currency, t.ownership, t.asset_description,
               s.ticker, s.market_symbol, s.name AS security_name, s.sector, s.isin, s.country,
               t.security_id, {EST_AMOUNT}::float AS amount_est, s.currency AS est_currency,
               cm.committee_fr, cm.committee_en
        FROM transactions t LEFT JOIN securities s ON s.id = t.security_id {COMMITTEE_JOIN}
        WHERE t.person_id = :id {filt}
        ORDER BY t.tx_date DESC, t.id DESC LIMIT :limit OFFSET :offset""", **params)
    _pea(items, v)
    total = fetch_one(conn, f"SELECT count(*)::int n FROM transactions t WHERE t.person_id=:id {filt}", **params)["n"]
    # historique des photos déclarées (13F / HATVP) : variations entre deux dépôts
    snapshots = fetch_all(conn, """
        SELECT source, source_ref, as_of_date, filed_date, source_url, count(*)::int AS lines,
               sum(value)::float AS value, min(currency) AS currency
        FROM holdings WHERE person_id = :id GROUP BY 1, 2, 3, 4, 5 ORDER BY as_of_date DESC LIMIT 40""", id=p["id"])
    locked_snapshots = 0
    if cutoff and len(snapshots) > 1:  # gratuit : la dernière photo déclarée seulement
        locked_snapshots = len(snapshots) - 1
        snapshots = snapshots[:1]
    return {"total": total, "items": items, "snapshots": snapshots, "locked": locked,
            "locked_snapshots": locked_snapshots, "history_days": None if v.pro else FREE_HISTORY_DAYS}


@app.get("/persons/{slug}/unlisted")
def person_unlisted(slug: str, conn: Connection = Depends(db), v: Viewer = Depends(viewer)):
    p = _person(conn, slug, v)
    rows = fetch_all(conn, """
        SELECT h.asset_description, h.shares::float, h.value::float, h.currency, h.as_of_date, h.source, h.source_url
        FROM holdings h
        WHERE h.person_id = :id AND h.security_id IS NULL
          AND h.as_of_date = (SELECT max(as_of_date) FROM holdings h2 WHERE h2.person_id = :id AND h2.source = h.source)
        ORDER BY h.value DESC NULLS LAST""", id=p["id"])
    return rows if v.pro else rows[:FREE_POSITIONS]


@app.get("/search")
def search(q: str = Query(..., min_length=1, max_length=100), conn: Connection = Depends(db)):
    """Autocomplétion : personnes (nom / organisation) et titres (ticker / nom de société)."""
    persons = fetch_all(conn, f"""
        SELECT p.slug, p.full_name, {PHOTO} AS photo_url, p.country, p.category, p.organization,
               COALESCE(s.total_value_usd, 0)::float AS total_value_usd
        FROM persons p LEFT JOIN person_stats s ON s.person_id = p.id
        WHERE {NAME_MATCH}
        ORDER BY similarity(f_unaccent(lower(p.full_name)), f_unaccent(lower(:q))) DESC LIMIT 8""", q=q.strip())
    securities = fetch_all(conn, f"""
        SELECT s.id, s.ticker, s.market_symbol, s.name, s.sector,
               (SELECT count(*) FROM positions pos WHERE pos.security_id = s.id AND pos.value_usd > 0)::int AS holders
        FROM securities s WHERE s.market_symbol IS NOT NULL AND {SEC_MATCH}
        ORDER BY (upper(s.ticker) = upper(:q)) DESC, holders DESC LIMIT 8""", q=q.strip())
    return {"persons": persons, "securities": securities}


@app.get("/holders")
def holders(
    q: str = Query(..., min_length=1, max_length=100),
    country: Country | None = None,
    conn: Connection = Depends(db),
):
    """Toutes les personnes détenant une action correspondant à q (ex. « alphabet » -> GOOGL + GOOG)."""
    secs = fetch_all(conn, f"""SELECT s.id, s.ticker, s.market_symbol, s.name, s.sector FROM securities s
                               WHERE s.market_symbol IS NOT NULL AND {SEC_MATCH} ORDER BY s.name LIMIT 50""", q=q.strip())
    if not secs:
        return {"securities": [], "holders": []}
    params = {"ids": [s["id"] for s in secs], "country": country}
    cf = "AND p.country = :country" if country else ""
    rows = fetch_all(conn, f"""
        SELECT p.slug, p.full_name, {PHOTO} AS photo_url, p.country, p.category, p.role, p.organization,
               sum(pos.value_usd)::float AS value_usd, sum(pos.shares)::float AS shares,
               (sum(pos.value_usd) / NULLIF(sum(pos.cost_usd), 0) * 100 - 100)::float AS perf_pct,
               max(pos.weight_pct)::float AS weight_pct, max(pos.as_of) AS as_of,
               array_agg(DISTINCT s.ticker) AS tickers
        FROM positions pos JOIN persons p ON p.id = pos.person_id JOIN securities s ON s.id = pos.security_id
        WHERE pos.security_id = ANY(:ids) AND pos.value_usd > 0 {cf}
        GROUP BY p.id ORDER BY value_usd DESC LIMIT 500""", **params)
    return {"securities": secs, "holders": rows}


@app.get("/securities/{symbol}")
def security(symbol: str, conn: Connection = Depends(db), v: Viewer = Depends(viewer)):
    s = fetch_one(conn, """SELECT id, ticker, market_symbol, name, cusip, isin, sector, industry, country, currency
                           FROM securities WHERE upper(market_symbol) = upper(:s)""", s=symbol)
    if not s:
        raise HTTPException(404, "Titre introuvable")
    s["last_price"] = fetch_one(conn, "SELECT date, close::float FROM prices WHERE security_id=:id ORDER BY date DESC LIMIT 1",
                                id=s["id"])
    s["holders"] = fetch_all(conn, f"""
        SELECT p.slug, p.full_name, {PHOTO} AS photo_url, p.country, p.category, p.role, pos.shares::float, pos.value_usd::float,
               pos.perf_pct::float, pos.weight_pct::float, pos.as_of, pos.basis
        FROM positions pos JOIN persons p ON p.id = pos.person_id
        WHERE pos.security_id = :id AND pos.value_usd > 0 ORDER BY pos.value_usd DESC""", id=s["id"])
    s["transactions"] = fetch_all(conn, f"""
        SELECT t.tx_date, t.tx_type, t.amount::float, t.amount_min::float, t.amount_max::float, t.shares::float,
               t.currency, t.source, t.source_url, p.slug, p.full_name, {PHOTO} AS photo_url, p.country,
               {EST_AMOUNT}::float AS amount_est, (SELECT currency FROM securities WHERE id = t.security_id) AS est_currency
        FROM transactions t JOIN persons p ON p.id = t.person_id
        WHERE t.security_id = :id AND (CAST(:cut AS date) IS NULL OR t.tx_date >= :cut)
        ORDER BY t.tx_date DESC LIMIT 100""", id=s["id"], cut=history_cutoff(v))
    s["locked"] = 0 if v.pro else fetch_one(
        conn, "SELECT count(*)::int n FROM transactions WHERE security_id=:id AND tx_date < :cut",
        id=s["id"], cut=history_cutoff(v))["n"]
    s["pea_eligible"] = pea_eligible(s["isin"], s["country"], s["name"]) if v.pro else None
    conv = fetch_one(conn, f"SELECT {CONV_COLS} FROM convergence_scores c WHERE c.security_id = :id", id=s["id"])
    # gratuit : le score n'est pas envoyé (seulement son existence), l'UI affiche une pastille floutée
    s["convergence"] = (conv if v.pro else {"locked": True}) if conv and conv["score"] > 0 else None
    s["prices"] = fetch_all(conn, """SELECT date, close::float FROM prices WHERE security_id=:id
                                     AND date > now() - interval '2 years' ORDER BY date""", id=s["id"])
    return s


@app.get("/transactions/recent")
def recent_transactions(
    conn: Connection = Depends(db),
    country: Country | None = None,
    tx_type: Literal["BUY", "SELL"] | None = Query(None, alias="type"),
    real: bool = False,
    limit: int = Query(25, ge=1, le=100),
    v: Viewer = Depends(viewer),
):
    where = ["t.tx_type IN ('BUY','SELL')"] + ([REAL_BUY] if real else [])
    cut = history_cutoff(v)
    if cut:
        where.append("t.tx_date >= :cut")
    if country:
        where.append("p.country = :country")
    if tx_type:
        where.append("t.tx_type = :t")
    return fetch_all(conn, f"""
        SELECT t.tx_date, t.tx_type, t.amount::float, t.amount_min::float, t.amount_max::float, t.currency,
               {EST_AMOUNT}::float AS amount_est, s.currency AS est_currency, t.open_market, t.is_planned,
               t.source, t.asset_description, s.ticker, s.market_symbol, s.name AS security_name,
               p.slug, p.full_name, {PHOTO} AS photo_url, p.country, p.category, cm.committee_fr, cm.committee_en
        FROM transactions t JOIN persons p ON p.id = t.person_id LEFT JOIN securities s ON s.id = t.security_id
        {COMMITTEE_JOIN}
        WHERE {" AND ".join(where)} ORDER BY t.tx_date DESC, t.id DESC LIMIT :limit""",
        country=country, t=tx_type, limit=limit, cut=cut)


@app.get("/fx")
def fx(conn: Connection = Depends(db)):
    """Derniers taux : 1 unité de devise = rate_usd USD."""
    rows = fetch_all(conn, """SELECT DISTINCT ON (currency) currency, rate_usd::float, date
                              FROM fx_rates ORDER BY currency, date DESC""")
    return {"USD": 1.0, **{r["currency"]: r["rate_usd"] for r in rows},
            "_date": max((r["date"] for r in rows), default=None), "_source": "BCE / ECB"}


# ---------------------------------------------------------------- Pro : export, surperformance, insiders
def _csv_cell(v) -> str:
    """Neutralise l'injection de formules (=, +, -, @) à l'ouverture dans un tableur."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") and not _is_number(s) else s


def _is_number(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


@app.get("/persons/{slug}/export.csv")
def export_csv(slug: str, kind: Literal["positions", "transactions"] = "positions",
               conn: Connection = Depends(db), v: Viewer = Depends(require_pro)):
    p = _person(conn, slug)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    if kind == "positions":
        cols = ["ticker", "name", "sector", "shares", "avg_cost_usd", "price_usd", "value_usd", "unrealized_usd",
                "perf_pct", "weight_pct", "basis", "as_of", "is_floor"]
        rows = _positions(conn, p["id"])
    else:
        cols = ["tx_date", "filed_date", "tx_type", "ticker", "security_name", "asset_description", "shares", "price",
                "amount_min", "amount_max", "amount", "currency", "ownership", "source", "source_url"]
        rows = fetch_all(conn, """
            SELECT t.tx_date, t.filed_date, t.tx_type, s.ticker, s.name AS security_name, t.asset_description,
                   t.shares::float, t.price::float, t.amount_min::float, t.amount_max::float, t.amount::float,
                   t.currency, t.ownership, t.source, t.source_url
            FROM transactions t LEFT JOIN securities s ON s.id = t.security_id
            WHERE t.person_id = :id ORDER BY t.tx_date DESC, t.id DESC""", id=p["id"])
    w.writerow(cols)
    for r in rows:
        w.writerow([_csv_cell(r.get(c)) for c in cols])
    return Response(content="﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="fortuna-{p["slug"]}-{kind}.csv"'})


@app.get("/digest/issues")
def digest_issues(conn: Connection = Depends(db), limit: int = Query(8, ge=1, le=52)):
    """Archive publique du « Récap des Insiders » : semaines publiées, la plus récente d'abord."""
    return fetch_all(conn, """SELECT week, jsonb_array_length(data->'top') AS n_top
                              FROM digest_issues ORDER BY week DESC LIMIT :l""", l=limit)


@app.get("/digest/latest")
def digest_latest(week: date | None = None, conn: Connection = Depends(db)):
    """Un numéro du récap (le dernier par défaut) : données du gabarit, identiques à l'e-mail envoyé."""
    row = fetch_one(conn, """SELECT week, data, image IS NOT NULL AS has_image, n_sent, created_at FROM digest_issues
                             WHERE (CAST(:w AS date) IS NULL OR week = :w) ORDER BY week DESC LIMIT 1""", w=week)
    if not row:
        raise HTTPException(404, "Aucun numéro publié")
    return {**row["data"], "has_image": row["has_image"], "published_at": row["created_at"],
            "card_url": f"/api/digest/{row['week']}/card.png" if row["has_image"] else None}


@app.get("/digest/{week}/card.png")
def digest_card(week: date, conn: Connection = Depends(db)):
    row = fetch_one(conn, "SELECT image FROM digest_issues WHERE week = :w", w=week)
    if not row or not row["image"]:
        raise HTTPException(404, "Pas de carte")
    return Response(bytes(row["image"]), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


BULK_MAX_ROWS = 500_000


@app.get("/export/bulk.csv")
def export_bulk(kind: Literal["persons", "positions", "transactions"] = "transactions",
                since: date | None = Query(None, description="opérations à partir de cette date (transactions)"),
                country: Country | None = None, conn: Connection = Depends(db), v: Viewer = Depends(require_business)):
    """Export massif (Business) : toutes les personnes, positions ou opérations, une ligne par enregistrement."""
    where, params = ["TRUE"], {"lim": BULK_MAX_ROWS}
    if country:
        where.append("p.country = :country")
        params["country"] = country
    if kind == "persons":
        cols = ["slug", "full_name", "category", "country", "role", "organization", "party", "profile_kind",
                "total_value_usd", "perf_1y", "perf_3y", "perf_5y", "n_buys", "n_sells", "buy_volume_usd",
                "sell_volume_usd", "last_activity"]
        sql = f"""SELECT p.slug, p.full_name, p.category, p.country, p.role, p.organization, p.party, s.profile_kind,
                         s.total_value_usd::float, s.perf_1y::float, s.perf_3y::float, s.perf_5y::float, s.n_buys,
                         s.n_sells, s.buy_volume_usd::float, s.sell_volume_usd::float, s.last_activity
                  FROM persons p LEFT JOIN person_stats s ON s.person_id = p.id
                  WHERE {" AND ".join(where)} ORDER BY p.slug LIMIT :lim"""
    elif kind == "positions":
        cols = ["person_slug", "ticker", "market_symbol", "isin", "name", "sector", "shares", "avg_cost_usd",
                "price_usd", "value_usd", "weight_pct", "basis", "as_of", "is_floor"]
        sql = f"""SELECT p.slug AS person_slug, sc.ticker, sc.market_symbol, sc.isin, sc.name, sc.sector,
                         pos.shares::float, pos.avg_cost_usd::float, pos.price_usd::float, pos.value_usd::float,
                         pos.weight_pct::float, pos.basis, pos.as_of, pos.is_floor
                  FROM positions pos JOIN persons p ON p.id = pos.person_id JOIN securities sc ON sc.id = pos.security_id
                  WHERE pos.value_usd > 0 AND {" AND ".join(where)}
                  ORDER BY p.slug, pos.value_usd DESC LIMIT :lim"""
    else:
        if since:
            where.append("t.tx_date >= :since")
            params["since"] = since
        cols = ["person_slug", "tx_date", "filed_date", "tx_type", "open_market", "is_planned", "ticker", "isin",
                "security_name", "asset_description", "shares", "price", "amount_min", "amount_max", "amount",
                "currency", "source", "source_url"]
        sql = f"""SELECT p.slug AS person_slug, t.tx_date, t.filed_date, t.tx_type, t.open_market, t.is_planned,
                         sc.ticker, sc.isin, sc.name AS security_name, t.asset_description, t.shares::float,
                         t.price::float, t.amount_min::float, t.amount_max::float, t.amount::float, t.currency,
                         t.source, t.source_url
                  FROM transactions t JOIN persons p ON p.id = t.person_id LEFT JOIN securities sc ON sc.id = t.security_id
                  WHERE {" AND ".join(where)} ORDER BY t.tx_date DESC, t.id DESC LIMIT :lim"""
    rows = fetch_all(conn, sql, **params)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(cols)
    for r in rows:
        w.writerow([_csv_cell(r.get(c)) for c in cols])
    return Response(content="\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="fortuna-{kind}.csv"',
                             "X-Rows": str(len(rows))})


BENCHMARKS = {"^GSPC": "S&P 500", "^FCHI": "CAC 40", "^GDAXI": "DAX", "^FTSE": "FTSE 100", "^IBEX": "IBEX 35",
              "^GSPTSE": "S&P/TSX", "FTSEMIB.MI": "FTSE MIB"}
DEFAULT_BENCH = {"US": "^GSPC", "FR": "^FCHI", "DE": "^GDAXI", "GB": "^FTSE", "ES": "^IBEX", "CA": "^GSPTSE",
                 "IT": "FTSEMIB.MI"}
PERIODS = {"1y": 365, "3y": 3 * 365, "5y": 5 * 365}


# ETF répliquant chaque indice : secours si l'indice lui-même n'a pas (encore) de cours
BENCHMARK_ETFS = {"^GSPC": ("SPY", "VOO", "IVV"), "^FCHI": ("CAC.PA", "C40.PA"), "^GDAXI": ("EXS1.DE",),
                  "^FTSE": ("ISF.L",), "^IBEX": ("LYXIB.MC",), "^GSPTSE": ("XIU.TO",), "FTSEMIB.MI": ("IMIB.MI",)}


ACQUIRE = ("BUY", "GRANT", "EXERCISE")
DISPOSE = ("SELL", "GIFT")


def _replay_events(conn: Connection, pid: int, fx: dict[str, float]) -> tuple[list[Event], list[Event]]:
    """Déclarations d'une personne en événements de rejeu : (théoriques, atteignables).
    Théorique = date de l'opération / date d'arrêté de la photo ; atteignable = date de publication (`filed_date`).
    Quantités ramenées à la base actuelle (splits) ; sans quantité : montant déclaré ÷ cours du jour."""
    usd = lambda cur: fx.get(cur, 1.0 if cur == "USD" else 0.0)  # noqa: E731
    split = """COALESCE((SELECT exp(sum(ln(sp.ratio))) FROM splits sp
                         WHERE sp.security_id = {t}.security_id AND sp.date > {d} AND sp.ratio > 0), 1)::float"""
    px = """(SELECT pr.close FROM prices pr WHERE pr.security_id = {t}.security_id
             ORDER BY pr.date <= {d} DESC, abs(pr.date - {d}) LIMIT 1)::float"""
    theo: list[Event] = []
    late: list[Event] = []
    for r in fetch_all(conn, f"""
        SELECT t.security_id, t.tx_date, COALESCE(t.filed_date, t.tx_date) AS filed, t.tx_type, t.source,
               t.shares::float AS shares, t.amount::float AS amount, t.currency, s.currency AS sec_currency,
               t.shares_after::float AS shares_after, t.ownership, t.raw->>'nature' AS nature,
               (t.raw->>'acquired')::boolean AS acquired, {split.format(t="t", d="t.tx_date")} AS f,
               CASE WHEN t.shares IS NULL THEN {px.format(t="t", d="t.tx_date")} END AS px
        FROM transactions t JOIN securities s ON s.id = t.security_id
        WHERE t.person_id = :p ORDER BY t.tx_date, t.id""", p=pid):
        sign = 1 if r["tx_type"] in ACQUIRE else -1 if r["tx_type"] in DISPOSE else \
            {True: 1, False: -1}.get(r["acquired"], 0)
        if r["shares"]:
            q = r["shares"] * r["f"]
        elif r["amount"] and r["px"] and usd(r["sec_currency"]):
            q = r["amount"] * usd(r["currency"]) / (r["px"] * usd(r["sec_currency"]))
        else:
            q = 0.0
        key = "tx"
        if r["source"] == "sec_form4":
            key = "f4:" + (r["ownership"] or "").strip().upper() + "|" + " ".join((r["nature"] or "").lower().split())
        if r["shares_after"] is not None:
            kind, qty = "set", r["shares_after"] * r["f"]
        elif sign and q:
            kind, qty = "delta", sign * q
        else:
            continue
        theo.append(Event(r["tx_date"], kind, key, r["security_id"], qty))
        late.append(Event(r["filed"], kind, key, r["security_id"], qty))
    snaps: dict[tuple[str, date], dict] = {}
    for r in fetch_all(conn, f"""
        SELECT h.source, h.as_of_date, h.filed_date, h.security_id, h.shares::float AS shares, h.value::float AS value,
               h.currency, s.currency AS sec_currency, {split.format(t="h", d="h.as_of_date")} AS f,
               CASE WHEN h.shares IS NULL THEN {px.format(t="h", d="h.as_of_date")} END AS px
        FROM holdings h LEFT JOIN securities s ON s.id = h.security_id
        WHERE h.person_id = :p AND NOT COALESCE((h.raw->>'min_value')::boolean, FALSE)""", p=pid):
        snap = snaps.setdefault((r["source"], r["as_of_date"]), {"filed": r["filed_date"], "book": {}})
        snap["filed"] = max(filter(None, (snap["filed"], r["filed_date"])), default=None)
        if r["security_id"] is None:
            continue
        if r["shares"]:
            q = r["shares"] * r["f"]
        elif r["value"] and r["px"] and usd(r["sec_currency"]):
            q = r["value"] * usd(r["currency"]) / (r["px"] * usd(r["sec_currency"]))  # prix implicite (HATVP)
        else:
            continue
        snap["book"][r["security_id"]] = snap["book"].get(r["security_id"], 0.0) + q
    for (source, as_of), snap in snaps.items():
        theo.append(Event(as_of, "snapshot", "snap:" + source, book=snap["book"]))
        late.append(Event(snap["filed"] or as_of, "snapshot", "snap:" + source, book=snap["book"]))
    return theo, late


def _benchmark_points(conn: Connection, bench: str, start: date) -> tuple[list[tuple[date, float]], str | None]:
    bpts = [(r["date"], r["close"]) for r in fetch_all(conn, """
        SELECT date, close::float FROM benchmark_prices WHERE symbol=:s AND date >= :d ORDER BY date""", s=bench, d=start)]
    if len(bpts) >= 2:
        return bpts, "index"
    # indice pas encore chargé (ou fournisseur bloqué) : ETF qui le réplique, s'il a des cours dans la base
    for etf in BENCHMARK_ETFS.get(bench, ()):
        rows = fetch_all(conn, """SELECT pr.date, pr.close::float AS close FROM prices pr
                                  JOIN securities s ON s.id = pr.security_id
                                  WHERE s.market_symbol = :m AND pr.date >= :d ORDER BY pr.date""", m=etf, d=start)
        if len(rows) >= 2:
            return [(r["date"], r["close"]) for r in rows], f"etf:{etf}"
    return [], None


@app.get("/persons/{slug}/performance")
def performance(slug: str, period: Literal["1y", "3y", "5y"] = "1y", benchmark: str | None = Query(None, max_length=12),
                conn: Connection = Depends(db), v: Viewer = Depends(viewer)):
    """Courbe de performance des déclarations rejouées (fortuna_common/replay.py), base 100.

    `portfolio` = théorique (opérations exécutées le jour où elles ont eu lieu), `delayed` = atteignable (exécutées
    le jour de leur publication légale), `benchmark` = indice recalé sur le même point de départ.
    Gratuit : rendement brut sur 1 an seulement, sans indice ni mode ajusté au délai (le reste n'est jamais envoyé)."""
    if not v.pro and period != "1y":
        raise HTTPException(402, {"code": "pro_required", "message": "Courbes 3 et 5 ans réservées au plan Pro"})
    p = _person(conn, slug, v)
    start = date.today() - timedelta(days=PERIODS[period])
    fx = {r["currency"]: r["rate_usd"] for r in fetch_all(conn, """
        SELECT DISTINCT ON (currency) currency, rate_usd::float AS rate_usd FROM fx_rates ORDER BY currency, date DESC""")}
    fx["USD"] = 1.0
    theo_ev, late_ev = _replay_events(conn, p["id"], fx)
    sids = sorted({e.security_id for e in theo_ev if e.security_id} | {s for e in theo_ev for s in e.book})
    rows = fetch_all(conn, """SELECT pr.security_id, pr.date, (pr.close * COALESCE(f.rate_usd, 1))::float AS close
                              FROM prices pr JOIN securities s ON s.id = pr.security_id
                              LEFT JOIN LATERAL (SELECT rate_usd FROM fx_rates WHERE currency = s.currency
                                                 ORDER BY date DESC LIMIT 1) f ON s.currency <> 'USD'
                              WHERE pr.security_id = ANY(:ids) AND pr.date >= :d ORDER BY pr.security_id, pr.date""",
                     ids=sids or [0], d=start - timedelta(days=15))
    series: dict[int, list[tuple[date, float]]] = {}
    for r in rows:
        series.setdefault(r["security_id"], []).append((r["date"], r["close"]))
    # indice : sert aussi d'axe des séances pour le gratuit, mais ses valeurs ne sont envoyées qu'au Pro
    bench = (benchmark if v.pro and benchmark in BENCHMARKS else None) or DEFAULT_BENCH.get(p["country"], "^GSPC")
    bpts, bench_source = _benchmark_points(conn, bench, start)
    # axe quotidien : séances de l'indice et des titres (cours reportés les jours fériés d'une place) ;
    # échantillonné à la semaine en sortie au-delà d'un an
    axis = sorted({d for d, _ in bpts or []} | {d for pts in series.values() for d, _ in pts if d >= start})
    aligned_px = {sid: aligned(axis, pts) for sid, pts in series.items()}
    theo, started = replay_index(axis, aligned_px, theo_ev)
    late, _ = replay_index(axis, aligned_px, late_ev, cash_from=started) if v.pro else ([], None)
    bvals: list[float | None] = []
    if v.pro and bpts and started:
        b = aligned(axis, bpts)
        # recalé sur le départ du portefeuille, ou sur son premier cours si l'indice commence plus tard
        base = next((x for d, x in zip(axis, b) if d >= started and x), None)
        bvals = [None if d < started or x is None or not base else x / base * 100 for d, x in zip(axis, b)]
    keep = range(len(axis)) if period == "1y" else [i for i in range(len(axis)) if i % 5 == 0 or i == len(axis) - 1]
    r2 = lambda x: None if x is None else round(x, 2)  # noqa: E731
    points = [{"date": axis[i], "portfolio": r2(theo[i]), "delayed": r2(late[i]) if late else None,
               "benchmark": r2(bvals[i]) if bvals else None} for i in keep]
    pr, lr, br = total_return(theo), total_return(late) if late else None, total_return(bvals)
    # couverture : part du portefeuille actuel dont les cours couvrent la période
    pos = _positions(conn, p["id"])
    weights = {r["security_id"]: r["value_usd"] for r in pos if r["value_usd"] and not r["is_floor"]}
    covered = sum(w for sid, w in weights.items() if series.get(sid) and series[sid][0][0] <= start + timedelta(days=10))
    out = {"period": period, "points": points, "started": started, "portfolio_return_pct": pr,
           "coverage_pct": covered / sum(weights.values()) * 100 if weights else 0.0,
           "method": "replay", "locked": not v.pro}
    if v.pro:
        out |= {"benchmark": bench, "benchmark_label": BENCHMARKS[bench], "benchmarks": BENCHMARKS,
                "benchmark_return_pct": br, "excess_pct": None if pr is None or br is None else pr - br,
                "benchmark_source": bench_source, "delayed_return_pct": lr,
                "delay_gap_pts": None if pr is None or lr is None else lr - pr,
                "delayed_excess_pct": None if lr is None or br is None else lr - br,
                "median_delay_days": _median_delay(conn, p["id"])}
    return out


def _median_delay(conn: Connection, pid: int) -> int | None:
    """Délai médian de publication (jours entre l'opération et son dépôt, ou entre l'arrêté et le dépôt d'une photo)."""
    row = fetch_one(conn, """
        SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY lag)::float AS m FROM (
            SELECT filed_date - tx_date AS lag FROM transactions WHERE person_id = :p AND filed_date IS NOT NULL
            UNION ALL
            SELECT DISTINCT ON (source, as_of_date) filed_date - as_of_date FROM holdings
            WHERE person_id = :p AND filed_date IS NOT NULL) x WHERE lag >= 0""", p=pid)
    return None if not row or row["m"] is None else round(row["m"])


# ---------------------------------------------------------------- Pro : simulateur Copy-Portfolio
class HeldIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)
    shares: float = Field(ge=0, le=1e9)


class CopyIn(BaseModel):
    person: str | None = Field(None, max_length=120)
    basket: str | None = Field(None, max_length=30)
    capital: float = Field(10000, ge=0, le=1e9)
    currency: Literal["USD", "EUR", "CAD", "GBP", "CHF"] = "EUR"
    holdings: list[HeldIn] = Field(default_factory=list, max_length=200)
    max_lines: int = Field(20, ge=1, le=50)


# paniers prédéfinis : (type, sources) — libellés traduits côté interface (copy.basket.<id>)
BASKETS = {
    "us-senate": ("politicians", ("us_senate",)),
    "us-house": ("politicians", ("us_house",)),
    "us-insiders": ("insiders", ("sec_form4",)),
    "eu-insiders": ("insiders", ("de_bafin", "es_cnmv", "fr_amf")),
    "fr-cac40": ("cac40", ("fr_amf",)),       # dirigeants du CAC 40 (AMF), composition indicative
    "convergence": ("convergence", ()),
}
BASKET_DAYS = 90


def _basket(conn: Connection, basket: str) -> tuple[dict[int, float], list[dict]]:
    """Pondérations (security_id → poids) d'un panier, et personnes retenues (paniers d'élus)."""
    kind, sources = BASKETS[basket]
    if kind == "politicians":
        # les 5 élus de la source dont le portefeuille reconstitué pèse le plus, positions additionnées
        people = fetch_all(conn, """
            SELECT p.id, p.slug, p.full_name FROM persons p JOIN person_stats st ON st.person_id = p.id
            WHERE p.category = 'politician' AND st.total_value_usd > 0
              AND EXISTS (SELECT 1 FROM transactions t WHERE t.person_id = p.id AND t.source = ANY(:src))
            ORDER BY st.total_value_usd DESC LIMIT 5""", src=list(sources))
        rows = fetch_all(conn, """SELECT security_id, sum(value_usd)::float AS w FROM positions
                                  WHERE person_id = ANY(:ids) AND value_usd > 0 GROUP BY 1""",
                         ids=[p["id"] for p in people] or [0])
        return {r["security_id"]: r["w"] for r in rows}, [{"slug": p["slug"], "name": p["full_name"]} for p in people]
    if kind in ("insiders", "cac40"):
        # achats réels de dirigeants sur 90 jours, nets des ventes au marché ; 30 plus gros titres
        rows = fetch_all(conn, f"""
            SELECT t.security_id, max(t.raw->>'issuer') AS issuer, max(s.name) AS name,
                   (COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'BUY'), 0)
                    - COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'SELL'), 0))::float AS w
            FROM transactions t JOIN securities s ON s.id = t.security_id
            WHERE t.source = ANY(:src) AND t.open_market AND t.tx_type IN ('BUY', 'SELL') AND t.tx_date >= :since
            GROUP BY 1 HAVING bool_or(t.tx_type = 'BUY') ORDER BY w DESC LIMIT 200""",
                         src=list(sources), since=date.today() - timedelta(days=BASKET_DAYS))
        if kind == "cac40":
            rows = [r for r in rows if (c := fr_index(r["issuer"]) or fr_index(r["name"])) and c[1] == "cac40"]
        return {r["security_id"]: r["w"] for r in rows[:30] if r["w"] and r["w"] > 0}, []
    rows = fetch_all(conn, """SELECT security_id, score::float AS w FROM convergence_scores
                              WHERE score >= 5 AND NOT cancelled ORDER BY score DESC, buy_usd DESC LIMIT 30""")
    return {r["security_id"]: r["w"] for r in rows}, []


def _quotes(conn: Connection, ids: list[int] | None = None, symbols: list[str] | None = None) -> list[dict]:
    """Dernier cours de titres (par id ou par symbole de marché / ticker) et sa date."""
    return fetch_all(conn, """
        SELECT s.id, COALESCE(s.market_symbol, s.ticker) AS symbol, s.ticker, s.name, s.currency, s.isin, s.country,
               pr.close::float AS close, pr.date AS price_date
        FROM securities s
        LEFT JOIN LATERAL (SELECT close, date FROM prices WHERE security_id = s.id ORDER BY date DESC LIMIT 1) pr ON TRUE
        WHERE s.id = ANY(:ids) OR upper(s.market_symbol) = ANY(:sy) OR upper(s.ticker) = ANY(:sy)""",
                     ids=ids or [0], sy=[x.upper() for x in symbols or []] or [""])


@app.get("/copy/baskets")
def copy_baskets(conn: Connection = Depends(db), v: Viewer = Depends(require_pro)):
    """Paniers prédéfinis du simulateur : nombre de lignes et élus retenus."""
    out = []
    for bid in BASKETS:
        w, people = _basket(conn, bid)
        out.append({"id": bid, "n_lines": len(w), "persons": people, "days": BASKET_DAYS})
    return out


@app.post("/copy/simulate")
def copy_simulate(body: CopyIn, conn: Connection = Depends(db), v: Viewer = Depends(require_pro)):
    """Réplique le portefeuille d'une personnalité ou d'un panier avec un capital virtuel : actions entières, ordres
    (achats et ventes depuis la détention déclarée), reliquat. Sans état : rien n'est enregistré."""
    people: list[dict] = []
    if body.person:
        p = _person(conn, body.person)
        weights = {r["security_id"]: r["value_usd"] for r in _positions(conn, p["id"])}
        source = {"person": p["slug"], "name": p["full_name"]}
    elif body.basket in BASKETS:
        weights, people = _basket(conn, body.basket)
        source = {"basket": body.basket}
    else:
        raise HTTPException(422, "person ou basket requis")
    fx = {r["currency"]: r["rate_usd"] for r in fetch_all(conn, """
        SELECT DISTINCT ON (currency) currency, rate_usd::float AS rate_usd FROM fx_rates ORDER BY currency, date DESC""")}
    fx["USD"] = 1.0
    if body.currency not in fx:
        raise HTTPException(409, {"code": "fx_missing", "message": f"Taux de change {body.currency} pas encore chargé"})
    conv = lambda close, cur: None if close is None or cur not in fx else close * fx[cur] / fx[body.currency]  # noqa: E731
    quotes = {q["id"]: q for q in _quotes(conn, ids=list(weights))}
    targets = [Target(q["symbol"], q["name"], weights[sid], conv(q["close"], q["currency"]))
               for sid, q in quotes.items() if q["symbol"]]
    held = {h.symbol.upper(): h.shares for h in body.holdings}
    known = {q["symbol"].upper(): q for q in _quotes(conn, symbols=list(held)) if q["symbol"]}
    target_syms = {t.symbol.upper(): t.symbol for t in targets}
    holdings = {target_syms.get(k, known[k]["symbol"] if k in known else k): v for k, v in held.items()}
    held_prices = {known[k]["symbol"]: conv(known[k]["close"], known[k]["currency"]) for k in held if k in known}
    res = allocate(targets, body.capital, holdings, {k: x for k, x in held_prices.items() if x}, body.max_lines)
    meta = {q["symbol"]: q for q in quotes.values()} | {q["symbol"]: q for q in known.values()}
    for line in res["lines"]:
        q = meta.get(line["symbol"]) or {}
        line |= {"ticker": q.get("ticker"), "name": q.get("name") or line["name"], "price_date": q.get("price_date"),
                 "pea_eligible": pea_eligible(q.get("isin"), q.get("country"), q.get("name")) if q else None}
    return res | {"currency": body.currency, "source": source, "persons": people,
                  "orders_text": orders_text(res["lines"])}


INSIDER_SOURCES = ("sec_form4", "de_bafin", "es_cnmv", "fr_amf")
CONV_COLS = """c.score::float AS score, c.n_politicians, c.n_insiders, c.n_other_insiders, c.n_funds,
    c.buy_usd::float AS buy_usd, c.first_buy, c.last_buy, c.buyers, c.window_start, c.window_end,
    CASE WHEN c.score >= 7 THEN 'high' WHEN c.score >= 5 THEN 'medium' WHEN c.score >= 3 THEN 'low' END AS level"""


@app.get("/convergence")
def convergence(min_score: float = Query(3, ge=0, le=100), country: Country | None = None,
                limit: int = Query(30, ge=1, le=100), conn: Connection = Depends(db), v: Viewer = Depends(require_pro)):
    """Titres achetés par plusieurs familles d'acteurs (élus, dirigeants, fonds) sur 30 jours, du plus fort score au
    plus faible (market/convergence.py)."""
    rows = fetch_all(conn, f"""
        SELECT s.ticker, s.market_symbol, s.name, COALESCE(s.sector, 'Non classé') AS sector, s.country, {CONV_COLS}
        FROM convergence_scores c JOIN securities s ON s.id = c.security_id
        WHERE c.score >= :m AND NOT c.cancelled AND (CAST(:country AS text) IS NULL OR s.country = :country)
        ORDER BY c.score DESC, c.buy_usd DESC LIMIT :l""", m=min_score, country=country, l=limit)
    return {"items": rows, "min_score": min_score}


@app.get("/insiders")
def insiders(days: int = Query(90, ge=7, le=365), country: Country | None = None, min_insiders: int = Query(2, ge=2, le=10),
             real: bool = Query(True, description="marché libre seulement : hors attributions, exercices, souscriptions "
                                                  "et ventes programmées (10b5-1)"),
             conn: Connection = Depends(db), v: Viewer = Depends(require_pro)):
    """Vue « Insiders » : achats/ventes récents des dirigeants (Form 4, BaFin, CNMV, AMF) par secteur, et
    consensus d'achat = titres achetés par au moins `min_insiders` dirigeants distincts, sans vente nette.
    Par défaut, seules les opérations au marché libre comptent (`real`)."""
    params = {"src": list(INSIDER_SOURCES), "since": date.today() - timedelta(days=days), "country": country,
              "k": min_insiders}
    cf = ("AND p.country = :country" if country else "") + (" AND t.open_market" if real else "")
    base = f"""FROM transactions t JOIN persons p ON p.id = t.person_id JOIN securities s ON s.id = t.security_id
               WHERE t.source = ANY(:src) AND t.tx_type IN ('BUY', 'SELL') AND t.tx_date >= :since {cf}"""
    sectors = fetch_all(conn, f"""
        SELECT COALESCE(s.sector, 'Non classé') AS sector,
               count(*) FILTER (WHERE t.tx_type = 'BUY')::int AS n_buys,
               count(*) FILTER (WHERE t.tx_type = 'SELL')::int AS n_sells,
               count(DISTINCT t.person_id) FILTER (WHERE t.tx_type = 'BUY')::int AS n_buyers,
               COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'BUY'), 0)::float AS buy_usd,
               COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'SELL'), 0)::float AS sell_usd
        {base} GROUP BY 1 ORDER BY buy_usd DESC""", **params)
    consensus = fetch_all(conn, f"""
        SELECT s.ticker, s.market_symbol, s.name, COALESCE(s.sector, 'Non classé') AS sector, s.country,
               count(DISTINCT t.person_id) FILTER (WHERE t.tx_type = 'BUY')::int AS n_buyers,
               count(DISTINCT t.person_id) FILTER (WHERE t.tx_type = 'SELL')::int AS n_sellers,
               COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'BUY'), 0)::float AS buy_usd,
               COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'SELL'), 0)::float AS sell_usd,
               max(t.tx_date) FILTER (WHERE t.tx_type = 'BUY') AS last_buy,
               (array_agg(DISTINCT p.full_name) FILTER (WHERE t.tx_type = 'BUY'))[1:6] AS buyers
        {base} GROUP BY s.id
        HAVING count(DISTINCT t.person_id) FILTER (WHERE t.tx_type = 'BUY') >= :k
           AND COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'BUY'), 0)
               > COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'SELL'), 0)
        ORDER BY n_buyers DESC, buy_usd DESC LIMIT 50""", **params)
    recent = fetch_all(conn, f"""
        SELECT t.tx_date, t.tx_type, {TX_USD}::float AS amount_usd, s.ticker, s.market_symbol, s.name,
               COALESCE(s.sector, 'Non classé') AS sector, p.slug, p.full_name, {PHOTO} AS photo_url, p.country,
               p.role, p.organization
        {base} AND t.tx_type = 'BUY' ORDER BY t.tx_date DESC, t.id DESC LIMIT 40""", **params)
    return {"days": days, "min_insiders": min_insiders, "real": real, "sectors": sectors, "consensus": consensus,
            "recent": recent}


@app.get("/insiders/radar")
def insiders_radar(index: Literal["cac40", "sbf120"] = "cac40", days: int = Query(90, ge=7, le=365),
                   real: bool = Query(True, description="marché libre seulement : hors attributions, souscriptions, "
                                                        "exercices et opérations hors plateforme"),
                   conn: Connection = Depends(db), v: Viewer = Depends(require_pro)):
    """Radar des dirigeants français (déclarations AMF) sur le CAC 40 ou le SBF 120 : achats / ventes des dirigeants et
    de leurs holdings familiales (`linked` = personne morale ou proche liée), agrégés par émetteur. Composition des
    indices indicative (`fortuna_common/fr_indices.yaml`). Montants en USD (convertis par l'interface)."""
    rows = fetch_all(conn, f"""
        SELECT t.tx_date, t.filed_date, t.tx_type, {TX_USD}::float AS amount_usd, t.shares::float AS shares,
               t.price::float AS price, t.currency, t.open_market, t.raw->>'issuer' AS issuer,
               t.raw->>'linked' AS linked, t.raw->>'venue' AS venue,
               COALESCE(t.raw->>'off_market', 'false') = 'true' AS off_market,
               s.ticker, s.market_symbol, s.name AS security_name, COALESCE(s.sector, 'Non classé') AS sector,
               p.slug, p.full_name, p.role, p.organization, p.is_entity, {PHOTO} AS photo_url
        FROM transactions t JOIN persons p ON p.id = t.person_id LEFT JOIN securities s ON s.id = t.security_id
        WHERE t.source = 'fr_amf' AND t.tx_type IN ('BUY', 'SELL') AND t.tx_date >= :since
              {"AND t.open_market" if real else ""}
        ORDER BY t.tx_date DESC, t.id DESC""", since=date.today() - timedelta(days=days))
    issuers: dict[str, dict] = {}
    recent, all_buyers = [], set()
    for r in rows:
        c = fr_index(r["issuer"]) or fr_index(r["organization"]) or fr_index(r["security_name"])
        if not c or (index == "cac40" and c[1] != "cac40"):
            continue
        r["company"], r["index"] = c
        r["via_holding"] = bool(r["linked"])
        g = issuers.setdefault(c[0], {"company": c[0], "index": c[1], "ticker": r["ticker"], "market_symbol": r["market_symbol"],
                                      "sector": r["sector"], "buyers": set(), "sellers": set(), "n_buys": 0, "n_sells": 0,
                                      "buy_usd": 0.0, "sell_usd": 0.0, "holding_buy_usd": 0.0, "last_buy": None})
        g["ticker"] = g["ticker"] or r["ticker"]
        g["market_symbol"] = g["market_symbol"] or r["market_symbol"]
        usd = r["amount_usd"] or 0.0
        if r["tx_type"] == "BUY":
            g["n_buys"] += 1
            g["buy_usd"] += usd
            g["buyers"].add(r["full_name"])
            all_buyers.add(r["slug"])
            g["holding_buy_usd"] += usd if r["linked"] else 0.0
            g["last_buy"] = max(filter(None, [g["last_buy"], r["tx_date"]]))
            if len(recent) < 60:
                recent.append(r)
        else:
            g["n_sells"] += 1
            g["sell_usd"] += usd
            g["sellers"].add(r["full_name"])
    table = []
    for g in issuers.values():
        g["n_buyers"], g["n_sellers"] = len(g["buyers"]), len(g["sellers"])
        g["buyers"] = sorted(g["buyers"])[:5]
        del g["sellers"]
        g["net_usd"] = g["buy_usd"] - g["sell_usd"]
        g["consensus"] = g["n_buyers"] >= 2 and g["net_usd"] > 0
        table.append(g)
    table.sort(key=lambda g: (-g["net_usd"], g["company"]))
    kpi = {"n_issuers": len(table), "n_buyers": len(all_buyers),
           "buy_usd": sum(g["buy_usd"] for g in table), "sell_usd": sum(g["sell_usd"] for g in table),
           "holding_buy_usd": sum(g["holding_buy_usd"] for g in table),
           "n_consensus": sum(1 for g in table if g["consensus"])}
    return {"index": index, "days": days, "real": real, "members": len(fr_members(index)), "kpi": kpi,
            "issuers": table, "recent": recent}
