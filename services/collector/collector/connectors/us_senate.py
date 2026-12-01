"""STOCK Act — Sénat : Periodic Transaction Reports via le site officiel eFD.

Source officielle : efdsearch.senate.gov (acceptation des conditions d'usage puis recherche JSON).
Seuls les rapports électroniques (/search/view/ptr/...) sont parsés ; les scans papier sont ignorés.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from lxml import html as lhtml

from fortuna_common.db import transaction
from fortuna_common.store import PersonIn, SecurityIn, TransactionIn, insert_transaction, is_ingested, mark_ingested, upsert_person
from fortuna_common.text import normalize_name, title_name

from .base import Connector, parse_date, to_decimal

SOURCE = "us_senate"
ROOT = "https://efdsearch.senate.gov"
TYPE_MAP = {"purchase": "BUY", "sale (full)": "SELL", "sale (partial)": "SELL", "sale": "SELL", "exchange": "EXCHANGE"}
LINK_RE = re.compile(r'href="(?P<href>/search/view/(?P<kind>ptr|paper)/(?P<id>[0-9a-fA-F-]+)/)"')


def parse_amount(txt: str) -> tuple[str | None, str | None]:
    nums = re.findall(r"\$([\d,]+)", txt or "")
    if not nums:
        return None, None
    return nums[0], (nums[1] if len(nums) > 1 else nums[0])


def parse_ptr_html(content: bytes | str) -> list[dict]:
    """Tableau 'Transactions' d'un PTR électronique du Sénat."""
    doc = lhtml.fromstring(content)
    out = []
    for table in doc.xpath("//table"):
        headers = [re.sub(r"\s+", " ", th.text_content()).strip().lower() for th in table.xpath(".//thead//th")]
        if "transaction date" not in headers or "ticker" not in headers:
            continue
        idx = {h: i for i, h in enumerate(headers)}
        for tr in table.xpath(".//tbody/tr"):
            cells = [re.sub(r"\s+", " ", td.text_content()).strip() for td in tr.xpath("./td")]
            if len(cells) < len(headers):
                continue

            def col(name: str) -> str:
                return cells[idx[name]] if name in idx else ""

            ticker = col("ticker")
            ticker = None if ticker in ("--", "", "N/A") else ticker.split()[0].upper()
            lo, hi = parse_amount(col("amount"))
            out.append({
                "date": parse_date(col("transaction date")),
                "owner": col("owner") or None,
                "ticker": ticker,
                "asset": col("asset name"),
                "asset_type": col("asset type"),
                "type": TYPE_MAP.get(col("type").lower(), "OTHER"),
                "amount_min": lo,
                "amount_max": hi,
                "amount_text": col("amount"),
                "comment": col("comment"),
            })
    return out


class UsSenateConnector(Connector):
    name = SOURCE
    description = "STOCK Act — PTR du Sénat (eFD)"

    def _session(self) -> str:
        """Accepte les conditions d'usage eFD et renvoie le jeton CSRF."""
        r = self.http.get(f"{ROOT}/search/home/")
        m = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', r.text)
        if not m:
            raise RuntimeError("Jeton CSRF eFD introuvable")
        token = m.group(1)
        self.http.post(f"{ROOT}/search/home/", data={"prohibition_agreement": "1", "csrfmiddlewaretoken": token},
                       headers={"Referer": f"{ROOT}/search/home/"})
        return self.http.client.cookies.get("csrftoken") or token

    def run(self) -> int:
        days = self.env_int("SENATE_LOOKBACK_DAYS", 730)
        start = (date.today() - timedelta(days=days)).strftime("%m/%d/%Y")
        csrf = self._session()
        n, offset, page = 0, 0, 100
        while True:
            r = self.http.post(f"{ROOT}/search/report/data/", data={
                "start": str(offset), "length": str(page), "report_types": "[11]", "filer_types": "[]",
                "submitted_start_date": f"{start} 00:00:00", "submitted_end_date": "", "candidate_state": "",
                "senator_state": "", "office_id": "", "first_name": "", "last_name": "",
                "csrfmiddlewaretoken": csrf,
            }, headers={"Referer": f"{ROOT}/search/", "X-CSRFToken": csrf, "X-Requested-With": "XMLHttpRequest"})
            r.raise_for_status()
            data = r.json().get("data", [])
            if not data:
                break
            for first, last, office, link, filed in data:
                n += self._ingest_report(first, last, office, link, filed)
            offset += page
            if offset >= int(r.json().get("recordsFiltered", 0)):
                break
        return n

    def _ingest_report(self, first: str, last: str, office: str, link: str, filed: str) -> int:
        m = LINK_RE.search(link)
        if not m:
            return 0
        rid = m.group("id")
        with transaction() as c:
            if is_ingested(c, SOURCE, rid):
                return 0
            if m.group("kind") == "paper":
                mark_ingested(c, SOURCE, rid, "skipped", "rapport papier (scan)")
                return 0
        url = ROOT + m.group("href")
        r = self.http.get(url, headers={"Referer": f"{ROOT}/search/"})
        if r.status_code != 200:
            with transaction() as c:
                mark_ingested(c, SOURCE, rid, "error", f"HTTP {r.status_code}")
            return 0
        rows = parse_ptr_html(r.content)
        first_c = re.sub(r"\s+", " ", first).strip()
        last_c = re.sub(r"\s+", " ", re.sub(r",.*$", "", last)).strip()
        person = PersonIn(source=SOURCE, external_id=normalize_name(f"{first_c} {last_c}"),
                          full_name=title_name(f"{first_c} {last_c}"), category="politician", country="US",
                          role="Sénateur" if "senator" in office.lower() or not office else office,
                          organization="Sénat des États-Unis")
        n = 0
        with transaction() as c:
            pid = upsert_person(c, person)
            for i, row in enumerate(rows):
                if not row["date"]:
                    continue
                is_stock = "stock" in row["asset_type"].lower() or row["asset_type"] == ""
                sec = SecurityIn(name=row["asset"] or row["ticker"], ticker=row["ticker"], country="US") \
                    if row["ticker"] and is_stock else None
                n += insert_transaction(c, pid, SOURCE, TransactionIn(
                    source_ref=f"{rid}:{i}", tx_date=row["date"], tx_type=row["type"],
                    asset_description=row["asset"] or row["ticker"] or "?", security=sec, source_url=url,
                    filed_date=parse_date(filed), amount_min=to_decimal(row["amount_min"]),
                    amount_max=to_decimal(row["amount_max"]), ownership=row["owner"],
                    raw={"asset_type": row["asset_type"], "amount": row["amount_text"], "comment": row["comment"]}))
            mark_ingested(c, SOURCE, rid, "ok", f"{len(rows)} transactions")
        return n
