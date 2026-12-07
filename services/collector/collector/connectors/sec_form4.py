"""SEC Form 4 : transactions d'initiés des dirigeants (Musk, Bezos, Zuckerberg...).

Source officielle : EDGAR. Le XML brut du formulaire est parsé (ownershipDocument).
"""
from __future__ import annotations

import re
from datetime import date

from fortuna_common.db import transaction
from fortuna_common.store import SecurityIn, TransactionIn, insert_transaction, is_ingested, mark_ingested, upsert_person

from .. import edgar
from ..registry import load_registry, person_for
from ..xmlutil import find, iter_local, parse_xml, text_of
from .base import Connector, parse_date, to_decimal

SOURCE = "sec_form4"

# Codes de transaction Form 4 -> type normalisé
CODE_MAP = {
    "P": "BUY", "S": "SELL", "A": "GRANT", "M": "EXERCISE", "X": "EXERCISE", "C": "EXERCISE",
    "G": "GIFT", "F": "OTHER", "D": "SELL", "J": "OTHER", "W": "OTHER", "I": "OTHER", "L": "OTHER",
}


def raw_xml_path(primary_document: str) -> str:
    """'xslF345X05/wf-form4_1.xml' -> 'wf-form4_1.xml' (le préfixe xsl correspond au rendu HTML)."""
    parts = primary_document.split("/")
    return parts[-1] if len(parts) > 1 and parts[0].lower().startswith("xsl") else primary_document


PLAN_RE = re.compile(r"10b5\s*-\s*1", re.I)


def planned_flags(root) -> tuple[bool, set[str]]:
    """Plan de cession programmé (règle 10b5-1) : case `aff10b5One` du formulaire (depuis avril 2023) et notes de bas
    de page qui le mentionnent. Renvoie (case cochée, identifiants des notes citant 10b5-1)."""
    box = (text_of(root, "aff10b5One") or "").strip().lower() in ("1", "true", "y", "yes")
    notes = {fn.get("id") for fn in iter_local(root, "footnote") if fn.get("id") and PLAN_RE.search("".join(fn.itertext()))}
    return box, notes


def is_planned(tx, box: bool, notes: set[str]) -> bool:
    """Une opération relève d'un plan 10b5-1 si elle cite une note qui le mentionne ; case cochée sans aucune note
    explicite : toutes les opérations du formulaire sont considérées programmées (prudent)."""
    refs = {n.get("id") for n in iter_local(tx, "footnoteId")}
    if refs & notes:
        return True
    return box and not notes


def parse_form4(xml: bytes, accession: str) -> list[dict]:
    """Renvoie les transactions non dérivées (actions) d'un Form 4."""
    root = parse_xml(xml)
    box, notes = planned_flags(root)
    issuer = find(root, "issuer")
    ticker = (text_of(issuer, "issuerTradingSymbol") or "").upper().strip() or None
    if ticker in ("NONE", "N/A"):
        ticker = None
    issuer_name = text_of(issuer, "issuerName") or ticker or "?"
    issuer_cik = text_of(issuer, "issuerCik")
    out = []
    table = find(root, "nonDerivativeTable")
    if table is None:
        return out
    for i, tx in enumerate(iter_local(table, "nonDerivativeTransaction")):
        code = text_of(tx, "transactionCoding", "transactionCode") or ""
        ad = text_of(tx, "transactionAmounts", "transactionAcquiredDisposedCode", "value")
        tx_type = CODE_MAP.get(code.upper(), "OTHER")
        out.append({
            "ref": f"{accession}:{i}",
            "date": parse_date(text_of(tx, "transactionDate", "value")),
            "code": code,
            "type": tx_type,
            "acquired": (ad or "").upper() == "A",
            "shares": to_decimal(text_of(tx, "transactionAmounts", "transactionShares", "value")),
            "price": to_decimal(text_of(tx, "transactionAmounts", "transactionPricePerShare", "value")),
            "after": to_decimal(text_of(tx, "postTransactionAmounts", "sharesOwnedFollowingTransaction", "value")),
            "ownership": text_of(tx, "ownershipNature", "directOrIndirectOwnership", "value"),
            "nature": text_of(tx, "ownershipNature", "natureOfOwnership", "value"),
            "title": text_of(tx, "securityTitle", "value") or "Common Stock",
            "ticker": ticker,
            "issuer": issuer_name,
            "issuer_cik": issuer_cik,
            "planned": is_planned(tx, box, notes),
        })
    return out


class SecForm4Connector(Connector):
    name = SOURCE
    description = "SEC Form 4 (EDGAR) — dirigeants suivis dans registry.yaml"

    def run(self) -> int:
        since = parse_date(self.env("FORM4_SINCE", "2023-01-01")) or date(2023, 1, 1)
        max_filings = self.env_int("FORM4_MAX_FILINGS", 400)
        n = 0
        for entry in load_registry():
            cfg = entry.sources.get(SOURCE)
            if not cfg or not cfg.get("cik"):
                continue
            try:
                n += self._ingest_owner(entry, str(cfg["cik"]), since, max_filings)
            except Exception:  # noqa: BLE001
                self.log.exception("Form 4 %s en erreur", entry.name)
        return n

    def _ingest_owner(self, entry, cik: str, since: date, max_filings: int) -> int:
        fl = [f for f in edgar.filings(self.http, cik, {"4", "4/A"}) if parse_date(f["filing_date"]) >= since]
        n = 0
        for f in fl[:max_filings]:
            acc = f["accession"]
            with transaction() as c:
                if is_ingested(c, SOURCE, acc):
                    continue
            # le Form 4 est archivé sous le CIK de l'émetteur ET du déclarant : l'URL via le déclarant suffit
            url = edgar.archive_url(cik, acc) + raw_xml_path(f["primary_document"])
            r = self.http.get(url)
            if r.status_code != 200:
                with transaction() as c:
                    mark_ingested(c, SOURCE, acc, "error", f"HTTP {r.status_code}")
                continue
            rows = parse_form4(r.content, acc)
            with transaction() as c:
                pid = upsert_person(c, person_for(entry))
                for row in rows:
                    if not row["date"]:
                        continue
                    sec = SecurityIn(name=row["issuer"], ticker=row["ticker"], cik=row["issuer_cik"], country="US") \
                        if row["ticker"] else None
                    tx_type = row["type"]
                    n += insert_transaction(c, pid, SOURCE, TransactionIn(
                        source_ref=row["ref"], tx_date=row["date"], tx_type=tx_type,
                        asset_description=f"{row['issuer']} — {row['title']}", security=sec,
                        source_url=url, filed_date=parse_date(f["filing_date"]), shares=row["shares"],
                        price=row["price"] if row["price"] else None, shares_after=row["after"],
                        ownership=row["ownership"], is_planned=row["planned"],
                        raw={"code": row["code"], "acquired": row["acquired"], "nature": row["nature"],
                             "plan_10b5_1": row["planned"]}))
                mark_ingested(c, SOURCE, acc, "ok", f"{len(rows)} lignes")
        return n
