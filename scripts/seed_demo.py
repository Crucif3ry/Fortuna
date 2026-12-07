"""Remplit une base de développement avec des données FICTIVES pour travailler sur l'interface
sans accès réseau aux sources officielles.

Les vrais connecteurs et le vrai calcul tournent sur des réponses HTTP simulées (mêmes formats que
SEC / House Clerk / Senate eFD / HATVP). Les personnes créées sont marquées `is_demo = true`.

    DATABASE_URL=postgresql+psycopg://fortuna:fortuna@localhost:5432/fortuna python scripts/seed_demo.py
    python scripts/seed_demo.py --purge     # supprime les personnes de démo et leurs titres/cours

Ne jamais lancer sur une base de production : les cours simulés écraseraient les vrais.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "integration"))

DEMO_REGISTRY = """
- name: Investisseur Démo
  country: US
  category: investor
  role: Gérant (fictif)
  organization: Démo Capital
  sources: { sec_13f: { cik: "0000000001" } }
- name: Dirigeant Démo
  country: US
  category: executive
  role: CEO (fictif)
  organization: Démo Motors
  sources: { sec_form4: { cik: "0000000002" } }
"""

# 13F fictif : (émetteur, CUSIP, ticker, valeur $, quantité) au T1 puis au T2
BOOK = [
    ("APPLE INC", "037833100", "AAPL", 170, 9000, 12000),
    ("ALPHABET INC", "02079K305", "GOOGL", 140, 6000, 8000),
    ("NVIDIA CORP", "67066G104", "NVDA", 90, 4000, 9000),
    ("MICROSOFT CORP", "594918104", "MSFT", 400, 3000, 3200),
    ("AMAZON COM INC", "023135106", "AMZN", 180, 5000, 4000),
    ("JPMORGAN CHASE & CO", "46625H100", "JPM", 200, 2500, 3000),
    ("EXXON MOBIL CORP", "30231G102", "XOM", 110, 4000, 4500),
    ("JOHNSON & JOHNSON", "478160104", "JNJ", 155, 2000, 2000),
    ("COCA COLA CO", "191216100", "KO", 62, 6000, 7000),
    ("VISA INC", "92826C839", "V", 270, 1000, 1500),
    ("WALMART INC", "931142103", "WMT", 65, 3000, 3000),
    ("CHEVRON CORP", "166764100", "CVX", 150, 900, 1000),
]
SIC = {"AAPL": 3571, "GOOGL": 7370, "GOOG": 7370, "NVDA": 3674, "MSFT": 7372, "AMZN": 5961, "JPM": 6021,
       "XOM": 2911, "JNJ": 2834, "KO": 2080, "V": 7389, "WMT": 5331, "CVX": 2911, "TSLA": 3711}


# Scénario récent (dates relatives à aujourd'hui) : convergence élus + dirigeant, achat réel vs rémunération,
# plan 10b5-1, dirigeants européens (PEA). Personnes FICTIVES, marquées is_demo.
RECENT = [
    # (nom, catégorie, pays, source, rôle, organisation, [(jours, type, ticker, pays du titre, isin, montant, prix, extra)])
    ("Sénatrice Démo", "politician", "US", "us_senate", "Sénatrice", "Sénat des États-Unis",
     [(10, "BUY", "NVDA", "US", None, 32500, None, {}), (18, "BUY", "MSFT", "US", None, 8000, None, {})]),
    ("Représentant Démo", "politician", "US", "us_house", "Représentant", "Chambre des représentants des États-Unis",
     [(6, "BUY", "NVDA", "US", None, 75000, None, {})]),
    ("PDG Démo Nvidia", "executive", "US", "sec_form4", "CEO (fictif)", "NVIDIA",
     [(12, "BUY", "NVDA", "US", None, None, 120, {"code": "P", "shares": 4000}),
      (20, "GRANT", "NVDA", "US", None, None, None, {"code": "A", "shares": 20000}),
      (25, "SELL", "NVDA", "US", None, None, 118, {"code": "S", "shares": 1500, "planned": True})]),
    ("Directrice Démo SAP", "executive", "DE", "de_bafin", "Directoire", "SAP SE",
     [(8, "BUY", "SAP", "DE", "DE0007164600", None, 182, {"kind": "Kauf", "shares": 2500})]),
    ("Dirigeant Démo LVMH", "executive", "FR", "fr_amf", "Président-directeur général (fictif)", "LVMH",
     [(5, "BUY", "MC", "FR", "FR0000121014", None, 640, {"nature": "Acquisition", "shares": 1500,
                                                                  "issuer": "LVMH MOET HENNESSY-LOUIS VUITTON",
                                                                  "venue": "Euronext Paris", "off_market": False})]),
    # petits profils : hors Top 10 du plan gratuit (fiches verrouillées en gratuit)
    ("Sénateur Démo Texas", "politician", "US", "us_senate", "Sénateur", "Sénat des États-Unis",
     [(40, "BUY", "AAPL", "US", None, 8000, None, {})]),
    ("Représentante Démo Floride", "politician", "US", "us_house", "Représentante", "Chambre des représentants des États-Unis",
     [(15, "SELL", "MSFT", "US", None, 8000, None, {})]),
    ("Directeur Démo Iberdrola", "executive", "ES", "es_cnmv", "Consejero (fictif)", "Iberdrola",
     [(9, "BUY", "IBE", "ES", "ES0144580Y14", None, 12, {"shares": 1500})]),
    ("Dirigeante Démo Airbus", "executive", "FR", "fr_amf", "Directrice financière (fictif)", "Airbus",
     [(3, "BUY", "AIR", "FR", "NL0000235190", None, 150, {"nature": "Acquisition", "shares": 100, "issuer": "AIRBUS SE"})]),
]

# Radar CAC 40 / SBF 120 (déclarations AMF) : personnes et holdings FICTIVES, émetteurs réels.
_AMF = {"venue": "Euronext Paris", "off_market": False}
RADAR = [
    ("Président Démo TotalEnergies", "executive", "FR", "fr_amf", "Président-directeur général (fictif)", "TotalEnergies",
     [(4, "BUY", "TTE", "FR", "FR0014000MR3", None, 58, {"nature": "acquisition", "shares": 5000,
                                                         "issuer": "TOTALENERGIES SE", **_AMF})]),
    ("Fondateur Démo Vicat", "executive", "FR", "fr_amf", "Président (fictif)", "Vicat",
     [(7, "BUY", "VCT", "FR", "FR0000031775", None, 61, {"nature": "acquisition", "shares": 8000, "issuer": "VICAT S.A.",
                                                          "linked": "HOLDING DÉMO FAMILIALE", **_AMF}),
      (21, "BUY", "VCT", "FR", "FR0000031775", None, 59, {"nature": "acquisition", "shares": 6000, "issuer": "VICAT S.A.",
                                                           "linked": "HOLDING DÉMO FAMILIALE", **_AMF})]),
    ("Directrice Démo Danone", "executive", "FR", "fr_amf", "Directrice générale déléguée (fictif)", "Danone",
     [(11, "BUY", "BN", "FR", "FR0000120644", None, 72, {"nature": "acquisition", "shares": 2000, "issuer": "DANONE", **_AMF})]),
    ("Administrateur Démo Danone", "executive", "FR", "fr_amf", "Administrateur (fictif)", "Danone",
     [(16, "BUY", "BN", "FR", "FR0000120644", None, 70, {"nature": "acquisition", "shares": 1000, "issuer": "DANONE", **_AMF})]),
    ("DG Démo Renault", "executive", "FR", "fr_amf", "Directeur général (fictif)", "Renault",
     [(9, "SELL", "RNO", "FR", "FR0000131906", None, 44, {"nature": "cession", "shares": 4000, "issuer": "RENAULT", **_AMF})]),
    ("Dirigeant Démo Hermès", "executive", "FR", "fr_amf", "Membre du comité exécutif (fictif)", "Hermès",
     [(6, "GRANT", "RMS", "FR", "FR0000052292", None, 0, {"nature": "acquisition définitive d'actions gratuites",
                                                           "shares": 250, "issuer": "HERMES INTERNATIONAL", **_AMF})]),
    ("Dirigeante Démo Kering", "executive", "FR", "fr_amf", "Administratrice (fictif)", "Kering",
     [(13, "BUY", "KER", "FR", "FR0000121485", None, 250, {"nature": "acquisition", "shares": 400, "issuer": "KERING",
                                                            "venue": "Hors plateforme de négociation", "off_market": True})]),
]


def seed_recent(entries=None) -> None:
    from datetime import date, timedelta
    from decimal import Decimal

    from fortuna_common.db import transaction
    from fortuna_common.store import PersonIn, SecurityIn, TransactionIn, insert_transaction, upsert_person
    from fortuna_common.text import normalize_name
    from sqlalchemy import text

    today = date.today()
    with transaction() as c:
        for name, cat, country, src, role, org, txs in (RECENT if entries is None else entries):
            pid = upsert_person(c, PersonIn(source=src, external_id=f"demo:{normalize_name(name)}", full_name=name,
                                            category=cat, country=country, role=role, organization=org))
            c.execute(text("UPDATE persons SET is_demo = TRUE WHERE id = :p"), {"p": pid})
            for i, (days, ttype, ticker, scountry, isin, amount, price, extra) in enumerate(txs):
                shares = extra.get("shares")
                raw = {k: v for k, v in extra.items() if k not in ("shares", "planned")}
                insert_transaction(c, pid, src, TransactionIn(
                    source_ref=f"demo-recent:{normalize_name(name)}:{i}", tx_date=today - timedelta(days=days),
                    filed_date=today - timedelta(days=max(days - 3, 0)), tx_type=ttype,
                    asset_description=f"{ticker} (démo)", currency="USD" if scountry == "US" else "EUR",
                    security=SecurityIn(name=ticker, ticker=ticker, isin=isin, country=scountry,
                                        currency="USD" if scountry == "US" else "EUR"),
                    amount=Decimal(amount) if amount else None, price=Decimal(price) if price else None,
                    shares=Decimal(shares) if shares else None, is_planned=bool(extra.get("planned")), raw=raw))


# commissions FICTIVES des élus de démonstration (identifiants et secteurs réels : market/committee_sectors.yaml)
DEMO_COMMITTEES = {
    "jane-example": [("HSBA", "Ranking Member", 2), ("HSIF", None, 14)],
    "john-sample": [("HSAS", None, 8), ("HSAP", None, 20)],
    "senatrice-demo": [("SSCM", "Chairman", 1), ("SSFI", None, 6)],
    "representant-demo": [("HSSY", None, 5)],
}


def seed_committees() -> None:
    from fortuna_common.db import transaction
    from market.committees import sector_map
    from sqlalchemy import text

    with transaction() as c:
        for cid, info in sector_map().items():
            chamber = "senate" if cid.startswith("S") else "house" if cid.startswith("H") else "joint"
            c.execute(text("""INSERT INTO committees (id, chamber, name, label_fr, label_en, sectors)
                              VALUES (:id, :ch, :n, :fr, :en, :sec) ON CONFLICT (id) DO NOTHING"""),
                      {"id": cid, "ch": chamber, "n": info["en"], "fr": info["fr"], "en": info["en"], "sec": info["sectors"]})
        for slug, rows in DEMO_COMMITTEES.items():
            for cid, role, rank in rows:
                c.execute(text("""INSERT INTO person_committees (person_id, committee_id, role, rank)
                                  SELECT id, :c, :r, :k FROM persons WHERE slug = :s AND is_demo
                                  ON CONFLICT DO NOTHING"""), {"c": cid, "r": role, "k": rank, "s": slug})


def seed_benchmarks() -> None:
    """Indices S&P 500 et CAC 40 SIMULÉS sur 5 ans (courbes de performance Pro hors réseau).
    N'écrase jamais un cours réel ; supprimés par --purge (le service market les recharge)."""
    import math
    from datetime import date, timedelta

    from fortuna_common.db import transaction
    from sqlalchemy import text

    today = date.today()
    rows = []
    for sym, base, drift, amp in (("^GSPC", 3700.0, 0.00045, 0.06), ("^FCHI", 6000.0, 0.00025, 0.08)):
        for i in range(5 * 366, -1, -1):
            d = today - timedelta(days=i)
            if d.weekday() < 5:
                n = 5 * 366 - i
                rows.append({"s": sym, "d": d, "c": round(base * math.exp(drift * n) * (1 + amp * math.sin(n / 90)), 2)})
    with transaction() as c:
        c.execute(text("""INSERT INTO benchmark_prices (symbol, date, close) VALUES (:s, :d, :c)
                          ON CONFLICT (symbol, date) DO NOTHING"""), rows)


