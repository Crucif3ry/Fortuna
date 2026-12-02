"""Royaume-Uni — Register of Members' Financial Interests (Chambre des communes), rubrique « Shareholdings ».

Source officielle : API du Parlement britannique (interests-api.parliament.uk), gratuite, sans clé.
Les députés déclarent les participations > 15 % du capital ou > 70 000 £, SANS montant exact :
on enregistre une photo du portefeuille déclaré par député (valeur plancher 70 000 £ pour la catégorie ii)
et une vente lorsque la participation prend fin (EndDate).
Photos officielles : members-api.parliament.uk/api/Members/{id}/Thumbnail.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import date
from decimal import Decimal

from fortuna_common.db import transaction
from fortuna_common.store import (HoldingIn, PersonIn, TransactionIn, insert_holding, insert_transaction, is_ingested,
                                  mark_ingested, upsert_person)

from ..companies import match_company
from .base import Connector, parse_date

SOURCE = "uk_parliament"
API = "https://interests-api.parliament.uk/api/v1"
MEMBERS = "https://members-api.parliament.uk/api/Members"
MIN_VALUE_GBP = Decimal(70000)


def fields_of(item: dict) -> dict:
    return {f.get("name"): f.get("value") for f in item.get("fields") or []}


def parse_shareholding(item: dict) -> dict:
    f = fields_of(item)
    threshold = (f.get("ShareholdingThreshold") or "").strip()
    company = (f.get("OrganisationName") or item.get("summary", "").removeprefix("Shares in ")).strip()
    return {
        "id": item["id"],
        "member_id": item["member"]["id"],
        "member": item["member"],
        "company": company,
        "description": (f.get("OrganisationDescription") or "").strip() or None,
        "over_15pct": threshold.startswith("(i)"),
        "over_70k": threshold.startswith("(ii)"),
        "start": parse_date(f.get("RegistrableDate")) or parse_date(item.get("registrationDate")),
        "end": parse_date(f.get("EndDate")),
        "registered": parse_date(item.get("registrationDate")),
    }


def member_person(m: dict) -> PersonIn:
    return PersonIn(source=SOURCE, external_id=str(m["id"]), full_name=m["nameDisplayAs"], category="politician",
                    country="GB", role=f"Député ({m.get('memberFrom')})" if m.get("memberFrom") else "Député",
                    organization="Chambre des communes", party=m.get("party"),
                    photo_url=f"{MEMBERS}/{m['id']}/Thumbnail")


def snapshot_ref(member_id: int, active: list[dict]) -> str:
    """Identifiant stable de la photo : change seulement si l'ensemble des participations actives change."""
    h = hashlib.sha1(",".join(str(a["id"]) for a in sorted(active, key=lambda a: a["id"])).encode()).hexdigest()[:12]
    return f"{member_id}:{h}"


class UkParliamentConnector(Connector):
    name = SOURCE
    description = "Royaume-Uni — registre des intérêts des députés (participations)"

    def _category_id(self) -> int:
        r = self.http.get(f"{API}/Categories", params={"Take": 100})
        r.raise_for_status()
        for c in r.json().get("items", []):
            if (c.get("name") or "").lower() == "shareholdings":
                return int(c["id"])
        raise RuntimeError("Catégorie « Shareholdings » introuvable")

    def run(self) -> int:
        cat = self._category_id()
        items, skip = [], 0
        while True:
            r = self.http.get(f"{API}/Interests", params={"CategoryId": cat, "Take": 100, "Skip": skip})
            r.raise_for_status()
            d = r.json()
            page = d.get("items", [])
            items += [parse_shareholding(i) for i in page]
            skip += len(page)  # l'API plafonne la taille de page (20) quel que soit Take
            if not page or skip >= int(d.get("totalResults", 0)):
                break
        by_member: dict[int, list[dict]] = defaultdict(list)
        for it in items:
            by_member[it["member_id"]].append(it)
        self.log.info("Royaume-Uni : %d participations déclarées par %d députés", len(items), len(by_member))
        n = 0
        for member_id, its in by_member.items():
            n += self._ingest_member(its)
        return n

    def _ingest_member(self, its: list[dict]) -> int:
        member = its[0]["member"]
        active = [i for i in its if not i["end"]]
        ref = snapshot_ref(member["id"], active)
        n = 0
        with transaction() as c:
            pid = upsert_person(c, member_person(member))
            # fins de participation -> vente (montant non déclaré)
            for it in its:
                if it["end"]:
                    n += insert_transaction(c, pid, SOURCE, TransactionIn(
                        source_ref=f"end:{it['id']}", tx_date=it["end"], tx_type="SELL",
                        asset_description=it["company"], security=match_company(it["company"]),
                        source_url=f"{API}/Interests/{it['id']}", filed_date=it["registered"], currency="GBP",
                        amount_min=MIN_VALUE_GBP if it["over_70k"] else None,
                        raw={"register": "fin de participation déclarée"}))
            if active and not is_ingested(c, SOURCE, ref):
                # date de la photo = dernier évènement connu (acquisition, fin, enregistrement) : une photo plus
                # récente remplace toujours la précédente, même quand une participation a seulement pris fin
                as_of = max(d for i in its for d in (i["start"], i["end"], i["registered"]) if d) or date.today()
                for line, it in enumerate(sorted(active, key=lambda i: i["id"])):
                    n += insert_holding(c, pid, SOURCE, HoldingIn(
                        source_ref=ref, line_no=line, as_of_date=as_of, filed_date=it["registered"],
                        asset_description=it["company"], security=match_company(it["company"]),
                        value=MIN_VALUE_GBP if it["over_70k"] else None, currency="GBP",
                        source_url=f"{API}/Interests/{it['id']}",
                        raw={"interest_id": it["id"], "min_value": it["over_70k"], "over_15pct": it["over_15pct"],
                             "since": it["start"], "description": it["description"]}))
                mark_ingested(c, SOURCE, ref, "ok", f"{len(active)} participations")
        return n
