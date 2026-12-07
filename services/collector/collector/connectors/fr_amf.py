"""France — AMF : déclarations des transactions des dirigeants (art. 19 MAR, article L.621-18-2 CMF).

Source officielle : base BDIF de l'AMF (bdif.amf-france.org), API JSON publique de son site :
  - listing `back/api/v1/informations?TypesInformation=DD&DateDebut=…&DateFin=…&From=…&Size=100` (au plus 10 000
    résultats par requête : on découpe donc par mois) ; chaque résultat donne la société (`societes[].raisonSociale`) et le
    chemin du PDF (`documents[].path`) ;
  - PDF `back/api/v1/documents/{path}` au format normalisé (« NATURE DE LA TRANSACTION », « INFORMATIONS AGREGEES »…).
Seuls les émetteurs du SBF 120 (indicatif, `fortuna_common/fr_indices.yaml`) sont téléchargés (`AMF_INDEX`).
"""
from __future__ import annotations

import io
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Iterator

import pdfplumber
from sqlalchemy import text

from fortuna_common.db import transaction
from fortuna_common.fr_indices import classify, in_index
from fortuna_common.store import PersonIn, SecurityIn, TransactionIn, insert_transaction, is_ingested, mark_ingested, upsert_person
from fortuna_common.text import normalize_name, title_name

from ..companies import match_company
from .base import Connector, to_decimal

SOURCE = "fr_amf"
LIST_URL = ("https://bdif.amf-france.org/back/api/v1/informations?TypesInformation=DD"
            "&DateDebut={a}&DateFin={b}&From={f}&Size=100")