def seed() -> None:
    import os
    import tempfile

    import test_pipeline as tp
    from collector.connectors.fr_hatvp import FrHatvpConnector
    from collector.connectors.sec_13f import Sec13FConnector
    from collector.connectors.sec_form4 import SecForm4Connector
    from collector.connectors.us_house import UsHouseConnector
    from collector.connectors.us_senate import UsSenateConnector
    from collector.registry import load_registry
    from fakes import FakeHttp
    from fortuna_common.db import transaction
    from market import jobs
    from sqlalchemy import text

    for _, _, t, p, *_ in BOOK:
        tp.PRICES.setdefault(t, p)
    tp.PRICES.update({"SAP.DE": 180, "MC.PA": 650})
    tp.CURRENCY.update({"SAP.DE": "EUR", "MC.PA": "EUR"})
    figi = {c: t for _, c, t, *_ in BOOK}
    q1 = tp.info_table([(n, c, p * s1, s1) for n, c, _, p, s1, _ in BOOK])
    q2 = tp.info_table([(n, c, round(p * 1.12) * s2, s2) for n, c, _, p, _, s2 in BOOK if s2])

    def openfigi(_url, kw):
        return [{"data": [{"ticker": figi[j["idValue"]], "marketSector": "Equity", "exchCode": "US"}]}
                if j["idValue"] in figi else {"warning": "No identifier found."} for j in kw["json"]]

    tickers = {str(i): {"cik_str": 900000 + i, "ticker": t, "title": t} for i, t in enumerate(SIC)}
    routes = [
        ("GET", r"/edgar/data/1/000000000124000001/infotable\.xml", q1),
        ("GET", r"/edgar/data/1/000000000124000002/infotable\.xml", q2),
        ("POST", r"api\.openfigi\.com/v3/mapping", openfigi),
        ("GET", r"www\.sec\.gov/files/company_tickers\.json", tickers),
    ] + [("GET", rf"data\.sec\.gov/submissions/CIK{900000 + i:010d}\.json", {"sic": str(SIC[t])})
         for i, t in enumerate(SIC)] + tp.routes()

    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
        f.write(DEMO_REGISTRY)
    os.environ["REGISTRY_PATH"] = f.name
    os.environ["HOUSE_YEARS"] = "2025"
    load_registry.cache_clear()
    http = FakeHttp(routes)
    for c in (Sec13FConnector, SecForm4Connector, UsHouseConnector, UsSenateConnector, FrHatvpConnector):
        c(http).execute()
    with transaction() as c:
        c.execute(text("UPDATE persons SET is_demo = TRUE WHERE id IN (SELECT person_id FROM person_identifiers "
                       "WHERE external_id IN ('investisseur-demo', 'dirigeant-demo', 'jane example|CA', "
                       "'john sample', 'claire exemple'))"))
    seed_recent()
    seed_recent(RADAR)
    seed_benchmarks()
    seed_committees()
    jobs.refresh_fx(http)
    jobs.enrich(http)
    jobs.refresh_prices(http)
    jobs.compute_all()
    from market import convergence

    convergence.refresh_scores()
    print("Données de démo insérées.")


