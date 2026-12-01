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
    jobs.enrich(http)
    jobs.refresh_prices(http)
    jobs.compute_all()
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
    print(f"{n} personnes de démo supprimées.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--purge", action="store_true")
    args = ap.parse_args()
    purge() if args.purge else seed()
