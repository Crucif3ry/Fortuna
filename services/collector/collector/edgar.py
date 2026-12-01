"""Accès aux API publiques EDGAR de la SEC (gratuites, User-Agent obligatoire)."""
from __future__ import annotations

import logging
import re

from fortuna_common.http import RateLimitedClient

from .xmlutil import iter_local, parse_xml

log = logging.getLogger("edgar")

SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/"
BROWSE = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&company={q}&type={form}"
          "&dateb=&owner=include&count=40&output=atom")


def pad_cik(cik: str | int) -> str:
    return str(int(str(cik).strip())).zfill(10)


def filings(http: RateLimitedClient, cik: str, forms: set[str], include_older: bool = False) -> list[dict]:
    """Liste des dépôts d'un CIK (tableaux 'recent' + pages plus anciennes si demandé)."""
    r = http.get(SUBMISSIONS.format(cik=pad_cik(cik)))
    r.raise_for_status()
    data = r.json()
    blocks = [data["filings"]["recent"]]
    if include_older:
        for f in data["filings"].get("files", []):
            rr = http.get(f"https://data.sec.gov/submissions/{f['name']}")
            if rr.status_code == 200:
                blocks.append(rr.json())
    out: list[dict] = []
    for b in blocks:
        for i, form in enumerate(b.get("form", [])):
            if form in forms:
                out.append({
                    "form": form,
                    "accession": b["accessionNumber"][i],
                    "filing_date": b["filingDate"][i],
                    "report_date": (b.get("reportDate") or [""] * (i + 1))[i],
                    "primary_document": (b.get("primaryDocument") or [""] * (i + 1))[i],
                })
    return out


def company_info(http: RateLimitedClient, cik: str) -> dict:
    r = http.get(SUBMISSIONS.format(cik=pad_cik(cik)))
    r.raise_for_status()
    d = r.json()
    return {"name": d.get("name"), "sic": d.get("sic"), "sic_description": d.get("sicDescription"),
            "tickers": d.get("tickers") or [], "exchanges": d.get("exchanges") or [],
            "state": ((d.get("addresses") or {}).get("business") or {}).get("stateOrCountry")}


def archive_url(cik: str, accession: str) -> str:
    return ARCHIVE.format(cik=int(cik), acc=accession.replace("-", ""))


def filing_index(http: RateLimitedClient, cik: str, accession: str) -> list[str]:
    r = http.get(archive_url(cik, accession) + "index.json")
    r.raise_for_status()
    return [item["name"] for item in r.json().get("directory", {}).get("item", [])]


def parse_cik_search(atom: bytes) -> list[tuple[str, str]]:
    """Extrait (cik, nom) d'une réponse Atom 'browse-edgar'."""
    root = parse_xml(atom)
    out: list[tuple[str, str]] = []
    for info in iter_local(root, "company-info"):
        cik = name = None
        for c in info.iter():
            tag = c.tag.split("}")[-1] if isinstance(c.tag, str) else ""
            if tag == "cik" and c.text:
                cik = c.text.strip()
            elif tag in ("name", "conformed-name") and c.text and not name:
                name = c.text.strip()
        if cik:
            out.append((cik, name or ""))
    return out


def resolve_cik(http: RateLimitedClient, name: str, form: str = "13F-HR") -> str | None:
    """Trouve le CIK d'un déposant à partir de son nom (pour les entités dont on ne connaît pas le CIK)."""
    r = http.get(BROWSE.format(q=re.sub(r"\s+", "+", name.strip()), form=form))
    if r.status_code != 200:
        return None
    hits = parse_cik_search(r.content)
    if not hits:
        log.warning("Aucun déposant %s trouvé pour « %s »", form, name)
        return None
    want = name.lower()
    hits.sort(key=lambda h: (not h[1].lower().startswith(want), len(h[1])))
    return hits[0][0]
