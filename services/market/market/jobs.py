"""Tâches du service market : enrichissement des titres, cours, puis calcul des portefeuilles."""
from __future__ import annotations

import logging
import re
import os
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from sqlalchemy import text

from fortuna_common.db import fetch_all, fetch_one, transaction
from fortuna_common.http import RateLimitedClient
from fortuna_common.sectors import sector_from_sic
from fortuna_common.store import market_symbol_for, merge_securities

from . import providers
from .analytics import (Holding, PriceBook, Tx, activity_stats, compute_positions, ownership_key, period_returns,
                        summarize)

log = logging.getLogger("market.jobs")
FX_SYMBOLS = {"EUR": "EURUSD=X", "CAD": "CADUSD=X", "GBP": "GBPUSD=X", "CHF": "CHFUSD=X"}


# ---------------------------------------------------------------- enrichissement
def enrich(http: RateLimitedClient, budget_minutes: float | None = None) -> None:
    """Enrichit par lots jusqu'à épuisement ou fin du budget de temps (ENRICH_MAX_MINUTES)."""
    budget = budget_minutes if budget_minutes is not None else float(os.environ.get("ENRICH_MAX_MINUTES", "30"))
    deadline = time.monotonic() + budget * 60
    while time.monotonic() < deadline and _map_cusips(http, 100):
        pass
    while time.monotonic() < deadline and _map_isins(http, 100):
        pass
    try:
        _link_by_name(http)
    except Exception:  # noqa: BLE001
        log.exception("Rapprochement par nom en erreur")
    while time.monotonic() < deadline and _sec_sectors(http, 100):
        pass


# code de place OpenFIGI par pays (ISIN -> ticker local)
EXCH = {"DE": "GY", "ES": "SM", "GB": "LN", "FR": "FP", "IT": "IM", "CA": "CT"}
_ABBREV = {"cos": "companies", "hldgs": "holdings", "hldg": "holding", "intl": "international", "natl": "national",
           "svc": "services", "svcs": "services", "instrs": "instruments", "matls": "materials", "inds": "industries",
           "mfg": "manufacturing", "ppty": "property", "tr": "trust", "grp": "group", "cmnty": "community"}
_SUFFIX = {"inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "plc", "nv", "sa",
           "ag", "se", "lp", "llc", "the", "de", "new", "hldgs", "holdings", "group", "cl", "class", "a", "b",
           "com", "ord", "shs", "and"}


def normalize_issuer(name: str) -> str:
    """'CHUBB LIMITED' / 'Chubb Ltd' -> 'chubb' (pour rapprocher un émetteur 13F de l'index SEC)."""
    words = [_ABBREV.get(w, w) for w in re.sub(r"[^a-z0-9 ]+", " ", name.lower().replace("&", " and ")).split()]
    while words and words[-1] in _SUFFIX:
        words.pop()
    return " ".join(w for w in words if w != "the")


def _name_index(http: RateLimitedClient) -> dict[str, set[str]]:
    global _ticker_index
    _ticker_index = _ticker_index or providers.sec_ticker_index(http)
    idx: dict[str, set[str]] = defaultdict(set)
    for ticker, v in _ticker_index.items():
        idx[normalize_issuer(v["title"])].add(ticker)
    return idx


def _map_cusips(http: RateLimitedClient, limit: int) -> int:
    """Associe un ticker aux CUSIP (13F), les plus grosses positions d'abord. Renvoie le nombre traité."""
    with transaction() as c:
        rows = fetch_all(c, """SELECT s.id, s.cusip, s.name FROM securities s
                               WHERE s.ticker IS NULL AND s.cusip IS NOT NULL
                               AND (s.enriched_at IS NULL OR s.enriched_at < now() - interval '30 days')
                               ORDER BY (SELECT max(h.value) FROM holdings h WHERE h.security_id = s.id) DESC NULLS LAST
                               LIMIT :l""", l=limit)
    if not rows:
        return 0
    mapping = providers.openfigi_map_cusips(http, [r["cusip"] for r in rows])
    # secours : nom de l'émetteur == titre d'une société de l'index SEC (une seule action possible)
    missing = [r for r in rows if not (mapping.get(r["cusip"]) or {}).get("ticker")]
    if missing:
        try:
            names = _name_index(http)
            for r in missing:
                tickers = names.get(normalize_issuer(r["name"]), set())
                if len(tickers) == 1:
                    mapping[r["cusip"]] = {"ticker": next(iter(tickers)), "figi": None, "exchCode": "US"}
        except Exception:  # noqa: BLE001
            log.warning("Index SEC indisponible pour le rapprochement par nom")
    with transaction() as c:
        for r in rows:
            m = mapping.get(r["cusip"])
            if not m or not m.get("ticker"):
                c.execute(text("UPDATE securities SET enriched_at=now() WHERE id=:id"), {"id": r["id"]})
                continue
            ticker = m["ticker"].upper().replace("/", ".")
            ms = market_symbol_for(ticker, "US")
            existing = fetch_one(c, "SELECT id FROM securities WHERE market_symbol=:m AND id<>:id", m=ms, id=r["id"])
            if existing:
                merge_securities(c, existing["id"], r["id"])
                log.info("Fusion CUSIP %s -> %s", r["cusip"], ms)
            else:
                c.execute(text("""UPDATE securities SET ticker=:t, market_symbol=:m, figi=:f, exchange=:e
                                  WHERE id=:id"""),
                          {"t": ticker, "m": ms, "f": m.get("figi"), "e": m.get("exchCode"), "id": r["id"]})
    log.info("OpenFIGI : %d/%d CUSIP associés à un ticker", len(mapping), len(rows))
    return len(rows)


