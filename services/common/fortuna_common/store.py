"""Écritures idempotentes communes : personnes, titres, transactions, positions déclarées."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from .text import slugify

log = logging.getLogger("store")


@dataclass
class PersonIn:
    source: str
    external_id: str
    full_name: str
    category: str            # politician | investor | executive
    country: str             # US | CA | FR | IT
    role: str | None = None
    organization: str | None = None
    party: str | None = None
    photo_url: str | None = None
    is_entity: bool = False
    wikidata_id: str | None = None


@dataclass
class SecurityIn:
    name: str
    ticker: str | None = None
    market_symbol: str | None = None
    cusip: str | None = None
    isin: str | None = None
    cik: str | None = None
    country: str | None = None
    currency: str = "USD"
    sector: str | None = None
    exchange: str | None = None


@dataclass
class TransactionIn:
    source_ref: str
    tx_date: date
    tx_type: str
    asset_description: str
    security: SecurityIn | None = None
    source_url: str | None = None
    filed_date: date | None = None
    shares: Decimal | None = None
    price: Decimal | None = None
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None
    amount: Decimal | None = None
    currency: str = "USD"
    shares_after: Decimal | None = None
    ownership: str | None = None
    is_planned: bool = False  # plan de cession programmé (10b5-1)
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class HoldingIn:
    source_ref: str
    line_no: int
    as_of_date: date
    asset_description: str
    security: SecurityIn | None = None
    source_url: str | None = None
    filed_date: date | None = None
    shares: Decimal | None = None
    value: Decimal | None = None
    currency: str = "USD"
    raw: dict[str, Any] = field(default_factory=dict)


MARKET_SUFFIX = {"FR": ".PA", "IT": ".MI", "CA": ".TO", "GB": ".L", "DE": ".DE", "ES": ".MC"}


def market_symbol_for(ticker: str, country: str | None) -> str:
    """Symbole Yahoo : BRK.B -> BRK-B ; MC (FR) -> MC.PA ; ENI (IT) -> ENI.MI ; RY (CA) -> RY.TO ;
    SHEL (GB) -> SHEL.L ; SAP (DE) -> SAP.DE ; REP (ES) -> REP.MC."""
    t = ticker.strip().upper().replace("/", "-")
    suffix = MARKET_SUFFIX.get(country or "US", "")
    if suffix and t.endswith(suffix):
        return t
    if not suffix:
        t = t.replace(".", "-").replace("/", "-")
    return t + suffix


def upsert_person(conn: Connection, p: PersonIn) -> int:
    row = conn.execute(
        text("SELECT person_id FROM person_identifiers WHERE source=:s AND external_id=:e"),
        {"s": p.source, "e": p.external_id},
    ).first()
    if row:
        pid = row[0]
        conn.execute(text("""
            UPDATE persons SET role=COALESCE(:role, role), organization=COALESCE(:org, organization),
                   party=COALESCE(:party, party), photo_url=COALESCE(:photo, photo_url),
                   photo_source=CASE WHEN CAST(:photo AS TEXT) IS NOT NULL THEN :source ELSE photo_source END,
                   wikidata_id=COALESCE(wikidata_id, :wd), is_entity=(is_entity OR :entity), updated_at=now()
            WHERE id=:id"""),
            {"role": p.role, "org": p.organization, "party": p.party, "photo": p.photo_url, "id": pid,
             "source": p.source, "wd": p.wikidata_id, "entity": p.is_entity})
        return pid

    base = slugify(p.full_name) or "personne"
    slug, n = base, 1
    while conn.execute(text("SELECT 1 FROM persons WHERE slug=:s"), {"s": slug}).first():
        n += 1
        slug = f"{base}-{n}"
    pid = conn.execute(text("""
        INSERT INTO persons (slug, full_name, category, country, role, organization, party, photo_url, photo_source,
                             is_entity, wikidata_id)
        VALUES (:slug, :name, :cat, :country, :role, :org, :party, :photo, :psrc, :entity, :wd) RETURNING id"""),
        {"slug": slug, "name": p.full_name, "cat": p.category, "country": p.country, "role": p.role,
         "org": p.organization, "party": p.party, "photo": p.photo_url,
         "psrc": p.source if p.photo_url else None, "entity": p.is_entity, "wd": p.wikidata_id}).scalar_one()
    conn.execute(text("INSERT INTO person_identifiers (person_id, source, external_id) VALUES (:p, :s, :e)"),
                 {"p": pid, "s": p.source, "e": p.external_id})
    return pid


def upsert_security(conn: Connection, s: SecurityIn) -> int:
    """Retrouve un titre par CUSIP puis par symbole de marché ; le crée sinon."""
    if s.ticker and not s.market_symbol:
        s.market_symbol = market_symbol_for(s.ticker, s.country)
    row = None
    if s.cusip:
        row = conn.execute(text("SELECT id FROM securities WHERE cusip=:c"), {"c": s.cusip}).first()
    if not row and s.market_symbol:
        row = conn.execute(text("SELECT id FROM securities WHERE market_symbol=:m"), {"m": s.market_symbol}).first()
    if not row and s.isin:
        row = conn.execute(text("SELECT id FROM securities WHERE isin=:i ORDER BY id LIMIT 1"), {"i": s.isin}).first()
    if row:
        sid = row[0]
        conn.execute(text("""
            UPDATE securities SET
              ticker = COALESCE(ticker, :ticker),
              market_symbol = COALESCE(market_symbol, :ms),
              cusip = COALESCE(cusip, :cusip),
              isin = COALESCE(isin, :isin),
              cik = COALESCE(cik, :cik),
              sector = COALESCE(sector, :sector),
              exchange = COALESCE(exchange, :exchange),
              country = COALESCE(country, :country)
            WHERE id=:id
              AND NOT EXISTS (SELECT 1 FROM securities o WHERE o.market_symbol = :ms AND o.id <> :id)
              AND NOT EXISTS (SELECT 1 FROM securities o WHERE o.cusip = :cusip AND o.id <> :id)"""),
            {"ticker": s.ticker, "ms": s.market_symbol, "cusip": s.cusip, "isin": s.isin, "cik": s.cik,
             "sector": s.sector, "exchange": s.exchange, "country": s.country, "id": sid})
        return sid
    return conn.execute(text("""
        INSERT INTO securities (ticker, market_symbol, name, cusip, isin, cik, country, currency, sector, exchange)
        VALUES (:ticker, :ms, :name, :cusip, :isin, :cik, :country, :currency, :sector, :exchange) RETURNING id"""),
        {"ticker": s.ticker, "ms": s.market_symbol, "name": s.name[:300], "cusip": s.cusip, "isin": s.isin,
         "cik": s.cik, "country": s.country, "currency": s.currency, "sector": s.sector,
         "exchange": s.exchange}).scalar_one()


def insert_transaction(conn: Connection, person_id: int, source: str, t: TransactionIn) -> bool:
    sid = upsert_security(conn, t.security) if t.security else None
    if t.amount is None:
        if t.shares is not None and t.price is not None:
            t.amount = (t.shares * t.price).quantize(Decimal("0.01"))
        elif t.amount_min is not None and t.amount_max is not None:
            t.amount = ((t.amount_min + t.amount_max) / 2).quantize(Decimal("0.01"))
        elif t.amount_min is not None:
            t.amount = t.amount_min
    res = conn.execute(text("""
        INSERT INTO transactions (person_id, security_id, source, source_ref, source_url, tx_date, filed_date, tx_type,
            shares, price, amount_min, amount_max, amount, currency, shares_after, ownership, asset_description, raw,
            is_planned)
        VALUES (:pid, :sid, :source, :ref, :url, :txd, :fd, :type, :shares, :price, :amin, :amax, :amount, :cur,
            :after, :own, :desc, CAST(:raw AS JSONB), :planned)
        ON CONFLICT (source, source_ref) DO NOTHING"""),
        {"pid": person_id, "sid": sid, "source": source, "ref": t.source_ref, "url": t.source_url, "txd": t.tx_date,
         "fd": t.filed_date, "type": t.tx_type, "shares": t.shares, "price": t.price, "amin": t.amount_min,
         "amax": t.amount_max, "amount": t.amount, "cur": t.currency, "after": t.shares_after, "own": t.ownership,
         "desc": t.asset_description[:500], "raw": json.dumps(t.raw, default=str),
         "planned": t.is_planned})
    return res.rowcount > 0


def insert_holding(conn: Connection, person_id: int, source: str, h: HoldingIn) -> bool:
    sid = upsert_security(conn, h.security) if h.security else None
    res = conn.execute(text("""
        INSERT INTO holdings (person_id, security_id, source, source_ref, source_url, as_of_date, filed_date,
            shares, value, currency, asset_description, line_no, raw)
        VALUES (:pid, :sid, :source, :ref, :url, :asof, :fd, :shares, :value, :cur, :desc, :line, CAST(:raw AS JSONB))
        ON CONFLICT (source, source_ref, line_no) DO NOTHING"""),
        {"pid": person_id, "sid": sid, "source": source, "ref": h.source_ref, "url": h.source_url,
         "asof": h.as_of_date, "fd": h.filed_date, "shares": h.shares, "value": h.value, "cur": h.currency,
         "desc": h.asset_description[:500], "line": h.line_no, "raw": json.dumps(h.raw, default=str)})
    return res.rowcount > 0


def is_ingested(conn: Connection, source: str, doc_id: str) -> bool:
    return conn.execute(text("SELECT 1 FROM ingested_documents WHERE source=:s AND doc_id=:d"),
                        {"s": source, "d": doc_id}).first() is not None


def mark_ingested(conn: Connection, source: str, doc_id: str, status: str = "ok", detail: str | None = None) -> None:
    conn.execute(text("""
        INSERT INTO ingested_documents (source, doc_id, status, detail) VALUES (:s, :d, :st, :det)
        ON CONFLICT (source, doc_id) DO UPDATE SET status=EXCLUDED.status, detail=EXCLUDED.detail, ingested_at=now()"""),
        {"s": source, "d": doc_id, "st": status, "det": (detail or "")[:1000]})


def merge_securities(conn: Connection, keep_id: int, drop_id: int) -> None:
    """Fusionne un doublon (ex. titre 13F identifié par CUSIP qui correspond à un ticker déjà connu)."""
    if keep_id == drop_id:
        return
    for table in ("transactions", "holdings"):
        conn.execute(text(f"UPDATE {table} SET security_id=:k WHERE security_id=:d"), {"k": keep_id, "d": drop_id})
    conn.execute(text("DELETE FROM positions WHERE security_id=:d"), {"d": drop_id})
    conn.execute(text("""INSERT INTO prices (security_id, date, close) SELECT :k, date, close FROM prices
                         WHERE security_id=:d ON CONFLICT DO NOTHING"""), {"k": keep_id, "d": drop_id})
    dropped = conn.execute(text("SELECT cusip, isin, cik, figi FROM securities WHERE id=:d"), {"d": drop_id}).first()
    conn.execute(text("DELETE FROM securities WHERE id=:d"), {"d": drop_id})
    if dropped:
        conn.execute(text("""UPDATE securities SET cusip=COALESCE(cusip,:c), isin=COALESCE(isin,:i),
                             cik=COALESCE(cik,:k), figi=COALESCE(figi,:f) WHERE id=:id"""),
                     {"c": dropped[0], "i": dropped[1], "k": dropped[2], "f": dropped[3], "id": keep_id})
