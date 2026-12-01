"""France — AMF : déclarations des transactions des dirigeants (art. 19 MAR). EXPÉRIMENTAL.

Source officielle : base BDIF de l'AMF (bdif.amf-france.org). Chaque déclaration est un PDF au format
normalisé (« NATURE DE LA TRANSACTION », « DATE DE LA TRANSACTION », « INFORMATIONS AGREGEES »...).
Le parseur PDF suit ce format réglementaire ; les URL de l'API de listing sont configurables
(AMF_LIST_URL / AMF_DOC_URL) car l'AMF ne documente pas publiquement ce point d'entrée.
Désactivé par défaut : ajouter `fr_amf` à SOURCES pour l'activer.
"""
from __future__ import annotations

import io
import re
from datetime import date
from decimal import Decimal
from typing import Any, Iterator
from urllib.parse import quote

import pdfplumber

from fortuna_common.db import transaction
from fortuna_common.store import PersonIn, SecurityIn, TransactionIn, insert_transaction, is_ingested, mark_ingested, upsert_person
from fortuna_common.text import normalize_name, title_name

from ..companies import match_company
from .base import Connector, to_decimal

SOURCE = "fr_amf"
NATURE = {"acquisition": "BUY", "cession": "SELL", "souscription": "BUY", "exercice": "EXERCISE",
          "attribution": "GRANT", "donation": "GIFT", "don": "GIFT", "nantissement": "OTHER"}


def _field(block: str, label: str) -> str | None:
    m = re.search(rf"{label}\s*:\s*(.+)", block, re.I)
    return m.group(1).strip() if m else None


def _num(v: str | None) -> Decimal | None:
    if not v:
        return None
    m = re.search(r"[\d\s.,]+", v)
    if not m:
        return None
    s = m.group(0).replace(" ", "").replace(" ", "")
    if "," in s and "." not in s:
        s = s.replace(",", ".")
    return to_decimal(s.replace(",", ""))


def parse_declaration_text(text: str) -> dict:
    """Parse une déclaration de dirigeant AMF (texte extrait du PDF)."""
    t = re.sub(r"[ \t]+", " ", text)
    who = _field(t, r"NOM\s*/\s*FONCTION DE LA PERSONNE[^:]*") or ""
    linked = re.search(r"li[ée]e?\s+[àa]\s+([^,]+),\s*(.+)", who, re.I)
    if linked:
        name, function = linked.group(1).strip(), linked.group(2).strip()
    else:
        parts = who.split(",", 1)
        name, function = parts[0].strip(), (parts[1].strip() if len(parts) > 1 else None)
    issuer_block = t.split("COORDONNEES DE L'EMETTEUR", 1)[-1] if "COORDONNEES DE L'EMETTEUR" in t.upper() else t
    issuer = _field(issuer_block, r"NOM")
    txs = []
    for block in re.split(r"DETAIL DE LA TRANSACTION", t, flags=re.I)[1:]:
        nature = (_field(block, r"NATURE DE LA TRANSACTION") or "").lower()
        dm = re.search(r"DATE DE LA TRANSACTION\s*:\s*(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})", block, re.I)
        agg = block.split("INFORMATIONS AGREGEES", 1)[-1]
        price = _num(_field(agg, r"PRIX"))
        volume = _num(_field(agg, r"VOLUME"))
        currency = "USD" if re.search(r"dollar|USD", _field(agg, r"PRIX") or "", re.I) else "EUR"
        tx_date = None
        if dm:
            v = dm.group(1)
            tx_date = date.fromisoformat(v) if "-" in v else date(int(v[6:]), int(v[3:5]), int(v[:2]))
        txs.append({
            "instrument": _field(block, r"DESCRIPTION DE L'INSTRUMENT FINANCIER") or "Action",
            "isin": (_field(block, r"CODE D'IDENTIFICATION DE L'INSTRUMENT FINANCIER") or "")[:12] or None,
            "type": next((v for k, v in NATURE.items() if nature.startswith(k)), "OTHER"),
            "nature": nature,
            "date": tx_date,
            "price": price,
            "volume": volume,
            "currency": currency,
        })
    return {"name": name, "function": function, "issuer": issuer, "transactions": txs}


def _pdf_refs(obj: Any) -> Iterator[tuple[str, str]]:
    """Parcourt la réponse JSON de listing et renvoie (id, chemin) des documents PDF."""
    if isinstance(obj, dict):
        ident = str(obj.get("numero") or obj.get("id") or "")
        for k, v in obj.items():
            if isinstance(v, str) and v.lower().endswith(".pdf") and ("path" in k.lower() or "url" in k.lower()):
                yield (ident or v, v)
            else:
                yield from _pdf_refs(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _pdf_refs(v)


class FrAmfConnector(Connector):
    name = SOURCE
    description = "AMF — déclarations des dirigeants (expérimental)"

    def run(self) -> int:
        list_url = self.env("AMF_LIST_URL", "https://bdif.amf-france.org/back/api/v1/informations?"
                                            "TypesInformation=DD&RechercheTexte={q}&From=0&Size=50")
        doc_url = self.env("AMF_DOC_URL", "https://bdif.amf-france.org/back/api/v1/documents/{path}")
        companies = [c.strip() for c in self.env("AMF_COMPANIES", "LVMH,KERING,HERMES,L'OREAL,TOTALENERGIES").split(",") if c.strip()]
        n = 0
        for company in companies:
            r = self.http.get(list_url.format(q=quote(company)), headers={"Accept": "application/json"})
            if r.status_code != 200 or "json" not in r.headers.get("content-type", ""):
                self.log.warning("AMF : listing indisponible pour %s (HTTP %s)", company, r.status_code)
                continue
            for ident, path in _pdf_refs(r.json()):
                with transaction() as c:
                    if is_ingested(c, SOURCE, ident):
                        continue
                url = path if path.startswith("http") else doc_url.format(path=path.lstrip("/"))
                n += self._ingest(ident, url)
        return n

    def _ingest(self, ident: str, url: str) -> int:
        r = self.http.get(url)
        if r.status_code != 200:
            with transaction() as c:
                mark_ingested(c, SOURCE, ident, "error", f"HTTP {r.status_code}")
            return 0
        with pdfplumber.open(io.BytesIO(r.content)) as pdf:
            txt = "\n".join(p.extract_text() or "" for p in pdf.pages)
        d = parse_declaration_text(txt)
        n = 0
        with transaction() as c:
            if not d["name"] or not d["transactions"]:
                mark_ingested(c, SOURCE, ident, "skipped", "format non reconnu")
                return 0
            pid = upsert_person(c, PersonIn(source=SOURCE, external_id=normalize_name(d["name"]),
                                            full_name=title_name(d["name"]), category="executive", country="FR",
                                            role=d["function"], organization=d["issuer"]))
            sec = match_company(d["issuer"] or "")
            for i, t in enumerate(d["transactions"]):
                if not t["date"]:
                    continue
                if sec and t["isin"]:
                    sec.isin = t["isin"]
                n += insert_transaction(c, pid, SOURCE, TransactionIn(
                    source_ref=f"{ident}:{i}", tx_date=t["date"], tx_type=t["type"],
                    asset_description=f"{d['issuer']} — {t['instrument']}",
                    security=sec if t["instrument"].lower().startswith("action") else None,
                    source_url=url, shares=t["volume"], price=t["price"], currency=t["currency"],
                    raw={"nature": t["nature"], "isin": t["isin"]}))
            mark_ingested(c, SOURCE, ident, "ok", f"{len(d['transactions'])} transactions")
        return n