def _apply_ticker(c, sid: int, ticker: str, country: str, figi: str | None, exch: str | None) -> None:
    ticker = ticker.upper().replace("/", "-") if country != "US" else ticker.upper().replace("/", ".")
    ms = market_symbol_for(ticker, country)
    existing = fetch_one(c, "SELECT id FROM securities WHERE market_symbol=:m AND id<>:id", m=ms, id=sid)
    if existing:
        merge_securities(c, existing["id"], sid)
    else:
        c.execute(text("UPDATE securities SET ticker=:t, market_symbol=:m, figi=COALESCE(:f, figi), "
                       "exchange=COALESCE(:e, exchange) WHERE id=:id"),
                  {"t": ticker, "m": ms, "f": figi, "e": exch, "id": sid})


def _map_isins(http: RateLimitedClient, limit: int) -> int:
    """ISIN -> ticker local (Xetra, BME, LSE…) via OpenFIGI, pour les titres issus de BaFin / CNMV."""
    with transaction() as c:
        rows = fetch_all(c, """SELECT id, isin, COALESCE(country, 'US') AS country FROM securities
                               WHERE ticker IS NULL AND isin IS NOT NULL AND cusip IS NULL
                               AND (enriched_at IS NULL OR enriched_at < now() - interval '30 days')
                               ORDER BY id LIMIT :l""", l=limit)
    if not rows:
        return 0
    res = providers.openfigi_map(http, [{"idType": "ID_ISIN", "idValue": r["isin"],
                                         **({"exchCode": EXCH[r["country"]]} if r["country"] in EXCH else {})}
                                        for r in rows])
    with transaction() as c:
        for r, m in zip(rows, res):
            c.execute(text("UPDATE securities SET enriched_at=now() WHERE id=:id"), {"id": r["id"]})
            if m:
                _apply_ticker(c, r["id"], m["ticker"], r["country"], m.get("figi"), m.get("exchCode"))
    log.info("OpenFIGI : %d/%d ISIN associés à un ticker", sum(1 for m in res if m), len(rows))
    return len(rows)


def _link_by_name(http: RateLimitedClient, limit: int = 3000) -> None:
    """Déclarations sans identifiant (OGE, registre britannique…) : rattachement par nom exact à l'index SEC."""
    with transaction() as c:
        rows = fetch_all(c, """
            SELECT DISTINCT split_part(asset_description, ' — ', 1) AS name FROM transactions
            WHERE security_id IS NULL AND source IN ('us_oge', 'uk_parliament', 'us_house', 'us_senate')
            UNION
            SELECT DISTINCT asset_description FROM holdings WHERE security_id IS NULL AND source IN ('uk_parliament')
            LIMIT :l""", l=limit)
    if not rows:
        return
    names = _name_index(http)
    linked = 0
    for r in rows:
        tickers = names.get(normalize_issuer(r["name"]), set())
        if len(tickers) != 1:
            continue
        ticker = next(iter(tickers))
        meta = _ticker_index.get(ticker) or {}
        with transaction() as c:
            ms = market_symbol_for(ticker, "US")
            sec = fetch_one(c, "SELECT id FROM securities WHERE market_symbol=:m", m=ms)
            sid = sec["id"] if sec else c.execute(text(
                "INSERT INTO securities (ticker, market_symbol, name, cik, country, currency) "
                "VALUES (:t, :m, :n, :cik, 'US', 'USD') RETURNING id"),
                {"t": ticker, "m": ms, "n": meta.get("title", ticker).title(), "cik": meta.get("cik")}).scalar_one()
            for table, col in (("transactions", "split_part(asset_description, ' — ', 1)"), ("holdings", "asset_description")):
                linked += c.execute(text(f"UPDATE {table} SET security_id=:s WHERE security_id IS NULL AND {col}=:n"),
                                    {"s": sid, "n": r["name"]}).rowcount
    log.info("Rapprochement par nom : %d lignes rattachées à un titre coté", linked)


