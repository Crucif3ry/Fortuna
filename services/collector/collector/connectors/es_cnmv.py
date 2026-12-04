"""Espagne — CNMV : notifications des opérations des dirigeants et personnes liées (art. 19 MAR).

Source officielle : cnmv.es, liste des notifications par période (Directivos-Resultado.aspx) puis le PDF
normalisé (« Formulario Standard Form ») de chaque notification.
"""
from __future__ import annotations

import html
import io
import os
import re
from datetime import date, timedelta
from decimal import Decimal

import pdfplumber

from fortuna_common.db import transaction
from fortuna_common.store import (PersonIn, SecurityIn, TransactionIn, insert_transaction, is_ingested, mark_ingested,
                                  upsert_person)
from fortuna_common.text import normalize_name, title_name

from ..companies import match_company
from .base import Connector, to_decimal

SOURCE = "es_cnmv"
LIST_URL = "https://www.cnmv.es/portal/Consultas/Directivos-Resultado.aspx"

OPS = [("compra", "BUY"), ("adquisici", "BUY"), ("suscripci", "BUY"), ("venta", "SELL"), ("transmisi", "SELL"),
       ("enajenaci", "SELL"), ("entrega", "GRANT"), ("asignaci", "GRANT"), ("ejercicio", "EXERCISE"),
       ("donaci", "GIFT"), ("herencia", "OTHER"), ("pignoraci", "OTHER")]
TX_RE = re.compile(r"^(?P<isin>[A-Z]{2}[A-Z0-9]{9}\d)\s+(?P<mid>.+?)\s+(?P<date>\d{2}/\d{2}/\d{4})\s+(?P<venue>.*?)\s*"
                   r"(?P<vol>\d[\d.]*(?:,\d+)?)\s+(?P<price>\d[\d.]*(?:,\d+)?)\s+(?P<cur>[A-Z]{3})\s*$")
ENTITY_RE = re.compile(r"\b(s\.?a\.?u?|s\.?l\.?u?|s\.?c\.?r\.?|sicav|fundaci[oó]n|inversiones|holding|cartera|"
                       r"gestion|capital|patrimonio\w*|ltd|limited|b\.?v\.?|corporaci[oó]n)\b", re.I)
ENTRY_RE = re.compile(r"(?P<date>\d{2}/\d{2}/\d{4})\s+(?P<issuer>.+?)\s+Declarante:\s*(?P<who>.+?)\s+"
                      r"Motivo de la notificaci[oó]n:\s*(?P<reason>.+?)\s+N[uú]mero de registro:\s*(?P<reg>\d+)", re.S)


def es_number(v: str) -> Decimal | None:
    """'15.000,50' -> 15000.50 ; '15000,00' -> 15000.00."""
    return to_decimal(v.replace(".", "").replace(",", "."))


def parse_list(page_html: str) -> list[dict]:
    """Entrées de la liste de résultats : date, émetteur, déclarant, motif, n° de registre, lien du PDF."""
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", page_html, flags=re.S)
    m = re.search(r"ctl00_H1.*?<footer", body, re.S)
    body = m.group(0) if m else body
    # une entrée = un <li ..._elementoPrimerNivel> contenant le lien du PDF
    out = []
    for chunk in re.split(r"(?=<li[^>]+elementoPrimerNivel)", body):
        link = re.search(r'href="(https://www\.cnmv\.es/webservices/verdocumento/ver\?e=[^"]+)"', chunk)
        text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", chunk)))
        e = ENTRY_RE.search(text)
        if link and e:
            out.append({"date": e.group("date"), "issuer": e.group("issuer").strip(), "who": e.group("who").strip(),
                        "reason": e.group("reason").strip(), "reg": e.group("reg"),
                        "url": html.unescape(link.group(1))})
    return out


def _after(lines: list[str], label: str) -> str | None:
    for i, ln in enumerate(lines):
        if re.search(label, ln, re.I):
            for nxt in lines[i + 1:i + 3]:
                if nxt.strip() and not nxt.strip().startswith(("[", "b)", "2.", "3.", "4.")):
                    return nxt.strip()
    return None


def parse_notification(text: str) -> dict:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    name = _after(lines, r"^a\)\s*Nombre y apellidos")
    role = _after(lines, r"^a\)\s*Cargo")
    issuer = None
    for i, ln in enumerate(lines):
        if re.match(r"^a\)\s*Identificaci[oó]n", ln, re.I):
            rest = ln.split(":", 1)[1].strip() if ":" in ln else ""
            issuer = rest or (lines[i + 1] if i + 1 < len(lines) else None)
            break
    pdmr = bool(re.search(r"\[\s*[√✓xX]\s*\]\s*Persona con responsabilidad", text))
    txs = []
    for ln in lines:
        m = TX_RE.match(ln)
        if not m:
            continue
        mid = m.group("mid").lower()
        d, mth, y = m.group("date").split("/")
        txs.append({
            "isin": m.group("isin"),
            "instrument": m.group("mid").split()[0],
            "type": next((t for k, t in OPS if k in mid), "OTHER"),
            "nature": m.group("mid"),
            "date": date(int(y), int(mth), int(d)),
            "venue": m.group("venue") or None,
            "volume": es_number(m.group("vol")),
            "price": es_number(m.group("price")),
            "currency": m.group("cur"),
        })
    return {"name": name, "role": role, "issuer": issuer, "pdmr": pdmr, "transactions": txs}


