"""SEC Form 13F-HR : portefeuilles trimestriels des gestionnaires > 100 M$ (Buffett, Burry, Ackman...).

Source officielle : EDGAR (data.sec.gov / www.sec.gov/Archives), gratuite, sans clé.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from fortuna_common.db import transaction
from fortuna_common.store import HoldingIn, SecurityIn, insert_holding, is_ingested, mark_ingested, upsert_person

from .. import edgar
from ..registry import load_registry, person_for
from ..xmlutil import iter_local, parse_xml, text_of
from .base import Connector, parse_date, to_decimal

SOURCE = "sec_13f"
# À partir du 3 janvier 2023 la colonne <value> est en dollars (avant : en milliers de dollars)
DOLLAR_VALUES_SINCE = date(2023, 1, 3)


@dataclass
class InfoRow:
    issuer: str
    title: str
    cusip: str
    value: Decimal
    shares: Decimal


def parse_info_table(xml: bytes, filing_date: date) -> list[InfoRow]:
    """Parse la table d'information 13F et agrège les lignes par CUSIP (actions uniquement, hors options)."""
    root = parse_xml(xml)
    mult = Decimal(1) if filing_date >= DOLLAR_VALUES_SINCE else Decimal(1000)
    agg: dict[str, InfoRow] = {}
    for row in iter_local(root, "infoTable"):
        if text_of(row, "putCall"):
            continue  # options : exclues du portefeuille actions
        amt_type = (text_of(row, "shrsOrPrnAmt", "sshPrnamtType") or "SH").upper()
        if amt_type != "SH":
            continue  # montants en principal (obligations)
        cusip = (text_of(row, "cusip") or "").upper()
        value = to_decimal(text_of(row, "value")) or Decimal(0)
        shares = to_decimal(text_of(row, "shrsOrPrnAmt", "sshPrnamt")) or Decimal(0)
        if not cusip:
            continue
        cur = agg.get(cusip)
        if cur:
            cur.value += value * mult
            cur.shares += shares
        else:
            agg[cusip] = InfoRow(text_of(row, "nameOfIssuer") or cusip, text_of(row, "titleOfClass") or "",
                                 cusip, value * mult, shares)
    rows = sorted(agg.values(), key=lambda r: r.value, reverse=True)
    # Certains déposants déclarent encore en milliers après 2023 : prix implicite médian < 1 $ => x1000
    if mult == 1:
        implied = sorted(r.value / r.shares for r in rows if r.shares > 0 and r.value > 0)
        if implied and implied[len(implied) // 2] < 1:
            for r in rows:
                r.value *= 1000
    return rows


def pick_info_table(files: list[str]) -> str | None:
    """Dans un dépôt 13F, le fichier XML qui n'est pas primary_doc.xml est la table d'information."""
    xmls = [f for f in files if f.lower().endswith(".xml") and f.lower() != "primary_doc.xml"]
    for f in xmls:
        if "info" in f.lower() or "table" in f.lower():
            return f
    return xmls[0] if xmls else None


class Sec13FConnector(Connector):
    name = SOURCE
    description = "SEC 13F-HR (EDGAR) — gestionnaires et fonds suivis dans registry.yaml"

    def run(self) -> int:
        quarters = self.env_int("SEC_13F_QUARTERS", 8)
        inserted = 0
        for entry in load_registry():
            cfg = entry.sources.get(SOURCE)
            if cfg is None:
                continue
            cik = cfg.get("cik") or edgar.resolve_cik(self.http, cfg.get("edgar_name", entry.name), "13F-HR")
            if not cik:
                continue
            try:
                inserted += self._ingest_filer(entry, str(cik), quarters)
            except Exception:  # noqa: BLE001 — un déposant en erreur ne bloque pas les autres
                self.log.exception("13F %s (CIK %s) en erreur", entry.name, cik)
        return inserted

    def _ingest_filer(self, entry, cik: str, quarters: int) -> int:
        fl = [f for f in edgar.filings(self.http, cik, {"13F-HR"}, include_older=quarters > 12)]
        # un seul dépôt par trimestre (le plus récent si plusieurs)
        by_period: dict[str, dict] = {}
        for f in sorted(fl, key=lambda f: f["filing_date"]):
            by_period[f["report_date"] or f["filing_date"]] = f
        latest = sorted(by_period.items(), reverse=True)[:quarters]
        n = 0
        for period, f in latest:
            acc = f["accession"]
            with transaction() as c:
                if is_ingested(c, SOURCE, acc):
                    continue
            files = edgar.filing_index(self.http, cik, acc)
            table = pick_info_table(files)
            if not table:
                with transaction() as c:
                    mark_ingested(c, SOURCE, acc, "skipped", "table d'information introuvable")
                continue
            base = edgar.archive_url(cik, acc)
            r = self.http.get(base + table)
            r.raise_for_status()
            filed = parse_date(f["filing_date"])
            as_of = parse_date(period) or filed
            rows = parse_info_table(r.content, filed)
            with transaction() as c:
                pid = upsert_person(c, person_for(entry))
                for i, row in enumerate(rows):
                    sec = SecurityIn(name=row.issuer.title(), cusip=row.cusip, country="US", currency="USD")
                    n += insert_holding(c, pid, SOURCE, HoldingIn(
                        source_ref=acc, line_no=i, as_of_date=as_of, filed_date=filed,
                        asset_description=f"{row.issuer} {row.title}".strip(), security=sec,
                        shares=row.shares, value=row.value, currency="USD", source_url=base,
                        raw={"cusip": row.cusip, "title": row.title}))
                mark_ingested(c, SOURCE, acc, "ok", f"{len(rows)} lignes")
            self.log.info("13F %s %s : %d lignes", entry.name, period, len(rows))
        return n


