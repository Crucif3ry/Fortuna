"""États-Unis — OGE : Periodic Transaction Reports (formulaire 278-T) du Président et des hauts responsables
de l'exécutif (vice-président, ministres, ambassadeurs…).

Source officielle : Office of Government Ethics, base « Officials' Individual Disclosures »
(API JSON extapps2.oge.gov/201/Presiden.nsf/API.xsp/v3/rest + PDF des 278-T).
Les rapports du Président sont des scans OCR : le parseur tolère les erreurs (« salo », « 9/1812026 »…),
rattache les montants aux fourchettes officielles et valide les dates.
"""
from __future__ import annotations

import io
import re
from datetime import date
from decimal import Decimal

import pdfplumber

from fortuna_common.db import transaction
from fortuna_common.store import PersonIn, TransactionIn, insert_transaction, is_ingested, mark_ingested, upsert_person
from fortuna_common.text import normalize_name

from .base import Connector, parse_date

SOURCE = "us_oge"
API = "https://extapps2.oge.gov/201/Presiden.nsf/API.xsp/v3/rest"

# Fourchettes officielles du formulaire 278-T (bornes basses / hautes)
BRACKETS = [(1001, 15000), (15001, 50000), (50001, 100000), (100001, 250000), (250001, 500000),
            (500001, 1000000), (1000001, 5000000), (5000001, 25000000), (25000001, 50000000), (50000001, None)]
LINE_RE = re.compile(
    r"^(?P<num>\d{1,4})\s*[.,]?\s+(?P<body>.+?)\s+"
    r"[,.;]?(?P<date>\d{1,2}\s*[/1lI|,]\s*\d{1,2}\s*[/1lI|,]?\s*\d{2,4})\s+(?P<notif>[YV][eoa][s5]|N[o0])\b\s*(?P<amount>.*)$")


def classify(token: str) -> str:
    """Un 278-T ne connaît que Purchase / Sale (partial) / Exchange. L'OCR abîme surtout « Purchase »
    (« ourchaso », « lourt:haoo »…) alors que « Sale » reste reconnaissable (« salo », « sole », « solo »)."""
    t = re.sub(r"[^a-z]", "", token.lower())
    if "partial" in t or t.startswith("s"):
        return "SELL"
    if "xch" in t:
        return "EXCHANGE"
    if len(t) >= 4:
        return "BUY"
    return "OTHER"


def parse_ocr_date(raw: str, lo: date, hi: date) -> date | None:
    """Essaie tous les découpages mois/jour/année (les « / » sont souvent lus comme des « 1 » par l'OCR)
    et garde la date valide dans la période du rapport, en préférant les vrais séparateurs « / »."""
    s = re.sub(r"\s+", "", raw)
    best: tuple[int, date] | None = None
    for ml in (1, 2):
        for s1 in (1, 0):
            for dl in (1, 2):
                for s2 in (1, 0):
                    for yl in (4, 2):
                        if ml + s1 + dl + s2 + yl != len(s):
                            continue
                        m, a = s[:ml], s[ml:ml + s1]
                        d = s[ml + s1:ml + s1 + dl]
                        b = s[ml + s1 + dl:ml + s1 + dl + s2]
                        y = s[ml + s1 + dl + s2:]
                        if not (m.isdigit() and d.isdigit() and y.isdigit()):
                            continue
                        if (a and a not in "/1lI|,") or (b and b not in "/1lI|,"):
                            continue
                        year = int(y) + (2000 if yl == 2 else 0)
                        try:
                            cand = date(year, int(m), int(d))
                        except ValueError:
                            continue
                        if not (lo <= cand <= hi):
                            continue
                        score = (a == "/") + (b == "/")
                        if best is None or score > best[0]:
                            best = (score, cand)
    return best[1] if best else None


def snap_amount(raw: str) -> tuple[int | None, int | None]:
    """'$1 001 -$15,000' / 'S1 ,000.001 -$5,000,000' / 'Over $50,000,000' -> bornes officielles."""
    if re.search(r"over", raw, re.I):
        return BRACKETS[-1]
    parts = re.split(r"[-•–~]", raw.replace("S", "$"))
    digits = re.sub(r"\D", "", parts[0]) if parts else ""
    if not digits:
        return None, None
    low = int(digits)
    return min(BRACKETS, key=lambda b: abs(b[0] - low) / b[0])