# Émetteurs de l'IBEX 35 : seuls les dirigeants des grandes valeurs espagnoles sont suivis (CNMV_IBEX_ONLY=false
# pour tout collecter). Le nom déclaré est rapproché de companies_eu.yaml.
IBEX35 = {"SAN", "BBVA", "ITX", "IBE", "TEF", "REP", "CABK", "AMS", "FER", "ACS", "AENA", "ELE", "NTGY", "GRF", "SAB",
          "BKT", "MAP", "CLNX", "RED", "ENG", "ACX", "SCYR", "LOG", "ROVI", "FDR", "IAG", "IDR", "ANA", "ANE", "SLR",
          "MRL", "COL", "UNI", "PUIG", "MEL"}
IBEX_ONLY = os.environ.get("CNMV_IBEX_ONLY", "true").lower() == "true"


def is_ibex35(issuer: str | None) -> bool:
    sec = match_company(issuer or "")
    return bool(sec and sec.country == "ES" and sec.ticker in IBEX35)


class EsCnmvConnector(Connector):
    name = SOURCE
    description = "Espagne — CNMV, opérations des dirigeants et personnes liées"

    def run(self) -> int:
        days = self.env_int("CNMV_LOOKBACK_DAYS", 90)
        max_docs = self.env_int("CNMV_MAX_DOCS_PER_RUN", 400)
        end, start = date.today(), date.today() - timedelta(days=days)
        n = done = 0
        cur = start
        while cur <= end and done < max_docs:
            stop = min(cur + timedelta(days=6), end)
            page = 0
            while done < max_docs:
                r = self.http.get(LIST_URL, params={"fechad": cur.strftime("%d/%m/%Y"), "fechah": stop.strftime("%d/%m/%Y"),
                                                    "page": page})
                entries = parse_list(r.text) if r.status_code == 200 else []
                for e in entries:
                    if done >= max_docs:
                        break
                    with transaction() as c:
                        if is_ingested(c, SOURCE, e["reg"]):
                            continue
                    n += self._ingest(e)
                    done += 1
                if len(entries) < 10 or not re.search(rf"page={page + 1}\b", r.text):
                    break
                page += 1
            cur = stop + timedelta(days=1)
        return n

    def _ingest(self, e: dict) -> int:
        if IBEX_ONLY and not is_ibex35(e["issuer"]):
            # profils sans intérêt (petites capitalisations, sociétés de portefeuille) : on ne télécharge même pas le PDF
            with transaction() as c:
                mark_ingested(c, SOURCE, e["reg"], "skipped", "émetteur hors IBEX 35")
            return 0
        r = self.http.get(e["url"])
        if r.status_code != 200 or not r.content.startswith(b"%PDF"):
            with transaction() as c:
                mark_ingested(c, SOURCE, e["reg"], "error", f"HTTP {r.status_code}")
            return 0
        try:
            with pdfplumber.open(io.BytesIO(r.content)) as pdf:
                text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        except Exception as ex:  # noqa: BLE001
            with transaction() as c:
                mark_ingested(c, SOURCE, e["reg"], "error", f"PDF illisible : {ex}")
            return 0
        d = parse_notification(text)
        raw_name = d["name"] or e["who"]
        entity = bool(ENTITY_RE.search(raw_name))
        name = raw_name if entity else title_name(raw_name)
        issuer = d["issuer"] or e["issuer"]
        n = 0
        with transaction() as c:
            if not d["transactions"]:
                mark_ingested(c, SOURCE, e["reg"], "skipped", "aucune opération reconnue")
                return 0
            role = d["role"] or ("Personne étroitement liée" if "vinculada" in e["reason"].lower() else "Dirigeant")
            pid = upsert_person(c, PersonIn(source=SOURCE, external_id=normalize_name(raw_name), full_name=name,
                                            category="executive", country="ES", role=title_name(role)
                                            if role.isupper() else role, organization=issuer, is_entity=entity))
            for i, t in enumerate(d["transactions"]):
                sec = None
                if t["instrument"].lower().startswith("acci"):
                    sec = match_company(issuer) or SecurityIn(name=title_name(issuer), isin=t["isin"], country="ES",
                                                              currency="EUR")
                    sec.isin = sec.isin or t["isin"]
                n += insert_transaction(c, pid, SOURCE, TransactionIn(
                    source_ref=f"{e['reg']}:{i}", tx_date=t["date"], tx_type=t["type"],
                    asset_description=f"{issuer} — {t['nature']}", security=sec, source_url=e["url"],
                    shares=t["volume"], price=t["price"] or None, currency=t["currency"],
                    raw={"nature": t["nature"], "isin": t["isin"], "venue": t["venue"], "reason": e["reason"],
                         "registro": e["reg"]}))
            mark_ingested(c, SOURCE, e["reg"], "ok", f"{len(d['transactions'])} opérations")
        return n