def purge() -> None:
    from fortuna_common.db import transaction
    from sqlalchemy import text

    with transaction() as c:
        c.execute(text("""CREATE TEMP TABLE demo_sec AS
            SELECT DISTINCT security_id AS id FROM transactions WHERE person_id IN (SELECT id FROM persons WHERE is_demo)
            UNION SELECT DISTINCT security_id FROM holdings WHERE person_id IN (SELECT id FROM persons WHERE is_demo)"""))
        c.execute(text("DELETE FROM ingested_documents WHERE doc_id IN (SELECT DISTINCT source_ref FROM holdings "
                       "WHERE person_id IN (SELECT id FROM persons WHERE is_demo))"))
        c.execute(text("DELETE FROM ingested_documents WHERE doc_id IN (SELECT DISTINCT split_part(source_ref, ':', 1) "
                       "FROM transactions WHERE person_id IN (SELECT id FROM persons WHERE is_demo))"))
        n = c.execute(text("DELETE FROM persons WHERE is_demo")).rowcount
        # titres qui ne servent plus qu'à la démo : supprimés avec leurs cours simulés
        c.execute(text("""DELETE FROM securities s USING demo_sec d WHERE s.id = d.id
            AND NOT EXISTS (SELECT 1 FROM transactions t WHERE t.security_id = s.id)
            AND NOT EXISTS (SELECT 1 FROM holdings h WHERE h.security_id = s.id)"""))
        # cours simulés des titres encore utilisés par de vraies données : rechargés par le service market
        c.execute(text("DELETE FROM prices WHERE security_id IN (SELECT id FROM demo_sec)"))
        c.execute(text("UPDATE securities SET price_checked_at = NULL WHERE id IN (SELECT id FROM demo_sec)"))
        c.execute(text("DELETE FROM fx_rates"))  # taux simulés ; rechargés depuis 2015 par market
        c.execute(text("DELETE FROM benchmark_prices WHERE symbol IN ('^GSPC', '^FCHI')"))  # indices simulés
    print(f"{n} personnes de démo supprimées.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--purge", action="store_true")
    args = ap.parse_args()
    purge() if args.purge else seed()
