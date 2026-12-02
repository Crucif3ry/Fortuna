"""API publique en lecture : personnes, portefeuilles, transactions, recherche par nom ou par action."""
from __future__ import annotations

from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from sqlalchemy.engine import Connection

from fortuna_common.db import fetch_all, fetch_one, get_engine
from fortuna_common.logs import setup_logging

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

# montant d'une opération en USD (fourchette -> milieu, devise -> taux du jour ou dernier connu)
TX_USD = """(COALESCE(t.amount, t.shares * t.price) * CASE WHEN t.currency = 'USD' THEN 1 ELSE
    (SELECT f.rate_usd FROM fx_rates f WHERE f.currency = t.currency AND f.date <= t.tx_date
     ORDER BY f.date DESC LIMIT 1) END)"""


def db():
    with get_engine().connect() as conn:
        yield conn


PHOTO = """(CASE WHEN EXISTS (SELECT 1 FROM person_photos ph WHERE ph.person_id = p.id)
              THEN '/api/persons/' || p.slug || '/photo' END)"""
PERSON_COLS = """p.id, p.slug, p.full_name, p.category, p.country, p.role, p.organization, p.party,
    (CASE WHEN EXISTS (SELECT 1 FROM person_photos ph WHERE ph.person_id = p.id)
          THEN '/api/persons/' || p.slug || '/photo' END) AS photo_url,
    COALESCE(s.total_value_usd, 0)::float AS total_value_usd, COALESCE(s.total_cost_usd, 0)::float AS total_cost_usd,
    COALESCE(s.unrealized_usd, 0)::float AS unrealized_usd, COALESCE(s.realized_usd, 0)::float AS realized_usd,
    s.perf_pct::float AS perf_pct, COALESCE(s.n_positions, 0) AS n_positions,
    COALESCE(s.n_transactions, 0) AS n_transactions, s.last_activity, s.top_sector,
    COALESCE(s.unlisted_value_usd, 0)::float AS unlisted_value_usd, p.is_entity, p.photo_source,
    COALESCE(s.n_buys, 0) AS n_buys, COALESCE(s.n_sells, 0) AS n_sells,
    COALESCE(s.buy_volume_usd, 0)::float AS buy_volume_usd, COALESCE(s.sell_volume_usd, 0)::float AS sell_volume_usd,
    s.first_activity, COALESCE(s.n_declared_holdings, 0) AS n_declared_holdings,
    COALESCE(s.profile_kind, 'empty') AS profile_kind, COALESCE(s.has_floor_values, FALSE) AS has_floor_values"""

NAME_MATCH = """(f_unaccent(lower(p.full_name)) LIKE '%' || f_unaccent(lower(:q)) || '%'
                 OR f_unaccent(lower(p.full_name)) % f_unaccent(lower(:q))
                 OR f_unaccent(lower(COALESCE(p.organization, ''))) LIKE '%' || f_unaccent(lower(:q)) || '%')"""

SEC_MATCH = """(upper(s.ticker) = upper(:q) OR upper(s.market_symbol) = upper(:q)
                OR f_unaccent(lower(s.name)) LIKE '%' || f_unaccent(lower(:q)) || '%')"""


def _person(conn: Connection, slug: str) -> dict:
    p = fetch_one(conn, f"SELECT {PERSON_COLS} FROM persons p LEFT JOIN person_stats s ON s.person_id=p.id "
                        "WHERE p.slug=:slug", slug=slug)
    if not p:
        raise HTTPException(404, "Personne introuvable")
    return p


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
    sort: Literal["value", "perf", "activity", "name", "volume"] = "value",
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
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
                      **{k: v for k, v in params.items() if k not in ("limit", "offset")})["n"]
    return {"total": total, "items": rows}


@app.get("/persons/{slug}")
def get_person(slug: str, conn: Connection = Depends(db)):
    p = _person(conn, slug)
    srcs = fetch_all(conn, """SELECT source, count(*)::int AS n, max(d) AS last FROM (
                                SELECT source, tx_date AS d FROM transactions WHERE person_id=:id
                                UNION ALL SELECT source, as_of_date FROM holdings WHERE person_id=:id) x
                              GROUP BY source ORDER BY source""", id=p["id"])
    for s in srcs:
        s.update(SOURCES.get(s["source"], {"label": s["source"], "url": None}))
    p["sources"] = srcs
    return p


@app.get("/persons/{slug}/photo")
def person_photo(slug: str, conn: Connection = Depends(db)):
    row = fetch_one(conn, """SELECT ph.content_type, ph.data FROM person_photos ph JOIN persons p ON p.id = ph.person_id
                             WHERE p.slug = :s""", s=slug)
    if not row:
        raise HTTPException(404, "Pas de photo")
    return Response(content=bytes(row["data"]), media_type=row["content_type"],
                    headers={"Cache-Control": "public, max-age=604800"})