def _sec_sectors(http: RateLimitedClient, limit: int) -> int:
    with transaction() as c:
        rows = fetch_all(c, """SELECT id, ticker, cik FROM securities
                               WHERE sector IS NULL AND ticker IS NOT NULL AND COALESCE(country,'US')='US'
                               AND (enriched_at IS NULL OR enriched_at < now() - interval '30 days')
                               ORDER BY id LIMIT :l""", l=limit)
    if not rows:
        return 0
    global _ticker_index
    try:
        _ticker_index = _ticker_index or providers.sec_ticker_index(http)
    except Exception:  # noqa: BLE001
        log.exception("Index des tickers SEC indisponible")
        return 0
    index = _ticker_index
    for r in rows:
        cik = r["cik"] or (index.get(r["ticker"].upper().replace(".", "-")) or {}).get("cik")
        sic, desc = providers.sec_sic(http, cik) if cik else (None, None)
        with transaction() as c:
            c.execute(text("""UPDATE securities SET cik=COALESCE(cik,:cik), sic=:sic, industry=:ind,
                              sector=COALESCE(:sector, sector), enriched_at=now() WHERE id=:id"""),
                      {"cik": cik, "sic": sic, "ind": desc, "sector": sector_from_sic(sic) if sic else None,
                       "id": r["id"]})
    return len(rows)


_ticker_index: dict | None = None


# ---------------------------------------------------------------- cours
PRICE_WORKERS = int(os.environ.get("PRICE_WORKERS", "4"))


class _Throttled:
    """Compteur partagé entre les fils de téléchargement : 3 refus (HTTP 429) d'affilée = arrêt du passage."""

    def __init__(self, limit: int = 3):
        self.limit, self.n = limit, 0
        self._lock = threading.Lock()

    def hit(self) -> None:
        with self._lock:
            self.n += 1

    def ok(self) -> None:
        with self._lock:
            self.n = 0

    @property
    def stop(self) -> bool:
        return self.n >= self.limit


def _parallel(items: list, fetch, store, workers: int | None = None) -> int:
    """Télécharge en parallèle (concurrence bornée, débit par hôte respecté par RateLimitedClient) et écrit en base
    au fil de l'eau dans le fil principal. `fetch(item, throttled)` renvoie le résultat ou None (ignoré)."""
    throttled = _Throttled()
    done = 0

    def run(item):
        return None if throttled.stop else fetch(item, throttled)

    with ThreadPoolExecutor(max_workers=workers or PRICE_WORKERS) as pool:
        for item, res in zip(items, pool.map(run, items)):
            if res is not None:
                store(item, res)
                done += 1
    if throttled.stop:
        log.warning("Fournisseur de cours en limitation (HTTP 429) : arrêt de ce passage, reprise au prochain")
    return done


def _history(http: RateLimitedClient, s: dict, start: date, end: date, throttled: _Throttled) -> tuple[list, list, str | None, bool]:
    """Cours Yahoo (secours Stooq pour les actions US) -> (closes, splits, devise, limité)."""
    try:
        hist = providers.yahoo_history(http, s["market_symbol"], start, end)
        throttled.ok()
        was_limited = False
    except providers.RateLimited:
        throttled.hit()
        hist, was_limited = None, True
    closes = hist["closes"] if hist else []
    if not closes and (s["country"] or "US") == "US" and s["ticker"]:
        closes = providers.stooq_history(http, s["ticker"], start, end)
    return closes, (hist["splits"] if hist else []), (hist["currency"] if hist else None), was_limited


