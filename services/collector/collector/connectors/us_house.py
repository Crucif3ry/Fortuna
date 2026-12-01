"""STOCK Act — Chambre des représentants : Periodic Transaction Reports (PTR).

Source officielle : House Clerk (disclosures-clerk.house.gov).
  * index annuel : /public_disc/financial-pdfs/{YEAR}FD.zip (XML de tous les dépôts)
  * PTR :          /public_disc/ptr-pdfs/{YEAR}/{DocID}.pdf
Seuls les PTR déposés électroniquement (PDF texte) sont parsés ; les scans papier sont ignorés.
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import date

import pdfplumber

from fortuna_common.db import transaction
from fortuna_common.store import PersonIn, SecurityIn, TransactionIn, insert_transaction, is_ingested, mark_ingested, upsert_person
from fortuna_common.text import normalize_name, title_name

from ..xmlutil import iter_local, parse_xml, text_of
from .base import Connector, parse_date, to_decimal

SOURCE = "us_house"
BASE = "https://disclosures-clerk.house.gov/public_disc"

TX_TYPES = {"P": "BUY", "S": "SELL", "S (partial)": "SELL", "E": "EXCHANGE"}
DATE = r"\d{1,2}/\d{1,2}/\d{4}"
AMOUNT = r"(?:\$[\d,]+(?:\s*-\s*(?:\$[\d,]+)?)?|Over \$[\d,]+|Spouse/DC Over \$[\d,]+)"
ROW_RE = re.compile(
    rf"^(?P<head>.*?)\s+(?P<type>P|S \(partial\)|S|E)\s+(?P<date>{DATE})\s+(?P<notif>{DATE})\s+(?P<amount>{AMOUNT})\s*(?P<tail>.*)$"
)
TICKER_RE = re.compile(r"\(([A-Z][A-Z0-9.\-/]{0,9})\)\s*\[(?P<kind>[A-Z]{2})\]")
KIND_RE = re.compile(r"\[([A-Z]{2})\]")
OWNER_RE = re.compile(r"^(SP|JT|DC)\s+")
NOISE_RE = re.compile(r"^(F\s*S\s*:|S\s*O\s*:|D\s*:|C\s*:|L\s*:|Filing ID|ID Owner|Type|\$200\?|\*|Asset Transaction|Gains >)", re.I)
STOCK_KINDS = {"ST", "EF", "OP", "OI", "PS"}  # actions, ETF, options, ...


def _amount_range(txt: str) -> tuple[float | None, float | None]:
    nums = [float(x.replace(",", "")) for x in re.findall(r"\$([\d,]+)", txt)]
    if not nums:
        return None, None
    if txt.strip().lower().startswith(("over", "spouse")):
        return nums[0], nums[0]
    return nums[0], (nums[1] if len(nums) > 1 else None)


def parse_ptr_text(text: str) -> list[dict]:
    """Extrait les transactions d'un PTR électronique à partir du texte du PDF."""
    lines = [re.sub(r"[\x00-\x08\x0b-\x1f]", "", ln).strip() for ln in text.replace("\x00", "").splitlines()]
    lines = [ln for ln in lines if ln]
    rows: list[dict] = []
    i = 0
    while i < len(lines):
        m = ROW_RE.match(lines[i])
        if not m:
            i += 1
            continue
        head = m.group("head").strip()
        owner = None
        om = OWNER_RE.match(head)
        if om:
            owner, head = om.group(1), head[om.end():]
        amount = m.group("amount").strip()
        asset_parts = [head] if head else []
        tail = m.group("tail").strip()
        if tail:
            asset_parts.append(tail)
        j = i + 1
        # lignes de continuation : fin du nom de l'actif jusqu'au code [XX]
        while j < len(lines) and not ROW_RE.match(lines[j]) and not KIND_RE.search(" ".join(asset_parts)):
            ln = lines[j]
            if NOISE_RE.match(ln):
                break
            if amount.endswith("-"):
                am = re.search(r"\$[\d,]+", ln)
                if am:
                    amount = f"{amount} {am.group(0)}"
                    ln = (ln[:am.start()] + ln[am.end():]).strip()
            if ln:
                asset_parts.append(ln)
            j += 1
        if amount.endswith("-") and j < len(lines):
            am = re.match(r"^\$[\d,]+", lines[j])
            if am:
                amount = f"{amount} {am.group(0)}"
        asset = re.sub(r"\s+", " ", " ".join(asset_parts)).strip()
        tm = TICKER_RE.search(asset)
        km = KIND_RE.search(asset)
        lo, hi = _amount_range(amount)
        rows.append({
            "owner": owner,
            "asset": asset,
            "ticker": tm.group(1).replace("/", ".") if tm else None,
            "kind": km.group(1) if km else None,
            "type": TX_TYPES[m.group("type")],
            "date": parse_date(m.group("date")),
            "notified": parse_date(m.group("notif")),
            "amount_min": lo,
            "amount_max": hi,
            "amount_text": amount,
        })
        i = j
    return rows


