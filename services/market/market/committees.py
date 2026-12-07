"""Commissions parlementaires des élus américains et secteurs qu'elles régulent.

Source : jeu de données public unitedstates/congress-legislators (élus en exercice avec leur identifiant bioguide,
commissions, composition). Les élus du STOCK Act (us_house, us_senate) sont rapprochés par nom + État + chambre
(`photos.match_member`), puis rattachés à leurs commissions plénières (les sous-commissions sont ignorées).
`committee_sectors.yaml` dit quels secteurs chaque commission régule : une opération d'un élu sur un titre de ce
secteur reçoit le badge « Commission » (API : `committee_match`). Rafraîchi chaque semaine (`committees_job`).
"""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

import yaml
from sqlalchemy import text

from fortuna_common.db import fetch_all, transaction
from fortuna_common.http import RateLimitedClient

from .photos import match_member

log = logging.getLogger("market.committees")

BASE = "https://unitedstates.github.io/congress-legislators/"
FILES = ("legislators-current.yaml", "committees-current.yaml", "committee-membership-current.yaml")


@lru_cache(maxsize=1)
def sector_map() -> dict[str, dict]:
    return yaml.safe_load((Path(__file__).with_name("committee_sectors.yaml")).read_text(encoding="utf-8")) or {}


def parse_legislators(doc: list[dict]) -> list[dict]:
    """Élus en exercice → {bioguide, first, last, state, chamber} (chambre et État du mandat en cours)."""
    out = []
    for m in doc or []:
        bid = (m.get("id") or {}).get("bioguide")
        terms = m.get("terms") or []
        if not bid or not terms:
            continue
        last = terms[-1]
        name = m.get("name") or {}
        out.append({"bioguide": bid, "first": name.get("first") or "", "last": name.get("last") or "",
                    "state": last.get("state") or "", "chamber": "senate" if last.get("type") == "sen" else "house"})
    return out


def parse_committees(doc: list[dict]) -> list[dict]:
    """Commissions plénières : id, chambre, nom officiel, libellés et secteurs (committee_sectors.yaml)."""
    smap = sector_map()
    out = []
    for c in doc or []:
        cid = c.get("thomas_id")
        if not cid:
            continue
        info = smap.get(cid) or {}
        out.append({"id": cid, "chamber": c.get("type") or "joint", "name": c.get("name") or cid,
                    "label_fr": info.get("fr"), "label_en": info.get("en"), "sectors": list(info.get("sectors") or [])})
    return out


def parse_membership(doc: dict) -> dict[str, list[dict]]:
    """bioguide → [{committee, role, rank}] ; seules les commissions plénières (identifiant à 4 caractères)."""
    out: dict[str, list[dict]] = {}
    for cid, members in (doc or {}).items():
        if len(cid) != 4:
            continue  # sous-commission (SSAF13…)
        for m in members or []:
            if m.get("bioguide"):
                out.setdefault(m["bioguide"], []).append({"committee": cid, "role": m.get("title"), "rank": m.get("rank")})
    return out


def refresh(http: RateLimitedClient) -> int:
    """Télécharge les trois fichiers, rapproche les élus suivis et remplace leurs commissions. Retourne le nombre
    d'élus rattachés à au moins une commission."""
    docs = [yaml.safe_load(http.get(BASE + f).content) for f in FILES]
    members, committees, membership = parse_legislators(docs[0]), parse_committees(docs[1]), parse_membership(docs[2])
    with transaction() as c:
        rows = fetch_all(c, """SELECT p.id, p.full_name, pi.source, pi.external_id FROM persons p
                               JOIN person_identifiers pi ON pi.person_id = p.id
                               WHERE pi.source IN ('us_house', 'us_senate') AND p.category = 'politician'""")
    links = []
    for r in rows:
        state = r["external_id"].split("|")[1] if "|" in r["external_id"] else None
        bid = match_member(r["full_name"], state, "house" if r["source"] == "us_house" else "senate", members)
        for m in membership.get(bid or "", []):
            links.append({"p": r["id"], "c": m["committee"], "role": m["role"], "rank": m["rank"]})
    known = {c_["id"] for c_ in committees}
    links = [x for x in {(x["p"], x["c"]): x for x in links}.values() if x["c"] in known]
    with transaction() as c:
        if committees:
            c.execute(text("""
                INSERT INTO committees (id, chamber, name, label_fr, label_en, sectors, updated_at)
                VALUES (:id, :chamber, :name, :label_fr, :label_en, :sectors, now())
                ON CONFLICT (id) DO UPDATE SET chamber = EXCLUDED.chamber, name = EXCLUDED.name,
                    label_fr = EXCLUDED.label_fr, label_en = EXCLUDED.label_en, sectors = EXCLUDED.sectors,
                    updated_at = now()"""), committees)
        # élus du STOCK Act : composition remplacée en entier (les élus de démonstration gardent la leur)
        c.execute(text("""DELETE FROM person_committees WHERE person_id IN (
                              SELECT person_id FROM person_identifiers WHERE source IN ('us_house', 'us_senate'))
                          AND person_id NOT IN (SELECT id FROM persons WHERE is_demo)"""))
        if links:
            c.execute(text("""INSERT INTO person_committees (person_id, committee_id, role, rank)
                              VALUES (:p, :c, :role, :rank) ON CONFLICT DO NOTHING"""), links)
    n = len({x["p"] for x in links})
    log.info("Commissions : %d élus rattachés sur %d (%d commissions)", n, len(rows), len(committees))
    return n