def refresh_prices(http: RateLimitedClient, limit: int = 2000, only_new: bool = False) -> int:
    """Cours récents. `only_new` : seulement les titres jamais cotés (ceux d'une collecte toute fraîche), pour
    valoriser les nouveaux portefeuilles sans attendre la mise à jour de tous les titres."""
    today = date.today()
    with transaction() as c:
        secs = fetch_all(c, f"""
            SELECT s.id, s.market_symbol, s.ticker, s.country,
                   (SELECT max(date) FROM prices p WHERE p.security_id = s.id) AS last_price,
                   LEAST((SELECT min(tx_date) FROM transactions t WHERE t.security_id = s.id),
                         (SELECT min(as_of_date) FROM holdings h WHERE h.security_id = s.id)) AS first_needed
            FROM securities s
            WHERE s.market_symbol IS NOT NULL
              AND {"s.price_checked_at IS NULL" if only_new else
                   "(s.price_checked_at IS NULL OR s.price_checked_at < now() - interval '12 hours')"}
            -- jamais vérifiés d'abord, puis les titres les plus déclarés (portefeuilles des personnalités en tête)
            ORDER BY s.price_checked_at NULLS FIRST,
                     (SELECT count(*) FROM transactions t WHERE t.security_id = s.id)
                     + (SELECT count(*) FROM holdings h WHERE h.security_id = s.id) DESC
            LIMIT :l""", l=limit)

    def fetch(s, throttled):
        start = (s["last_price"] + timedelta(days=1)) if s["last_price"] else \
            ((s["first_needed"] or today - timedelta(days=365)) - timedelta(days=10))
        closes, splits, currency, was_limited = _history(http, s, start, today, throttled)
        if not closes and was_limited:
            return None  # en cas de 429 sans secours, on réessaiera au prochain passage
        return closes, splits, currency

    def store(s, res):
        closes, splits, currency = res
        with transaction() as c:
            if closes:
                c.execute(text("""INSERT INTO prices (security_id, date, close) VALUES (:s, :d, :c)
                                  ON CONFLICT (security_id, date) DO UPDATE SET close=EXCLUDED.close"""),
                          [{"s": s["id"], "d": d, "c": close} for d, close in closes])
            if splits:
                c.execute(text("INSERT INTO splits (security_id, date, ratio) VALUES (:s, :d, :r) ON CONFLICT DO NOTHING"),
                          [{"s": s["id"], "d": d, "r": ratio} for d, ratio in splits])
            if currency:
                c.execute(text("UPDATE securities SET currency=:cur WHERE id=:id"), {"cur": currency[:3], "id": s["id"]})
            c.execute(text("UPDATE securities SET price_checked_at=now() WHERE id=:id"), {"id": s["id"]})

    done = _parallel(secs, fetch, store)
    if secs or not only_new:
        log.info("Cours vérifiés pour %d/%d titres%s", done, len(secs), " (nouveaux titres)" if only_new else "")
    return done


BACKFILL_DAYS = 5 * 365 + 10


def backfill_prices(http: RateLimitedClient, limit: int = 300) -> int:
    """Rattrape l'historique de cours sur 5 ans des titres détenus (performance 1 an / 5 ans), une fois par titre,
    les plus grosses positions d'abord. Les cours récents restent tenus à jour par `refresh_prices`."""
    today = date.today()
    want = today - timedelta(days=BACKFILL_DAYS)
    with transaction() as c:
        secs = fetch_all(c, """
            SELECT s.id, s.market_symbol, s.ticker, s.country,
                   (SELECT min(date) FROM prices p WHERE p.security_id = s.id) AS first_price
            FROM securities s JOIN (SELECT security_id, sum(value_usd) v FROM positions WHERE value_usd > 0
                                    GROUP BY security_id) h ON h.security_id = s.id
            WHERE s.market_symbol IS NOT NULL AND s.price_backfill_at IS NULL
            ORDER BY h.v DESC LIMIT :l""", l=limit)

    def fetch(s, throttled):
        end = (s["first_price"] - timedelta(days=1)) if s["first_price"] else today
        if end <= want:
            return [], []
        closes, splits, _cur, was_limited = _history(http, s, want, end, throttled)
        return None if (was_limited and not closes) else (closes, splits)

    def store(s, res):
        closes, splits = res
        with transaction() as c:
            if closes:
                c.execute(text("""INSERT INTO prices (security_id, date, close) VALUES (:s, :d, :c)
                                  ON CONFLICT (security_id, date) DO NOTHING"""),
                          [{"s": s["id"], "d": d, "c": close} for d, close in closes])
            if splits:
                c.execute(text("INSERT INTO splits (security_id, date, ratio) VALUES (:s, :d, :r) ON CONFLICT DO NOTHING"),
                          [{"s": s["id"], "d": d, "r": ratio} for d, ratio in splits])
            c.execute(text("UPDATE securities SET price_backfill_at=now() WHERE id=:id"), {"id": s["id"]})

    done = _parallel(secs, fetch, store)
    if secs:
        log.info("Historique 5 ans rattrapé pour %d/%d titres", done, len(secs))
    return done


