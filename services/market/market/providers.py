"""Fournisseurs de données de marché gratuits et publics.

  * OpenFIGI (api.openfigi.com)  : CUSIP -> ticker (gratuit, clé optionnelle OPENFIGI_API_KEY)
  * SEC (www.sec.gov / data.sec.gov) : ticker -> CIK -> code SIC -> secteur
  * Yahoo Finance chart API       : cours de clôture quotidiens, splits, devises, taux de change
  * Stooq (stooq.com)             : cours de secours (CSV) pour les actions US
"""
from __future__ import annotations

import csv
import io
import logging
import os
from datetime import date, datetime, time, timezone

from fortuna_common.http import RateLimitedClient

log = logging.getLogger("market.providers")


class RateLimited(Exception):
    """Le fournisseur refuse nos requêtes (HTTP 429) : inutile d'insister pendant ce passage."""


def openfigi_map(http: RateLimitedClient, jobs: list[dict]) -> list[dict | None]:
    """Résout des identifiants (CUSIP, ISIN…) via OpenFIGI. Renvoie, pour chaque job, {ticker, name, figi, exchCode}."""
    key = os.environ.get("OPENFIGI_API_KEY")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["X-OPENFIGI-APIKEY"] = key
    batch = 100 if key else 10
    out: list[dict | None] = []
    for i in range(0, len(jobs), batch):
        chunk = jobs[i:i + batch]
        r = http.post("https://api.openfigi.com/v3/mapping", json=chunk, headers=headers)
        if r.status_code != 200:
            log.warning("OpenFIGI HTTP %s", r.status_code)
            out += [None] * len(chunk)
            continue
        for res in r.json():
            data = res.get("data") or []
            equity = [d for d in data if (d.get("marketSector") or "").lower() == "equity"] or data
            d = equity[0] if equity else None
            out.append({"ticker": d.get("ticker"), "name": d.get("name"), "figi": d.get("figi"),
                        "exchCode": d.get("exchCode")} if d and d.get("ticker") else None)
    return out


def openfigi_map_cusips(http: RateLimitedClient, cusips: list[str]) -> dict[str, dict]:
    """Renvoie {cusip: {ticker, name, figi, exchCode}} pour les CUSIP reconnus (cotation US)."""
    res = openfigi_map(http, [{"idType": "ID_CUSIP", "idValue": c, "exchCode": "US"} for c in cusips])
    return {c: m for c, m in zip(cusips, res) if m}


def sec_ticker_index(http: RateLimitedClient) -> dict[str, dict]:
    """company_tickers.json : {TICKER: {cik, title}}."""
    r = http.get("https://www.sec.gov/files/company_tickers.json")
    r.raise_for_status()
    return {v["ticker"].upper(): {"cik": str(v["cik_str"]), "title": v["title"]} for v in r.json().values()}


def sec_sic(http: RateLimitedClient, cik: str) -> tuple[int | None, str | None]:
    r = http.get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")
    if r.status_code != 200:
        return None, None
    d = r.json()
    try:
        return int(d.get("sic") or 0) or None, d.get("sicDescription")
    except ValueError:
        return None, d.get("sicDescription")


def ecb_rates(http: RateLimitedClient, start: date, currencies: list[str]) -> dict[str, list[tuple[date, float]]]:
    """Taux de référence officiels de la BCE convertis en « 1 unité de devise = x USD ».

    La BCE publie des cours contre l'euro (devise par EUR) : USD/EUR donne directement le taux de l'euro ;
    pour une autre devise X, 1 X = (USD par EUR) / (X par EUR) USD.
    """
    wanted = sorted({c for c in currencies if c not in ("USD", "EUR")} | {"USD"})
    url = (f"https://data-api.ecb.europa.eu/service/data/EXR/D.{'+'.join(wanted)}.EUR.SP00.A"
           f"?startPeriod={start.isoformat()}&format=csvdata")
    r = http.get(url, retries=2)
    if r.status_code != 200:
        log.warning("BCE HTTP %s", r.status_code)
        return {}
    per_eur: dict[date, dict[str, float]] = {}
    for row in csv.DictReader(io.StringIO(r.text)):
        try:
            per_eur.setdefault(date.fromisoformat(row["TIME_PERIOD"]), {})[row["CURRENCY"]] = float(row["OBS_VALUE"])
        except (KeyError, ValueError):
            continue
    out: dict[str, list[tuple[date, float]]] = {}
    for d in sorted(per_eur):
        q = per_eur[d]
        usd = q.get("USD")
        if not usd:
            continue
        out.setdefault("EUR", []).append((d, usd))
        for cur, v in q.items():
            if cur != "USD" and v:
                out.setdefault(cur, []).append((d, usd / v))
    return out


def _ts(d: date) -> int:
    return int(datetime.combine(d, time(), tzinfo=timezone.utc).timestamp())


def yahoo_history(http: RateLimitedClient, symbol: str, start: date, end: date) -> dict | None:
    """{'currency': 'USD', 'closes': [(date, close)], 'splits': [(date, ratio)]} ou None."""
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?period1={_ts(start)}&period2={_ts(end) + 86400}&interval=1d&events=split")
    r = http.get(url, retries=1)
    if r.status_code == 429:
        raise RateLimited("Yahoo Finance")
    if r.status_code != 200:
        return None
    res = (r.json().get("chart") or {}).get("result") or []
    if not res:
        return None
    res = res[0]
    ts = res.get("timestamp") or []
    closes = ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    out = [(datetime.fromtimestamp(t, tz=timezone.utc).date(), float(c)) for t, c in zip(ts, closes) if c is not None]
    splits = []
    for s in ((res.get("events") or {}).get("splits") or {}).values():
        num, den = s.get("numerator") or 0, s.get("denominator") or 0
        if num and den:
            splits.append((datetime.fromtimestamp(s["date"], tz=timezone.utc).date(), num / den))
    currency = (res.get("meta") or {}).get("currency") or "USD"
    if currency == "GBp":  # pence
        out = [(d, c / 100) for d, c in out]
        currency = "GBP"
    return {"currency": currency.upper(), "closes": out, "splits": splits}


def stooq_history(http: RateLimitedClient, ticker: str, start: date, end: date) -> list[tuple[date, float]]:
    """Secours pour les actions US : CSV Date,Open,High,Low,Close,Volume."""
    sym = ticker.lower().replace("-", ".") + ".us"
    try:
        r = http.get(f"https://stooq.com/q/d/l/?s={sym}&i=d&d1={start:%Y%m%d}&d2={end:%Y%m%d}", retries=0)
    except Exception:  # noqa: BLE001 — secours seulement
        return []
    if r.status_code != 200 or not r.text.startswith("Date"):
        return []
    out = []
    for row in csv.DictReader(io.StringIO(r.text)):
        try:
            out.append((date.fromisoformat(row["Date"]), float(row["Close"])))
        except (KeyError, ValueError):
            continue
    return out


def stooq_index(http: RateLimitedClient, symbol: str, start: date, end: date) -> list[tuple[date, float]]:
    """Secours pour les indices (^spx, ^cac, ^dax…)."""
    try:
        r = http.get(f"https://stooq.com/q/d/l/?s={symbol}&i=d&d1={start:%Y%m%d}&d2={end:%Y%m%d}", retries=0)
    except Exception:  # noqa: BLE001
        return []
    if r.status_code != 200 or not r.text.startswith("Date"):
        return []
    out = []
    for row in csv.DictReader(io.StringIO(r.text)):
        try:
            out.append((date.fromisoformat(row["Date"]), float(row["Close"])))
        except (KeyError, ValueError):
            continue
    return out