DOC_URL = "https://bdif.amf-france.org/back/api/v1/documents/{path}"
MONTHS = {m: i + 1 for i, m in enumerate(
    ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre", "novembre", "decembre"])}
# rémunération (actions gratuites / de performance, attributions) avant les natures génériques (« Acquisition définitive… »)
GRANT_RE = re.compile(r"gratuite|performance|attribution|\bAGA\b", re.I)
NATURE = {"acquisition": "BUY", "achat": "BUY", "cession": "SELL", "vente": "SELL", "souscription": "BUY",
          "exercice": "EXERCISE", "levée": "EXERCISE", "levee": "EXERCISE", "donation": "GIFT", "don": "GIFT", "nantissement": "OTHER", "paiement du dividende": "OTHER"}
ON_MARKET = re.compile(r"euronext|multiplace|plateforme de n[ée]gociation\s*$|\b[A-Z]{4}\b(\s*,\s*[A-Z]{4,5})*", re.I)
OFF_MARKET = re.compile(r"hors plateforme|gr[ée] [àa] gr[ée]|over the counter|\bOTC\b", re.I)
ENTITY_RE = re.compile(r"(?<![\w-])(SA|SAS|SASU|SARL|SCA|SCI|SE|NV|N\.V\.|BV|LTD|LIMITED|LLC|GMBH|HOLDING|SOCIETE|SOCIÉTÉ|"
                       r"FINANCI[EÈ]RE|COMPAGNIE|INVEST|INVESTMENT|PARTICIPATIONS|FONDATION|TRUST)(?![\w-])", re.I)


def is_entity_name(name: str) -> bool:
    """Déclarant personne morale (holding, société) : pas de photo, nom gardé tel quel."""
    return bool(ENTITY_RE.search(name or ""))


def _clean(text_: str) -> str:
    """Texte français seul (le PDF répète la déclaration en anglais), apostrophes droites, espaces normalisés."""
    t = text_.replace("\u2019", "'").replace("\u00a0", " ").replace("\u202f", " ")
    cut = re.search(r"Individual notification relating to transactions", t, re.I)
    if cut:
        t = t[:cut.start()]
    return re.sub(r"[ \t]+", " ", t)


def _field(block: str, label: str) -> str | None:
    m = re.search(rf"{label}\s*:\s*(.+)", block, re.I)
    return m.group(1).strip() if m else None


def _num(v: str | None) -> Decimal | None:
    if not v:
        return None
    m = re.search(r"\d[\d\s.,]*", v)
    if not m:
        return None
    s = re.sub(r"\s", "", m.group(0)).rstrip(".,")
    if "," in s and "." not in s:
        s = s.replace(",", ".")
    return to_decimal(s.replace(",", ""))


def _date(v: str | None) -> date | None:
    """« 02 décembre 2026 », « 2026-12-02 », « 02/12/2026 »."""
    if not v:
        return None
    if m := re.search(r"(\d{4})-(\d{2})-(\d{2})", v):
        return date(int(m[1]), int(m[2]), int(m[3]))
    if m := re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", v):
        return date(int(m[3]), int(m[2]), int(m[1]))
    import unicodedata
    plain = unicodedata.normalize("NFKD", v).encode("ascii", "ignore").decode().lower()
    if m := re.search(r"(\d{1,2})(?:er)?\s+([a-z]+)\s+(\d{4})", plain):
        if m[2] in MONTHS:
            return date(int(m[3]), MONTHS[m[2]], int(m[1]))
    return None


def _person(who: str) -> tuple[str, str | None, str | None]:
    """« X personne morale liée à Y, fonction » → (Y, fonction, X) ; « Y, fonction » → (Y, fonction, None)."""
    who = re.sub(r"\s+", " ", who).strip()
    m = re.search(r"^(.*?)[\s,]*(?:personne\s+(?:morale|physique)?\s*)?(?:étroitement\s+)?li[ée]e?\s+[àa]\s+(.+)$", who, re.I)
    linked = None
    if m and re.search(r"li[ée]e?\s+[àa]", who, re.I):
        linked = m.group(1).strip(" ,") or "personne liée"
        who = m.group(2)
    name, _, function = who.partition(",")
    name = re.sub(r"^(M\.|MR\.?|MME\.?|MRS\.?|MS\.?)\s+", "", name.strip(), flags=re.I)
    name = re.split(r"\s+ET\s+(?:M\.|MR|MME)?", name, maxsplit=1, flags=re.I)[0].strip()
    if linked:
        # forme juridique en toutes lettres accolée au nom (« … Société par actions simplifiée », « s.à r.l. de droit … »)
        linked = re.split(r"\s+(?:soci[ée]t[ée]\s+(?:par actions|anonyme|a responsabilit|à responsabilit|civile|en commandite)|"
                          r"s\.?\s*[àa]\s*r\.?\s*l\.?|de droit\s)", linked, maxsplit=1, flags=re.I)[0].strip(" ,")
        if re.fullmatch(r"(personne\s+)?(morale|physique)?", linked, re.I):
            linked = "personne liée"
    return name, (function.strip() or None), linked


def _tx_type(nature: str, options_linked: bool, price: Decimal | None) -> str:
    n = nature.lower()
    if GRANT_RE.search(n):
        return "GRANT"
    t = next((v for k, v in NATURE.items() if n.startswith(k)), "OTHER")
    if t == "BUY" and options_linked:          # case « liée à des options / actions gratuites » cochée
        return "GRANT" if not price else "EXERCISE"
    return t


def parse_declaration_text(raw_text: str) -> dict:
    """Parse une déclaration de dirigeant AMF (texte extrait du PDF, partie française)."""
    t = _clean(raw_text)
    who = _field(t, r"NOM\s*/\s*FONCTION DE LA PERSONNE[^:]*") or ""
    name, function, linked = _person(who)
    head_isin = re.search(r"\b([A-Z]{2}[A-Z0-9]{9}\d)\b", t[:400])
    issuer_block = re.split(r"COORDONNEES DE L'EMETTEUR", t, flags=re.I)[-1]
    issuer = _field(issuer_block, r"NOM")
    replaces = re.search(r"ANNULE ET REMPLACE L'INFORMATION\s+(\d+)\s+PUBLIEE LE\s+([^\n]+)", t, re.I)
    txs = []
    for block in re.split(r"DETAIL DE LA TRANSACTION(?:\s+\d+)?", t, flags=re.I)[1:]:
        block = re.split(r"DATE DE RECEPTION DE LA NOTIFICATION", block, flags=re.I)[0]
        nature = (_field(block, r"NATURE DE LA TRANSACTION") or "").strip()
        agg = block.split("INFORMATIONS AGREGEES", 1)[-1]
        price_s = _field(agg, r"PRIX")
        price, volume = _num(price_s), _num(_field(agg, r"VOLUME"))
        currency = "USD" if re.search(r"dollar|USD", price_s or "", re.I) else "EUR"
        venue = (_field(block, r"LIEU DE LA TRANSACTION") or "").strip()
        options_linked = bool(re.search(r"PERFORMANCES?\s*:\s*OUI", block, re.I))
        code = _field(block, r"CODE D'IDENTIFICATION DE L'INSTRUMENT FINANCIER")
        isin = re.search(r"[A-Z]{2}[A-Z0-9]{9}\d", code or "")
        txs.append({
            "instrument": _field(block, r"DESCRIPTION DE L'INSTRUMENT FINANCIER") or "Action",
            "isin": isin.group(0) if isin else (head_isin.group(1) if head_isin else None),
            "type": _tx_type(nature, options_linked, price),
            "nature": nature.lower(),
            "date": _date(_field(block, r"DATE DE LA TRANSACTION")),
            "price": price,
            "volume": volume,
            "currency": currency,
            "venue": venue or None,
            "off_market": bool(OFF_MARKET.search(venue)),
            "options_linked": options_linked,
        })
    received = _date(_field(t, r"DATE DE RECEPTION DE LA NOTIFICATION"))
    replaced = None
    if replaces:
        d = _date(replaces.group(2))
        replaced = f"{d.year if d else ''}DD{replaces.group(1)}"
    return {"name": name, "function": function, "linked": linked, "issuer": issuer, "transactions": txs,
            "replaces": replaced, "received": received}


class FrAmfConnector(Connector):
    name = SOURCE
    description = "AMF — déclarations des dirigeants (SBF 120)"

    def listing(self, since: date, until: date) -> Iterator[dict]:
        """Déclarations publiées entre deux dates, mois par mois (l'API plafonne à 10 000 résultats par requête)."""
        a = since
        while a <= until:
            b = min(until, (a.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1))
            f = 0
            while True:
                r = self.http.get(self.env("AMF_LIST_URL", LIST_URL).format(a=a.isoformat(), b=b.isoformat(), f=f),
                                  headers={"Accept": "application/json"})
                if r.status_code != 200 or "json" not in r.headers.get("content-type", ""):
                    self.log.warning("AMF : listing indisponible %s → %s (HTTP %s)", a, b, r.status_code)
                    break
                d = r.json()
                yield from d.get("result") or []
                f += 100
                if f >= min(int(d.get("total") or 0), 10_000) or not d.get("result"):
                    break
            a = b + timedelta(days=1)

    def run(self) -> int:
        index = self.env("AMF_INDEX", "sbf120")            # sbf120 | cac40 | all
        until = date.today()
        since = until - timedelta(days=self.env_int("AMF_DAYS", 365))
        n = seen = 0
        for item in self.listing(since, until):
            issuer = next((s.get("raisonSociale") for s in item.get("societes") or [] if s.get("raisonSociale")), None)
            if index != "all" and not in_index(issuer, index):
                continue
            ident = str(item.get("numero") or item.get("id"))
            for doc in item.get("documents") or []:
                path = doc.get("path") or ""
                if not path.lower().endswith(".pdf") or doc.get("accessible") is False:
                    continue
                with transaction() as c:
                    if is_ingested(c, SOURCE, ident):
                        break
                seen += 1
                published = _date((item.get("datePublication") or item.get("dateInformation") or "")[:10])
                n += self._ingest(ident, DOC_URL.format(path=path.lstrip("/")), issuer, published)
                break
        self.log.info("AMF : %d déclaration(s) SBF 120 nouvelles, %d opération(s)", seen, n)
        return n

    def _ingest(self, ident: str, url: str, listed_issuer: str | None = None, published: date | None = None) -> int:
        r = self.http.get(url)
        if r.status_code != 200:
            with transaction() as c:
                mark_ingested(c, SOURCE, ident, "error", f"HTTP {r.status_code}")
            return 0
        try:
            with pdfplumber.open(io.BytesIO(r.content)) as pdf:
                txt = "\n".join(p.extract_text() or "" for p in pdf.pages)
            d = parse_declaration_text(txt)
        except Exception as e:  # PDF illisible : ne bloque pas la collecte
            with transaction() as c:
                mark_ingested(c, SOURCE, ident, "error", f"PDF : {e}"[:300])
            return 0
        return store_declaration(ident, url, d, listed_issuer, published)


def store_declaration(ident: str, url: str, d: dict, listed_issuer: str | None = None,
                      published: date | None = None) -> int:
    """Écrit une déclaration parsée (personne = dirigeant ; holding / proche = `raw.linked`).
    `published` = date de mise en ligne par l'AMF (= `filed_date`, pour le mode « ajusté au délai » et le récap)."""
    issuer = d["issuer"] or listed_issuer
    n = 0
    with transaction() as c:
        if d.get("replaces"):   # déclaration rectificative : l'ancienne version est retirée
            c.execute(text("DELETE FROM transactions WHERE source=:s AND starts_with(source_ref, :p)"),
                      {"s": SOURCE, "p": d["replaces"] + ":"})
        if not d["name"] or not d["transactions"]:
            mark_ingested(c, SOURCE, ident, "skipped", "format non reconnu")
            return 0
        entity = is_entity_name(d["name"])
        idx = classify(issuer)
        pid = upsert_person(c, PersonIn(source=SOURCE, external_id=normalize_name(d["name"]),
                                        full_name=d["name"] if entity else title_name(d["name"]), category="executive",
                                        country="FR", role=d["function"], organization=idx[0] if idx else issuer,
                                        is_entity=entity))
        base = match_company(issuer or "")
        for i, t in enumerate(d["transactions"]):
            if not t["date"]:
                continue
            is_share = (t["instrument"] or "").lower().startswith("action")
            sec = None
            if is_share:
                sec = base or SecurityIn(name=(idx[0] if idx else issuer) or "?", country="FR", currency=t["currency"])
                if t["isin"]:
                    sec.isin = t["isin"]
            n += insert_transaction(c, pid, SOURCE, TransactionIn(
                source_ref=f"{ident}:{i}", tx_date=t["date"], tx_type=t["type"], filed_date=published or d.get("received"),
                asset_description=f"{(idx[0] if idx else issuer)} — {t['instrument']}",
                security=sec, source_url=url, shares=t["volume"], price=t["price"], currency=t["currency"],
                raw={"nature": t["nature"], "isin": t["isin"], "issuer": issuer, "index": idx[1] if idx else None,
                     "linked": d.get("linked"), "venue": t["venue"], "off_market": t["off_market"],
                     "options_linked": t["options_linked"]}))
        mark_ingested(c, SOURCE, ident, "ok", f"{len(d['transactions'])} transactions")
    return n