def _refresh_fx(http: RateLimitedClient) -> None:
    """Taux de change : référence officielle BCE (quotidienne), Yahoo en secours pour les devises non couvertes."""
    with transaction() as c:
        currencies = {r["currency"] for r in fetch_all(c, """
            SELECT DISTINCT currency FROM securities UNION SELECT DISTINCT currency FROM holdings
            UNION SELECT DISTINCT currency FROM transactions""")} | {"EUR", "CAD", "GBP", "CHF"}
        last = {r["currency"]: r["d"] for r in fetch_all(c, "SELECT currency, max(date) d FROM fx_rates GROUP BY currency")}
    currencies -= {"USD"}
    today = date.today()
    start = min((last.get(cur, date(2015, 1, 1)) for cur in currencies), default=date(2015, 1, 1))
    series = providers.ecb_rates(http, start, sorted(currencies)) if start <= today else {}
    for cur in sorted(currencies):
        rows = series.get(cur)
        if not rows:
            sym = FX_SYMBOLS.get(cur)
            if not sym:
                continue
            try:
                hist = providers.yahoo_history(http, sym, last.get(cur, date(2015, 1, 1)), today)
            except providers.RateLimited:
                log.warning("Taux de change %s indisponibles (HTTP 429)", cur)
                continue
            rows = hist["closes"] if hist else []
        with transaction() as c:
            for d, rate in rows:
                c.execute(text("""INSERT INTO fx_rates (currency, date, rate_usd) VALUES (:c, :d, :r)
                                  ON CONFLICT (currency, date) DO UPDATE SET rate_usd=EXCLUDED.rate_usd"""),
                          {"c": cur, "d": d, "r": rate})
    log.info("Taux de change à jour : %s", ", ".join(sorted(currencies)))


def refresh_fx(http: RateLimitedClient) -> None:
    _refresh_fx(http)


# ---------------------------------------------------------------- analytique
def load_pricebook(conn) -> PriceBook:
    """Cours, devises, change et splits en mémoire. Les séries sont agrégées côté Postgres (array_agg) : une ligne
    par titre au lieu d'une par cours, ~4x plus rapide sur plusieurs millions de cours."""
    book = PriceBook()
    book.prices = {r[0]: list(zip(r[1], r[2])) for r in conn.exec_driver_sql(
        "SELECT security_id, array_agg(date ORDER BY date), array_agg(close::float8 ORDER BY date) "
        "FROM prices GROUP BY security_id")}
    book.currency = {r[0]: r[1] for r in conn.execute(text("SELECT id, currency FROM securities"))}
    book.fx = {r[0]: list(zip(r[1], r[2])) for r in conn.exec_driver_sql(
        "SELECT currency, array_agg(date ORDER BY date), array_agg(rate_usd::float8 ORDER BY date) "
        "FROM fx_rates GROUP BY currency")}
    book.splits = {r[0]: list(zip(r[1], r[2])) for r in conn.exec_driver_sql(
        "SELECT security_id, array_agg(date ORDER BY date), array_agg(ratio::float8 ORDER BY date) "
        "FROM splits GROUP BY security_id")}
    return book


def _f(v) -> float | None:
    return float(v) if v is not None else None


def compute_all(person_ids: list[int] | None = None) -> int:
    """Recalcule toutes les personnes, ou seulement `person_ids` (recalcul ciblé après une collecte : ne marque
    pas `analytics_at`, le recalcul complet qui suit s'en charge)."""
    with transaction() as c:
        book = load_pricebook(c)
        sectors = {r[0]: r[1] for r in c.execute(text("SELECT id, sector FROM securities"))}
        ids = person_ids if person_ids is not None else [r[0] for r in c.execute(text("SELECT id FROM persons"))]
    for pid in ids:
        with transaction() as c:
            if person_ids is not None and not c.execute(text("SELECT 1 FROM persons WHERE id=:p"), {"p": pid}).first():
                continue  # supprimée entre-temps (curation)
            compute_person(c, pid, book, sectors)
    if person_ids is None:
        with transaction() as c:
            c.execute(text("""INSERT INTO job_state (key, value) VALUES ('analytics_at', now()::text)
                              ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()"""))
        log.info("Portefeuilles recalculés pour %d personnes", len(ids))
    else:
        log.info("Recalcul ciblé : %d personnes", len(ids))
    return len(ids)


def persons_changed_since_last_compute() -> list[int]:
    """Personnes ayant reçu des opérations ou des photos depuis le dernier calcul complet."""
    with transaction() as c:
        return [r[0] for r in c.execute(text("""
            WITH since AS (SELECT COALESCE((SELECT updated_at FROM job_state WHERE key='analytics_at'),
                                           '-infinity'::timestamptz) AS t)
            SELECT person_id FROM transactions, since WHERE created_at > since.t
            UNION SELECT person_id FROM holdings, since WHERE created_at > since.t"""))]