def parse_278t(text: str, filed: date) -> list[dict]:
    lo, hi = date(filed.year - 2, 1, 1), filed
    out = []
    for ln in text.splitlines():
        m = LINE_RE.match(ln.strip())
        if not m:
            continue
        body = m.group("body").split()
        if len(body) < 2:
            continue
        tx_date = parse_ocr_date(m.group("date"), lo, hi)
        lo_amt, hi_amt = snap_amount(m.group("amount"))
        if not tx_date or lo_amt is None:
            continue
        desc = re.sub(r"[^\w&.,'()\- /%]", "", " ".join(body[:-1])).strip(" .,-")
        kind = classify(body[-1]) if "partial" not in body[-1].lower() else "SELL"
        if kind == "OTHER" and len(body) > 2 and body[-2].lower().startswith("sal"):
            kind = "SELL"
        out.append({"line": int(m.group("num")), "description": desc, "type": kind, "date": tx_date,
                    "amount_min": lo_amt, "amount_max": hi_amt, "late": m.group("notif").lower()[0] in "yv"})
    return out


def display_name(oge_name: str) -> str:
    """'Trump, Donald J' -> 'Donald J. Trump'."""
    if "," not in oge_name:
        return oge_name.strip()
    last, first = [p.strip() for p in oge_name.split(",", 1)]
    first = " ".join(w + "." if len(w) == 1 else w for w in first.split())
    return f"{first} {last.title() if last.isupper() else last}"


class UsOgeConnector(Connector):
    name = SOURCE
    description = "États-Unis — OGE 278-T (Président, vice-président, ministres…)"

    def _records(self) -> list[dict]:
        out, start = [], 0
        while True:
            r = self.http.get(API, params={"draw": 1, "start": start, "length": 100, "search[value]": "278 Transaction"})
            r.raise_for_status()
            d = r.json()
            for x in d.get("data", []):
                link = re.search(r"href='([^']+\.pdf)'", x.get("type", ""), re.I)
                if link and "278 Transaction" in x.get("type", ""):
                    out.append({**x, "url": link.group(1).replace("\\/", "/")})
            start += 100
            if start >= int(d.get("recordsFiltered", 0)):
                break
        return out

    def run(self) -> int:
        since = parse_date(self.env("OGE_SINCE", "2025-01-20")) or date(2025, 1, 20)
        max_docs = self.env_int("OGE_MAX_DOCS_PER_RUN", 80)
        priority = [p.strip().lower() for p in self.env("OGE_PRIORITY", "Trump, Donald J;Vance, JD").split(";") if p.strip()]
        recs = [r for r in self._records() if (parse_date(r["docDate"][:10]) or date.min) >= since]
        # personnes prioritaires d'abord, puis les dépôts les plus récents
        recs = [r for r in recs if any(r["name"].lower().startswith(p) for p in priority)] + \
            sorted([r for r in recs if not any(r["name"].lower().startswith(p) for p in priority)],
                   key=lambda r: r["docDate"], reverse=True)
        self.log.info("OGE : %d rapports 278-T téléchargeables depuis %s", len(recs), since)
        n = done = 0
        for rec in recs:
            if done >= max_docs:
                break
            with transaction() as c:
                if is_ingested(c, SOURCE, rec["url"]):
                    continue
            done += 1
            n += self._ingest(rec)
        return n

    def _ingest(self, rec: dict) -> int:
        r = self.http.get(rec["url"])
        if r.status_code != 200 or not r.content.startswith(b"%PDF"):
            with transaction() as c:
                mark_ingested(c, SOURCE, rec["url"], "error", f"HTTP {r.status_code}")
            return 0
        try:
            with pdfplumber.open(io.BytesIO(r.content)) as pdf:
                text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        except Exception as e:  # noqa: BLE001
            with transaction() as c:
                mark_ingested(c, SOURCE, rec["url"], "error", f"PDF illisible : {e}")
            return 0
        filed = parse_date(rec["docDate"][:10]) or date.today()
        rows = parse_278t(text, filed)
        n = 0
        with transaction() as c:
            if not rows:
                mark_ingested(c, SOURCE, rec["url"], "skipped", "aucune ligne reconnue (scan illisible ?)")
                return 0
            pid = upsert_person(c, PersonIn(source=SOURCE, external_id=normalize_name(rec["name"]),
                                            full_name=display_name(rec["name"]), category="politician", country="US",
                                            role=rec.get("title"), organization=rec.get("agency")))
            ref = re.sub(r"\W+", "", rec["url"].split("/$FILE/")[0][-40:])
            for row in rows:
                n += insert_transaction(c, pid, SOURCE, TransactionIn(
                    source_ref=f"{ref}:{row['line']}:{row['date']}", tx_date=row["date"], tx_type=row["type"],
                    asset_description=row["description"], source_url=rec["url"], filed_date=filed,
                    amount_min=Decimal(row["amount_min"]),
                    amount_max=Decimal(row["amount_max"]) if row["amount_max"] else None,
                    raw={"late_notification": row["late"], "ocr": True}))
            mark_ingested(c, SOURCE, rec["url"], "ok", f"{len(rows)} transactions")
        return n
