"""Allemagne — BaFin : déclarations des opérations des dirigeants (« Directors' Dealings », art. 19 MAR).

Source officielle : base publique de la BaFin (portal.mvp.bafin.de/database/DealingsInfo), export CSV par
initiale de l'émetteur. Chaque ligne donne le déclarant, sa fonction, l'ISIN, la nature de l'opération,
le prix moyen et le volume agrégé (en devise).
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import string
from collections import Counter
import os
from datetime import datetime
from decimal import Decimal

from sqlalchemy import text

from fortuna_common.db import transaction
from fortuna_common.store import PersonIn, SecurityIn, TransactionIn, insert_transaction, upsert_person
from fortuna_common.text import normalize_name

from ..companies import match_company
from .base import Connector, to_decimal

SOURCE = "de_bafin"
ROOT = "https://portal.mvp.bafin.de/database/DealingsInfo"
EXPORT = ROOT + "/sucheForm.do?d-4000784-e=1&emittentName={q}&6578706f7274=1"

TYPE_MAP = {"kauf": "BUY", "verkauf": "SELL", "zeichnung": "BUY", "schenkung": "GIFT", "ausübung": "EXERCISE",
            "ausuebung": "EXERCISE", "zuteilung": "GRANT", "erwerb": "BUY", "veräußerung": "SELL"}
ROLE_MAP = {"vorstand": "Directoire", "aufsichtsrat": "Conseil de surveillance", "in enger beziehung":
            "Personne étroitement liée", "sonstige führungsperson": "Dirigeant", "verwaltungsrat":
            "Conseil d'administration", "geschäftsführer": "Gérant", "persönlich haftender gesellschafter":
            "Associé commandité"}
ENTITY_RE = re.compile(r"\b(gmbh|ag|kg|kgaa|se|mbh|ug|gbr|ohg|stiftung|holding|verwaltung\w*|beteiligung\w*|"
                       r"vermögensverwaltung|trust|foundation|ltd|limited|llc|inc|s\.?a\.?|b\.?v\.?|n\.?v\.?|"
                       r"invest\w*|capital|partners|fund|e\.v\.)\b", re.I)
TITLES = re.compile(r"\b(dr\.?|prof\.?|dipl\.?-?\w*\.?|ing\.?|mag\.?)\s*", re.I)


# Émetteurs du DAX 40 (tickers de companies_eu.yaml) : seuls les dirigeants des grandes valeurs allemandes sont suivis
# (BAFIN_DAX_ONLY=false pour tout collecter) ; market.jobs.curate_germany garde ensuite les 10 profils les plus marquants.
DAX40 = {"ADS", "ALV", "BAS", "BAYN", "BEI", "BMW", "BNR", "CBK", "CON", "DB1", "DBK", "DHL", "DTE", "DTG", "ENR", "EOAN",
         "FME", "FRE", "G1A", "G24", "HEI", "HEN3", "HNR1", "IFX", "MBG", "MRK", "MTX", "MUV2", "P911", "PAH3", "QIA",
         "RHM", "RWE", "SAP", "SHL", "SIE", "SY1", "VNA", "VOW3", "ZAL"}
DAX_ONLY = os.environ.get("BAFIN_DAX_ONLY", "true").lower() == "true"


def is_dax40(issuer: str | None) -> bool:
    sec = match_company(issuer or "")
    return bool(sec and sec.country == "DE" and sec.ticker in DAX40)


def de_number(v: str | None) -> tuple[Decimal | None, str | None]:
    """'1.499.999,00 EUR' -> (Decimal('1499999.00'), 'EUR')."""
    if not v or not v.strip():
        return None, None
    m = re.match(r"\s*([\d.]+(?:,\d+)?)\s*([A-Z]{3})?", v)
    if not m:
        return None, None
    return to_decimal(m.group(1).replace(".", "").replace(",", ".")), m.group(2)


def person_name(raw: str) -> tuple[str, bool]:
    """'Busch, Dr. Roland' -> ('Roland Busch', False) ; 'Erich Sixt Vermögensverwaltung GmbH' -> (…, True)."""
    raw = re.sub(r"\s+", " ", raw).strip()
    if ENTITY_RE.search(raw):
        return raw, True
    if "," in raw:
        last, first = [p.strip(" -.,;") for p in raw.split(",", 1)]
        raw = f"{first} {last}"
    return TITLES.sub("", raw).strip(" -.,;"), False


def parse_export(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")), delimiter=";")
    rows, seen = [], Counter()
    for r in reader:
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        if not r.get("Emittent") or not r.get("Meldepflichtiger"):
            continue
        price, cur = de_number(r.get("Durchschnittspreis"))
        volume, vcur = de_number(r.get("Aggregiertes Volumen"))
        try:
            tx_date = datetime.strptime(r.get("Datum des Geschäfts", ""), "%d.%m.%Y").date()
        except ValueError:
            continue
        key = "|".join(r.get(k, "") for k in ("ISIN", "Meldepflichtiger", "Art des Geschäfts", "Datum des Geschäfts",
                                              "Durchschnittspreis", "Aggregiertes Volumen", "Datum der Aktivierung"))
        seen[key] += 1  # lignes strictement identiques : on garde chaque occurrence
        name, entity = person_name(r["Meldepflichtiger"])
        kind = r.get("Art des Geschäfts", "").lower()
        rows.append({
            "ref": hashlib.sha1(f"{key}#{seen[key]}".encode()).hexdigest()[:20],
            "issuer": r["Emittent"], "isin": r.get("ISIN") or None, "bafin_id": r.get("Bafin-ID"),
            "person": name, "is_entity": entity, "position": r.get("Position / Status", ""),
            "instrument": r.get("Art des Instruments", ""), "kind": r.get("Art des Geschäfts", ""),
            "type": next((v for k, v in TYPE_MAP.items() if kind.startswith(k)), "OTHER"),
            "price": price, "volume": volume, "currency": (cur or vcur or "EUR"), "date": tx_date,
            "notified": r.get("Mitteilungsdatum"), "venue": r.get("Ort des Geschäfts") or None,
        })
    return rows


class DeBafinConnector(Connector):
    name = SOURCE
    description = "Allemagne — BaFin, opérations des dirigeants (Directors' Dealings)"

    def run(self) -> int:
        self.http.get(ROOT + "/")  # cookie de session
        n = 0
        for q in list(string.ascii_uppercase) + list("0123456789"):
            self.http.get(f"{ROOT}/sucheForm.do", params={"emittentName": q})
            r = self.http.get(EXPORT.format(q=q))
            if r.status_code != 200 or "Emittent;" not in r.text[:200]:
                continue
            rows = parse_export(r.text)
            if DAX_ONLY:
                rows = [row for row in rows if is_dax40(row["issuer"])]
            n += self._ingest(rows)
        return n

    def _ingest(self, rows: list[dict]) -> int:
        n = 0
        with transaction() as c:
            curated = {r[0].removeprefix("curated:"): r[1] for r in c.execute(text(
                "SELECT doc_id, ingested_at::date FROM ingested_documents WHERE source=:s AND doc_id LIKE 'curated:%'"),
                {"s": SOURCE})}
            for row in rows:
                since = curated.get(normalize_name(row["person"]))
                if since and row["date"] <= since:
                    continue  # profil écarté par la curation : seules ses opérations postérieures le font revenir
                role = next((v for k, v in ROLE_MAP.items() if row["position"].lower().startswith(k)), row["position"])
                pid = upsert_person(c, PersonIn(
                    source=SOURCE, external_id=normalize_name(row["person"]), full_name=row["person"],
                    category="executive", country="DE", role=role, organization=row["issuer"],
                    is_entity=row["is_entity"]))
                sec = None
                if row["instrument"].lower().startswith("aktie"):
                    sec = match_company(row["issuer"]) or SecurityIn(name=row["issuer"], isin=row["isin"], country="DE",
                                                                     currency="EUR")
                    sec.isin = sec.isin or row["isin"]
                shares = (row["volume"] / row["price"]).quantize(Decimal("0.0001")) \
                    if row["volume"] and row["price"] else None
                n += insert_transaction(c, pid, SOURCE, TransactionIn(
                    source_ref=row["ref"], tx_date=row["date"], tx_type=row["type"],
                    asset_description=f"{row['issuer']} — {row['instrument']}", security=sec,
                    source_url=f"{ROOT}/sucheForm.do?emittentIsin={row['isin'] or ''}", shares=shares,
                    price=row["price"], amount=row["volume"], currency=row["currency"],
                    raw={"kind": row["kind"], "position": row["position"], "venue": row["venue"],
                         "bafin_id": row["bafin_id"], "notified": row["notified"]}))
        return n