def compute_person(c, pid: int, book: PriceBook, sectors: dict[int, str | None]) -> None:
    holdings = [Holding(r["source"], r["source_ref"], r["as_of_date"], r["security_id"], _f(r["shares"]),
                        _f(r["value"]), r["currency"], bool(r["is_floor"]))
                for r in fetch_all(c, """SELECT source, source_ref, as_of_date, security_id, shares, value, currency,
                                                COALESCE((raw->>'min_value')::boolean, FALSE) AS is_floor
                                         FROM holdings WHERE person_id=:p""", p=pid)]
    txs = [Tx(r["source"], r["tx_date"], r["tx_type"], r["security_id"], _f(r["shares"]), _f(r["price"]),
              _f(r["amount"]), r["currency"], _f(r["shares_after"]),
              ownership_key(r["ownership"], r["nature"]), r["acquired"])
           for r in fetch_all(c, """SELECT source, tx_date, tx_type, security_id, shares, price, amount, currency,
                                           shares_after, ownership, raw->>'nature' AS nature,
                                           (raw->>'acquired')::boolean AS acquired
                                    FROM transactions WHERE person_id=:p ORDER BY tx_date, id""", p=pid)]
    positions = compute_positions(holdings, txs, book)
    stats = summarize(positions)
    total = stats["total_value_usd"] or 0.0
    c.execute(text("DELETE FROM positions WHERE person_id=:p"), {"p": pid})
    if positions:  # une seule requête groupée (executemany) : ~10x plus rapide que ligne à ligne
        c.execute(text("""
            INSERT INTO positions (person_id, security_id, shares, avg_cost_usd, cost_usd, price_usd, value_usd,
                unrealized_usd, realized_usd, perf_pct, weight_pct, basis, as_of, first_date, is_floor)
            VALUES (:p, :s, :sh, :avg, :cost, :px, :val, :unr, :real, :perf, :w, :basis, :asof, :first, :floor)"""),
            [{"p": pid, "s": p.security_id, "sh": p.shares, "avg": p.avg_cost_usd, "cost": p.cost_usd,
              "px": p.price_usd, "val": p.value_usd, "unr": p.unrealized_usd, "real": p.realized_usd,
              "perf": p.perf_pct, "w": (p.value_usd / total * 100) if total else None, "basis": p.basis,
              "asof": p.as_of, "first": p.first_date, "floor": p.is_floor} for p in positions])
    by_sector: Counter = Counter()
    for p in positions:
        by_sector[sectors.get(p.security_id) or "Non classé"] += p.value_usd
    top_sector = by_sector.most_common(1)[0][0] if by_sector and total else None
    unlisted = fetch_one(c, """
        SELECT COALESCE(sum(h.value * COALESCE((SELECT rate_usd FROM fx_rates f WHERE f.currency=h.currency
                                                ORDER BY date DESC LIMIT 1), CASE WHEN h.currency='USD' THEN 1 END)), 0) v
        FROM holdings h
        WHERE h.person_id=:p AND h.security_id IS NULL
          AND h.as_of_date = (SELECT max(as_of_date) FROM holdings h2 WHERE h2.person_id=:p AND h2.source=h.source)""",
        p=pid)["v"]
    meta = fetch_one(c, """SELECT (SELECT count(*) FROM transactions WHERE person_id=:p) n,
                                  GREATEST((SELECT max(tx_date) FROM transactions WHERE person_id=:p),
                                           (SELECT max(as_of_date) FROM holdings WHERE person_id=:p)) last,
                                  (SELECT count(*) FROM holdings h WHERE person_id=:p AND as_of_date =
                                     (SELECT max(as_of_date) FROM holdings h2 WHERE h2.person_id=:p
                                      AND h2.source=h.source)) n_holdings""", p=pid)
    act = activity_stats(txs, book)
    per = period_returns(positions, book, date.today())
    # portefeuille connu : photos déclarées, ou Form 4 (quantité détenue après chaque opération)
    known = meta["n_holdings"] or any(t.source == "sec_form4" and t.shares_after is not None for t in txs)
    kind = "portfolio" if known else ("activity" if meta["n"] else "empty")
    c.execute(text("""
        INSERT INTO person_stats (person_id, total_value_usd, total_cost_usd, unrealized_usd, realized_usd, perf_pct,
            n_positions, n_transactions, last_activity, top_sector, unlisted_value_usd, n_buys, n_sells,
            buy_volume_usd, sell_volume_usd, first_activity, n_declared_holdings, profile_kind, has_floor_values,
            perf_1m, perf_1y, perf_3y, perf_5y, perf_coverage_pct, computed_at)
        VALUES (:p, :tv, :tc, :u, :r, :perf, :np, :nt, :last, :top, :unl, :nb, :ns, :bv, :sv, :first, :nh, :kind,
            :floor, :p1m, :p1y, :p3y, :p5y, :pcov, now())
        ON CONFLICT (person_id) DO UPDATE SET total_value_usd=EXCLUDED.total_value_usd,
            total_cost_usd=EXCLUDED.total_cost_usd, unrealized_usd=EXCLUDED.unrealized_usd,
            realized_usd=EXCLUDED.realized_usd, perf_pct=EXCLUDED.perf_pct, n_positions=EXCLUDED.n_positions,
            n_transactions=EXCLUDED.n_transactions, last_activity=EXCLUDED.last_activity,
            top_sector=EXCLUDED.top_sector, unlisted_value_usd=EXCLUDED.unlisted_value_usd,
            n_buys=EXCLUDED.n_buys, n_sells=EXCLUDED.n_sells, buy_volume_usd=EXCLUDED.buy_volume_usd,
            sell_volume_usd=EXCLUDED.sell_volume_usd, first_activity=EXCLUDED.first_activity,
            n_declared_holdings=EXCLUDED.n_declared_holdings, profile_kind=EXCLUDED.profile_kind,
            has_floor_values=EXCLUDED.has_floor_values, perf_1m=EXCLUDED.perf_1m, perf_1y=EXCLUDED.perf_1y, perf_3y=EXCLUDED.perf_3y,
            perf_5y=EXCLUDED.perf_5y, perf_coverage_pct=EXCLUDED.perf_coverage_pct, computed_at=now()"""),
        {"p": pid, "tv": stats["total_value_usd"], "tc": stats["total_cost_usd"], "u": stats["unrealized_usd"],
         "r": stats["realized_usd"], "perf": stats["perf_pct"], "np": stats["n_positions"], "nt": meta["n"],
         "last": meta["last"], "top": top_sector, "unl": unlisted or 0, "nb": act["n_buys"], "ns": act["n_sells"],
         "bv": act["buy_volume_usd"], "sv": act["sell_volume_usd"], "first": act["first_activity"],
         "nh": meta["n_holdings"], "kind": kind, "floor": stats["has_floor_values"],
         "p1m": per["perf_1m"], "p1y": per["perf_1y"], "p3y": per["perf_3y"], "p5y": per["perf_5y"], "pcov": round(per["coverage_1y"], 2)})


