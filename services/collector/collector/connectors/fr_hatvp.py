"""France — HATVP : participations financières déclarées par les responsables publics.

Source officielle et open data : https://www.hatvp.fr/open-data/
  * liste des déclarations : /livraison/opendata/liste.csv
  * déclaration XML        : /livraison/dossiers/{fichier}.xml
On extrait la rubrique « participations financières » des déclarations d'intérêts (nom de la société,
nombre de parts, évaluation en euros). Ce sont des photos de patrimoine, pas des transactions.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal

from fortuna_common.db import transaction
from fortuna_common.store import HoldingIn, PersonIn, insert_holding, is_ingested, mark_ingested, upsert_person
from fortuna_common.text import normalize_name, title_name

from ..companies import match_company
from ..xmlutil import iter_local, parse_xml, text_of
from .base import Connector, to_decimal

SOURCE = "fr_hatvp"
ROOT = "https://www.hatvp.fr/livraison"
UNPUBLISHED = re.compile(r"non publi|\[.*\]", re.I)


def parse_fr_date(v: str | None) -> date | None:
    if not v:
        return None
    v = v.strip()
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(v[:19] if "T" in v else v, fmt).date()
        except ValueError:
            continue
    try:
        return datetime.strptime(v[:10], "%d/%m/%Y").date()
    except ValueError:
        return None


def _num(v: str | None) -> Decimal | None:
    if not v or UNPUBLISHED.search(v):
        return None
    v = v.replace("€", "").replace(" ", "").replace(" ", "").replace(" ", "")
    if v.count(",") == 1 and "." not in v:
        v = v.replace(",", ".")
    return to_decimal(v)


def parse_declaration(xml: bytes) -> dict:
    """Renvoie {date, participations:[{societe, parts, evaluation, capital}]}."""
    root = parse_xml(xml)
    out = {"date": parse_fr_date(text_of(root, "dateDepot")), "participations": []}
    for block in iter_local(root, "participationFinanciereDto"):
        if (text_of(block, "neant") or "").lower() == "true":
            continue
        for name_el in iter_local(block, "nomSociete"):
            item = name_el.getparent()
            societe = (name_el.text or "").strip()
            if not societe or UNPUBLISHED.search(societe):
                continue
            out["participations"].append({
                "societe": societe,
                "parts": _num(text_of(item, "nombreParts")),
                "evaluation": _num(text_of(item, "evaluation")),
                "capital": text_of(item, "capitalDetenu"),
            })
    return out


def parse_list(csv_text: str, mandates: set[str]) -> list[dict]:
    """Filtre liste.csv : déclarations d'intérêts disponibles en open data pour les mandats suivis."""
    reader = csv.DictReader(io.StringIO(csv_text), delimiter=";")
    out = []
    for row in reader:
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        fichier = row.get("open_data", "")
        if not fichier.lower().endswith(".xml"):
            continue
        if not row.get("type_document", "").lower().startswith("di"):
            continue
        mandat = row.get("type_mandat", "").lower()
        if mandates and not any(m in mandat for m in mandates):
            continue
        out.append(row)
    return out


ROLE = {"depute": "Député", "senateur": "Sénateur", "gouvernement": "Membre du Gouvernement",
        "europe": "Député européen", "president": "Présidence"}
ORGANIZATION = {"depute": "Assemblée nationale", "senateur": "Sénat", "gouvernement": "Gouvernement",
                "europe": "Parlement européen", "president": "Présidence de la République"}


class FrHatvpConnector(Connector):
    name = SOURCE
    description = "HATVP — participations financières des responsables publics français"

    def run(self) -> int:
        mandates = {m.strip().lower() for m in self.env("HATVP_MANDATES", "depute,senateur,gouvernement,europe").split(",") if m.strip()}
        max_docs = self.env_int("HATVP_MAX_DOCS_PER_RUN", 2000)
        r = self.http.get(f"{ROOT}/opendata/liste.csv")
        r.raise_for_status()
        rows = parse_list(r.content.decode("utf-8-sig", errors="replace"), mandates)
        self.log.info("HATVP : %d déclarations d'intérêts à examiner", len(rows))
        n, done = 0, 0
        for row in rows:
            fichier = row["open_data"]
            with transaction() as c:
                if is_ingested(c, SOURCE, fichier):
                    continue
            if done >= max_docs:
                break
            done += 1
            url = f"{ROOT}/dossiers/{fichier}"
            rr = self.http.get(url)
            if rr.status_code != 200:
                with transaction() as c:
                    mark_ingested(c, SOURCE, fichier, "error", f"HTTP {rr.status_code}")
                continue
            decl = parse_declaration(rr.content)
            with transaction() as c:
                if not decl["participations"]:
                    mark_ingested(c, SOURCE, fichier, "skipped", "aucune participation")
                    continue
                prenom, nom = row.get("prenom", ""), row.get("nom", "")
                mandat = row.get("type_mandat", "").lower()
                role = row.get("qualite") or next((v for k, v in ROLE.items() if k in mandat), mandat or None)
                org = next((v for k, v in ORGANIZATION.items() if k in mandat), None)
                pid = upsert_person(c, PersonIn(
                    source=SOURCE, external_id=normalize_name(f"{prenom} {nom}"),
                    full_name=title_name(f"{prenom} {nom}"), category="politician", country="FR",
                    role=role, organization=org, photo_url=row.get("url_photo") or None))
                as_of = decl["date"] or parse_fr_date(row.get("date_depot")) or date.today()
                for i, p in enumerate(decl["participations"]):
                    n += insert_holding(c, pid, SOURCE, HoldingIn(
                        source_ref=fichier, line_no=i, as_of_date=as_of, filed_date=as_of,
                        asset_description=p["societe"], security=match_company(p["societe"]),
                        shares=p["parts"], value=p["evaluation"], currency="EUR", source_url=url,
                        raw={"capital_detenu": p["capital"]}))
                mark_ingested(c, SOURCE, fichier, "ok", f"{len(decl['participations'])} participations")
        return n