def parse_index(xml: bytes) -> list[dict]:
    """Index annuel {YEAR}FD.xml -> dépôts PTR (FilingType = P)."""
    out = []
    for m in iter_local(parse_xml(xml), "Member"):
        if (text_of(m, "FilingType") or "") != "P":
            continue
        out.append({
            "first": text_of(m, "First") or "",
            "last": text_of(m, "Last") or "",
            "prefix": text_of(m, "Prefix") or "",
            "state_dst": text_of(m, "StateDst") or "",
            "year": text_of(m, "Year") or "",
            "filing_date": parse_date(text_of(m, "FilingDate")),
            "doc_id": text_of(m, "DocID") or "",
        })
    return out


def member_person(f: dict) -> PersonIn:
    first = re.sub(r"\s+", " ", f["first"]).strip()
    last = re.sub(r"\s+", " ", f["last"]).strip()
    state = (f["state_dst"] or "")[:2]
    name = title_name(f"{first} {last}")
    return PersonIn(source=SOURCE, external_id=f"{normalize_name(first + ' ' + last)}|{state}", full_name=name,
                    category="politician", country="US", role=f"Représentant ({f['state_dst']})",
                    organization="Chambre des représentants des États-Unis")


class UsHouseConnector(Connector):
    name = SOURCE
    description = "STOCK Act — PTR de la Chambre des représentants (House Clerk)"

    def run(self) -> int:
        years = [int(y) for y in self.env("HOUSE_YEARS", f"{date.today().year - 1},{date.today().year}").split(",") if y.strip()]
        max_docs = self.env_int("HOUSE_MAX_DOCS_PER_RUN", 500)
        n, done = 0, 0
        for year in years:
            r = self.http.get(f"{BASE}/financial-pdfs/{year}FD.zip")
            if r.status_code != 200:
                self.log.warning("Index %s indisponible (HTTP %s)", year, r.status_code)
                continue
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                xml_name = next((x for x in z.namelist() if x.lower().endswith(".xml")), None)
                if not xml_name:
                    continue
                filings = parse_index(z.read(xml_name))
            self.log.info("House %s : %d PTR dans l'index", year, len(filings))
            for f in sorted(filings, key=lambda f: f["filing_date"] or date.min, reverse=True):
                if done >= max_docs:
                    return n
                doc = f["doc_id"]
                with transaction() as c:
                    if is_ingested(c, SOURCE, doc):
                        continue
                # DocID 2xxxxxxx = dépôt électronique ; les autres sont des scans papier non exploitables
                if not doc.startswith("2"):
                    with transaction() as c:
                        mark_ingested(c, SOURCE, doc, "skipped", "PTR papier (scan)")
                    continue
                n += self._ingest_ptr(f, year)
                done += 1
        return n

    def _ingest_ptr(self, f: dict, year: int) -> int:
        doc = f["doc_id"]
        url = f"{BASE}/ptr-pdfs/{year}/{doc}.pdf"
        r = self.http.get(url)
        if r.status_code != 200:
            with transaction() as c:
                mark_ingested(c, SOURCE, doc, "error", f"HTTP {r.status_code}")
            return 0
        try:
            with pdfplumber.open(io.BytesIO(r.content)) as pdf:
                txt = "\n".join(p.extract_text() or "" for p in pdf.pages)
        except Exception as e:  # noqa: BLE001
            with transaction() as c:
                mark_ingested(c, SOURCE, doc, "error", f"PDF illisible : {e}")
            return 0
        rows = parse_ptr_text(txt)
        n = 0
        with transaction() as c:
            pid = upsert_person(c, member_person(f))
            for i, row in enumerate(rows):
                if not row["date"]:
                    continue
                sec = None
                if row["ticker"] and row["kind"] in STOCK_KINDS - {"OP"}:
                    name = re.sub(r"\s*\(.*$", "", row["asset"]).strip() or row["ticker"]
                    sec = SecurityIn(name=name, ticker=row["ticker"], country="US")
                n += insert_transaction(c, pid, SOURCE, TransactionIn(
                    source_ref=f"{doc}:{i}", tx_date=row["date"], tx_type=row["type"], asset_description=row["asset"],
                    security=sec, source_url=url, filed_date=f["filing_date"],
                    amount_min=to_decimal(str(row["amount_min"])) if row["amount_min"] is not None else None,
                    amount_max=to_decimal(str(row["amount_max"])) if row["amount_max"] is not None else None,
                    ownership=row["owner"], raw={"amount": row["amount_text"], "kind": row["kind"]}))
            mark_ingested(c, SOURCE, doc, "ok" if rows else "skipped", f"{len(rows)} transactions")
        return n