def ingest_changed_since_last_compute() -> bool:
    with transaction() as c:
        row = fetch_one(c, """SELECT (SELECT max(finished_at) FROM ingest_runs WHERE status='ok' AND inserted > 0) AS ingest,
                                     (SELECT updated_at FROM job_state WHERE key='analytics_at') AS analytics""")
    return bool(row["ingest"]) and (row["analytics"] is None or row["ingest"] > row["analytics"])


# Indices de référence des courbes de surperformance (symbole Yahoo -> symbole Stooq de secours)
BENCHMARKS = {"^GSPC": "^spx", "^FCHI": "^cac", "^GDAXI": "^dax", "^FTSE": "^ukx", "^IBEX": "^ibex",
              "^GSPTSE": "^tsx", "FTSEMIB.MI": "^fmib"}


def refresh_benchmarks(http: RateLimitedClient) -> None:
    today = date.today()
    for sym, stooq in BENCHMARKS.items():
        with transaction() as c:
            last = c.execute(text("SELECT max(date) FROM benchmark_prices WHERE symbol=:s"), {"s": sym}).scalar()
        start = (last + timedelta(days=1)) if last else today - timedelta(days=5 * 366 + 10)
        if start > today:
            continue
        closes: list[tuple[date, float]] = []
        try:
            hist = providers.yahoo_history(http, sym, start, today)
            closes = hist["closes"] if hist else []
        except providers.RateLimited:
            pass
        if not closes:
            closes = providers.stooq_index(http, stooq, start, today)
        with transaction() as c:
            for d, close in closes:
                c.execute(text("""INSERT INTO benchmark_prices (symbol, date, close) VALUES (:s, :d, :c)
                                  ON CONFLICT (symbol, date) DO UPDATE SET close = EXCLUDED.close"""),
                          {"s": sym, "d": d, "c": close})
        log.info("Indice %s : %d cours", sym, len(closes))


# ---------------------------------------------------------------- curation Espagne / Allemagne
# mêmes listes que les collecteurs (collector/connectors/es_cnmv.py::IBEX35, de_bafin.py::DAX40)
IBEX35 = ["SAN", "BBVA", "ITX", "IBE", "TEF", "REP", "CABK", "AMS", "FER", "ACS", "AENA", "ELE", "NTGY", "GRF", "SAB",
          "BKT", "MAP", "CLNX", "RED", "ENG", "ACX", "SCYR", "LOG", "ROVI", "FDR", "IAG", "IDR", "ANA", "ANE", "SLR",
          "MRL", "COL", "UNI", "PUIG", "MEL"]