@app.get("/persons/{slug}/positions")
def person_positions(slug: str, conn: Connection = Depends(db)):
    p = _person(conn, slug)
    return fetch_all(conn, """
        SELECT s.id AS security_id, s.ticker, s.market_symbol, s.name, COALESCE(s.sector, 'Non classé') AS sector,
               s.country, s.currency, pos.shares::float, pos.avg_cost_usd::float, pos.cost_usd::float,
               pos.price_usd::float, pos.value_usd::float, pos.unrealized_usd::float, pos.realized_usd::float,
               pos.perf_pct::float, pos.weight_pct::float, pos.basis, pos.as_of, pos.first_date, pos.is_floor
        FROM positions pos JOIN securities s ON s.id = pos.security_id
        WHERE pos.person_id = :id AND pos.value_usd > 0
        ORDER BY pos.value_usd DESC""", id=p["id"])


@app.get("/persons/{slug}/activity")
def person_activity(slug: str, conn: Connection = Depends(db)):
    """Flux déclarés : achats/ventes par mois, titres les plus échangés, répartition sectorielle des opérations.
    Rend lisibles les profils dont seul le flux d'opérations est connu (STOCK Act, OGE, BaFin, CNMV…)."""
    p = _person(conn, slug)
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
def person_sectors(slug: str, conn: Connection = Depends(db)):
    p = _person(conn, slug)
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
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    p = _person(conn, slug)
    params = {"id": p["id"], "limit": limit, "offset": offset, "t": tx_type}
    filt = "AND t.tx_type = :t" if tx_type else ""
    items = fetch_all(conn, f"""
        SELECT t.id, t.tx_date, t.filed_date, t.tx_type, t.source, t.source_url, t.shares::float, t.price::float,
               t.amount_min::float, t.amount_max::float, t.amount::float, t.currency, t.ownership, t.asset_description,
               s.ticker, s.market_symbol, s.name AS security_name, s.sector
        FROM transactions t LEFT JOIN securities s ON s.id = t.security_id
        WHERE t.person_id = :id {filt}
        ORDER BY t.tx_date DESC, t.id DESC LIMIT :limit OFFSET :offset""", **params)
    total = fetch_one(conn, f"SELECT count(*)::int n FROM transactions t WHERE t.person_id=:id {filt}", **params)["n"]
    # historique des photos déclarées (13F / HATVP) : variations entre deux dépôts
    snapshots = fetch_all(conn, """
        SELECT source, source_ref, as_of_date, filed_date, source_url, count(*)::int AS lines,
               sum(value)::float AS value, min(currency) AS currency
        FROM holdings WHERE person_id = :id GROUP BY 1, 2, 3, 4, 5 ORDER BY as_of_date DESC LIMIT 40""", id=p["id"])
    return {"total": total, "items": items, "snapshots": snapshots}


@app.get("/persons/{slug}/unlisted")
def person_unlisted(slug: str, conn: Connection = Depends(db)):
    p = _person(conn, slug)
    return fetch_all(conn, """
        SELECT h.asset_description, h.shares::float, h.value::float, h.currency, h.as_of_date, h.source, h.source_url
        FROM holdings h
        WHERE h.person_id = :id AND h.security_id IS NULL
          AND h.as_of_date = (SELECT max(as_of_date) FROM holdings h2 WHERE h2.person_id = :id AND h2.source = h.source)
        ORDER BY h.value DESC NULLS LAST""", id=p["id"])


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
def security(symbol: str, conn: Connection = Depends(db)):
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
               t.currency, t.source, t.source_url, p.slug, p.full_name, {PHOTO} AS photo_url, p.country
        FROM transactions t JOIN persons p ON p.id = t.person_id
        WHERE t.security_id = :id ORDER BY t.tx_date DESC LIMIT 100""", id=s["id"])
    s["prices"] = fetch_all(conn, """SELECT date, close::float FROM prices WHERE security_id=:id
                                     AND date > now() - interval '2 years' ORDER BY date""", id=s["id"])
    return s


@app.get("/transactions/recent")
def recent_transactions(
    conn: Connection = Depends(db),
    country: Country | None = None,
    tx_type: Literal["BUY", "SELL"] | None = Query(None, alias="type"),
    limit: int = Query(25, ge=1, le=100),
):
    where = ["t.tx_type IN ('BUY','SELL')"]
    if country:
        where.append("p.country = :country")
    if tx_type:
        where.append("t.tx_type = :t")
    return fetch_all(conn, f"""
        SELECT t.tx_date, t.tx_type, t.amount::float, t.amount_min::float, t.amount_max::float, t.currency,
               t.source, t.asset_description, s.ticker, s.market_symbol, s.name AS security_name,
               p.slug, p.full_name, {PHOTO} AS photo_url, p.country, p.category
        FROM transactions t JOIN persons p ON p.id = t.person_id LEFT JOIN securities s ON s.id = t.security_id
        WHERE {" AND ".join(where)} ORDER BY t.tx_date DESC, t.id DESC LIMIT :limit""",
        country=country, t=tx_type, limit=limit)


@app.get("/fx")
def fx(conn: Connection = Depends(db)):
    """Derniers taux : 1 unité de devise = rate_usd USD."""
    rows = fetch_all(conn, """SELECT DISTINCT ON (currency) currency, rate_usd::float, date
                              FROM fx_rates ORDER BY currency, date DESC""")
    return {"USD": 1.0, **{r["currency"]: r["rate_usd"] for r in rows},
            "_date": max((r["date"] for r in rows), default=None), "_source": "BCE / ECB"}