DAX40 = ["ADS", "ALV", "BAS", "BAYN", "BEI", "BMW", "BNR", "CBK", "CON", "DB1", "DBK", "DHL", "DTE", "DTG", "ENR", "EOAN",
         "FME", "FRE", "G1A", "G24", "HEI", "HEN3", "HNR1", "IFX", "MBG", "MRK", "MTX", "MUV2", "P911", "PAH3", "QIA",
         "RHM", "RWE", "SAP", "SHL", "SIE", "SY1", "VNA", "VOW3", "ZAL"]
ES_TOP_ROLES = r"(presidente|presidenta|consejero delegado|consejera delegada|ceo|chief executive|vicepresidente|director general|directora general)"
# rôles BaFin traduits par le collecteur (« Vorstand » -> Directoire) : le directoire dirige, le conseil de surveillance contrôle
DE_TOP_ROLES = r"(directoire|vorstand|ceo|chief executive|gérant)"
CURATION = {
    "ES": {"env": "ES_MAX_PROFILES", "default": 20, "index": IBEX35, "roles": ES_TOP_ROLES, "label": "Espagne"},
    "DE": {"env": "DE_MAX_PROFILES", "default": 10, "index": DAX40, "roles": DE_TOP_ROLES, "label": "Allemagne"},
}


def curate_country(country: str, max_profiles: int | None = None) -> int:
    """Ne garde que les N profils les plus marquants d'un pays couvert par les seules déclarations de dirigeants
    (Espagne : 20, Allemagne : 10) ; supprime les autres (leurs déclarations restent marquées comme traitées et ne
    reviennent pas). Score = volume échangé + valeur, multiplié pour une personne physique (pas une société de
    portefeuille), un poste de premier plan, un émetteur de l'indice phare (poids le plus fort), des achats (signal
    plus parlant que des ventes) et un portrait ; un proche (« personne étroitement liée ») compte moins.
    0 = pas de limite."""
    cfg = CURATION[country]
    limit = int(os.environ.get(cfg["env"], str(cfg["default"]))) if max_profiles is None else max_profiles
    if limit <= 0:
        return 0
    with transaction() as c:
        n = c.execute(text("""
            WITH scored AS (
                SELECT p.id,
                       (COALESCE(s.buy_volume_usd, 0) + COALESCE(s.sell_volume_usd, 0) + COALESCE(s.total_value_usd, 0) + 1)
                       * (CASE WHEN p.is_entity THEN 0.3 ELSE 1 END)
                       * (CASE WHEN p.role ~* :roles THEN 3 ELSE 1 END)
                       * (CASE WHEN p.role ~* '(étroitement liée|closely associated|in enger beziehung)' THEN 0.5 ELSE 1 END)
                       * (CASE WHEN EXISTS (SELECT 1 FROM transactions t JOIN securities sc ON sc.id = t.security_id
                                            WHERE t.person_id = p.id AND sc.country = :country AND sc.ticker = ANY(:idx))
                               THEN 10 ELSE 1 END)
                       * (CASE WHEN COALESCE(s.n_buys, 0) > 0 THEN 1.5 ELSE 1 END)
                       * (CASE WHEN EXISTS (SELECT 1 FROM person_photos ph WHERE ph.person_id = p.id) THEN 1.5 ELSE 1 END)
                       AS score
                FROM persons p LEFT JOIN person_stats s ON s.person_id = p.id
                WHERE p.country = :country
            ), ranked AS (SELECT id, row_number() OVER (ORDER BY score DESC, id) AS rk FROM scored),
            dropped AS (SELECT id FROM ranked WHERE rk > :lim),
            -- mémo « écarté le … » : le collecteur BaFin (export CSV complet à chaque passage) ne réinsère pas ses
            -- anciennes opérations ; une opération plus récente peut le faire revenir (et il est réévalué)
            memo AS (INSERT INTO ingested_documents (source, doc_id, status, detail)
                     SELECT pi.source, 'curated:' || pi.external_id, 'skipped', 'profil retiré par la curation'
                     FROM person_identifiers pi JOIN dropped d ON d.id = pi.person_id
                     ON CONFLICT (source, doc_id) DO UPDATE SET ingested_at = now())
            DELETE FROM persons WHERE id IN (SELECT id FROM dropped)"""),
            {"roles": cfg["roles"], "lim": limit, "idx": cfg["index"], "country": country}).rowcount
    if n:
        log.info("%s : %d profils peu significatifs retirés (limite %d)", cfg["label"], n, limit)
    return n


def curate_spain(max_profiles: int | None = None) -> int:
    return curate_country("ES", max_profiles)


def curate_germany(max_profiles: int | None = None) -> int:
    return curate_country("DE", max_profiles)


def curate_all() -> int:
    return sum(curate_country(c) for c in CURATION)
