"""Bout en bout : connecteurs -> Postgres -> enrichissement/cours -> calcul -> API + Auth."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fakes import FakeHttp, make_pdf, make_zip

FIX = Path(__file__).resolve().parents[2] / "services" / "collector" / "tests" / "fixtures"

REGISTRY = """
- name: Test Investor
  country: US
  category: investor
  organization: Test Capital
  sources: { sec_13f: { cik: "0000000001" } }
- name: Test Exec
  country: US
  category: executive
  organization: Test Motors
  sources: { sec_form4: { cik: "0000000002" } }
- name: Unknown Fund
  country: IT
  category: investor
  sources: { sec_13f: { edgar_name: "Fondo Inesistente" } }
"""


def info_table(rows):
    items = "".join(
        f"<infoTable><nameOfIssuer>{n}</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>{c}</cusip>"
        f"<value>{v}</value><shrsOrPrnAmt><sshPrnamt>{s}</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt></infoTable>"
        for n, c, v, s in rows)
    return f'<informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">{items}</informationTable>'


PRICES = {"AAPL": 170, "GOOGL": 140, "GOOG": 141, "NVDA": 90, "MSFT": 400, "TSLA": 180, "MC.PA": 700, "TTE.PA": 60}
CURRENCY = {"MC.PA": "EUR", "TTE.PA": "EUR"}


def yahoo(url, _kw):
    sym = url.split("/chart/")[1].split("?")[0]
    start = date(2023, 12, 1)
    days = [start + timedelta(days=7 * i) for i in range(0, 110)]
    ts = [int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()) for d in days]
    if sym.endswith("=X"):
        closes = [1.10] * len(days)
        cur = "USD"
    elif sym in PRICES:
        closes = [round(PRICES[sym] * (1 + 0.001 * (d - start).days), 4) for d in days]
        cur = CURRENCY.get(sym, "USD")
    else:
        return (404, {"chart": {"result": None, "error": {"code": "Not Found"}}})
    res = {"meta": {"currency": cur}, "timestamp": ts, "indicators": {"quote": [{"close": closes}]}}
    return {"chart": {"result": [res], "error": None}}


def openfigi(_url, kw):
    known = {"037833100": "AAPL", "02079K305": "GOOGL", "67066G104": "NVDA"}
    return [{"data": [{"ticker": known[j["idValue"]], "figi": "BBG" + j["idValue"], "marketSector": "Equity",
                       "exchCode": "US", "name": known[j["idValue"]]}]} if j["idValue"] in known
            else {"warning": "No identifier found."} for j in kw["json"]]


def routes():
    house_index = b"""<FinancialDisclosure>
      <Member><Prefix>Hon.</Prefix><Last>Example</Last><First>Jane</First><FilingType>P</FilingType>
        <StateDst>CA11</StateDst><Year>2025</Year><FilingDate>1/15/2025</FilingDate><DocID>20026590</DocID></Member>
      <Member><Last>Paper</Last><First>Pat</First><FilingType>P</FilingType><StateDst>TX02</StateDst>
        <Year>2025</Year><FilingDate>1/20/2025</FilingDate><DocID>8221234</DocID></Member>
    </FinancialDisclosure>"""
    senate_data = {"draw": 1, "recordsTotal": 2, "recordsFiltered": 2, "data": [
        ["John", "Sample", "Sample, John (Senator)",
         '<a href="/search/view/ptr/abc-123/" target="_blank">Periodic Transaction Report for 02/10/2025</a>', "02/10/2025"],
        ["John", "Sample", "Sample, John (Senator)",
         '<a href="/search/view/paper/def-456/" target="_blank">Paper report</a>', "01/10/2025"],
    ]}
    sub_13f = {"filings": {"recent": {
        "accessionNumber": ["0000000001-24-000002", "0000000001-24-000001", "0000000001-24-000003"],
        "filingDate": ["2024-08-10", "2024-05-10", "2024-05-11"],
        "reportDate": ["2024-06-30", "2024-03-31", ""],
        "form": ["13F-HR", "13F-HR", "SC 13G"],
        "primaryDocument": ["primary_doc.xml", "primary_doc.xml", "x.htm"],
    }, "files": []}}
    sub_f4 = {"filings": {"recent": {
        "accessionNumber": ["0000000002-24-000001"], "filingDate": ["2024-03-16"], "reportDate": ["2024-03-15"],
        "form": ["4"], "primaryDocument": ["xslF345X05/form4.xml"]}, "files": []}}
    q1 = info_table([("APPLE INC", "037833100", 17000, 100), ("ALPHABET INC", "02079K305", 7500, 50)])
    q2 = info_table([("APPLE INC", "037833100", 31500, 150), ("NVIDIA CORP", "67066G104", 1200, 10)])
    hatvp_csv = ("civilite;prenom;nom;classement;type_mandat;qualite;type_document;departement;date_publication;"
                 "date_depot;nom_fichier;url_dossier;open_data;statut_publication;id_origine;url_photo\n"
                 "Mme;Claire;EXEMPLE;exemple-claire;depute;Députée;di;75;;;;;exemple-di.xml;;;\n")
    return [
        ("GET", r"data\.sec\.gov/submissions/CIK0000000001\.json", sub_13f),
        ("GET", r"data\.sec\.gov/submissions/CIK0000000002\.json", sub_f4),
        ("GET", r"data\.sec\.gov/submissions/CIK0000320193\.json", {"sic": "3571", "sicDescription": "Electronic Computers"}),
        ("GET", r"data\.sec\.gov/submissions/CIK0001045810\.json", {"sic": "3674", "sicDescription": "Semiconductors"}),
        ("GET", r"data\.sec\.gov/submissions/CIK0001652044\.json", {"sic": "7370", "sicDescription": "Services-Computer Programming"}),
        ("GET", r"/edgar/data/1/\d+/index\.json", {"directory": {"item": [{"name": "primary_doc.xml"}, {"name": "infotable.xml"}]}}),
        ("GET", r"/edgar/data/1/000000000124000001/infotable\.xml", q1),
        ("GET", r"/edgar/data/1/000000000124000002/infotable\.xml", q2),
        ("GET", r"/edgar/data/2/000000000224000001/form4\.xml", (FIX / "form4.xml").read_bytes()),
        ("GET", r"browse-edgar", '<feed xmlns="http://www.w3.org/2005/Atom"></feed>'),
        ("GET", r"www\.sec\.gov/files/company_tickers\.json", {
            "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
            "1": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA CORP"},
            "2": {"cik_str": 1652044, "ticker": "GOOGL", "title": "Alphabet Inc."},
            "3": {"cik_str": 1652044, "ticker": "GOOG", "title": "Alphabet Inc."}}),
        ("GET", r"financial-pdfs/2025FD\.zip", make_zip("2025FD.xml", house_index)),
        ("GET", r"ptr-pdfs/2025/20026590\.pdf", make_pdf((FIX / "house_ptr.txt").read_text().splitlines())),
        ("GET", r"efdsearch\.senate\.gov/search/home/", '<input type="hidden" name="csrfmiddlewaretoken" value="tok123">'),
        ("POST", r"efdsearch\.senate\.gov/search/home/", "ok"),
        ("POST", r"efdsearch\.senate\.gov/search/report/data/", senate_data),
        ("GET", r"efdsearch\.senate\.gov/search/view/ptr/abc-123/", (FIX / "senate_ptr.html").read_bytes()),
        ("GET", r"hatvp\.fr/livraison/opendata/liste\.csv", hatvp_csv),
        ("GET", r"hatvp\.fr/livraison/dossiers/exemple-di\.xml", (FIX / "hatvp_di.xml").read_bytes()),
        ("POST", r"api\.openfigi\.com/v3/mapping", openfigi),
        ("GET", r"query1\.finance\.yahoo\.com/v8/finance/chart/", yahoo),
    ]


@pytest.fixture(scope="module")
def pipeline(tmp_path_factory, monkeypatch_module):
    reg = tmp_path_factory.mktemp("reg") / "registry.yaml"
    reg.write_text(REGISTRY)
    monkeypatch_module.setenv("REGISTRY_PATH", str(reg))
    monkeypatch_module.setenv("HOUSE_YEARS", "2025")
    from collector.connectors.fr_hatvp import FrHatvpConnector
    from collector.connectors.sec_13f import Sec13FConnector
    from collector.connectors.sec_form4 import SecForm4Connector
    from collector.connectors.us_house import UsHouseConnector
    from collector.connectors.us_senate import UsSenateConnector
    from collector.registry import load_registry
    from market import jobs

    load_registry.cache_clear()
    http = FakeHttp(routes())
    counts = {c.name: c(http).execute() for c in
              (Sec13FConnector, SecForm4Connector, UsHouseConnector, UsSenateConnector, FrHatvpConnector)}
    # 2e passage : idempotent (documents déjà ingérés)
    again = {c.name: c(http).execute() for c in (Sec13FConnector, UsHouseConnector, UsSenateConnector)}
    jobs.refresh_fx(http)
    jobs.enrich(http)
    jobs.refresh_prices(http)
    jobs.compute_all()
    return {"counts": counts, "again": again, "http": http}


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


@pytest.fixture(scope="module")
def api(pipeline):
    from app.main import app as api_app  # services/api

    return TestClient(api_app)


def test_ingestion_counts(pipeline):
    c = pipeline["counts"]
    assert c["sec_13f"] == 4          # 2 lignes x 2 trimestres
    assert c["sec_form4"] == 2
    assert c["us_house"] == 5
    assert c["us_senate"] == 3
    assert c["fr_hatvp"] == 3          # TotalEnergies, LVMH, SCI (non cotée)
    assert all(v == 0 for v in pipeline["again"].values())
    assert not any("8221234" in call for call in pipeline["http"].calls)  # PTR papier ignoré


def test_persons_and_search(api):
    r = api.get("/persons").json()
    names = {p["full_name"] for p in r["items"]}
    assert names == {"Test Investor", "Test Exec", "Jane Example", "John Sample", "Claire Exemple"}
    assert api.get("/persons", params={"q": "exempl"}).json()["items"][0]["full_name"] in {"Claire Exemple", "Jane Example"}
    assert {p["full_name"] for p in api.get("/persons", params={"country": "FR"}).json()["items"]} == {"Claire Exemple"}
    s = api.get("/search", params={"q": "alphabet"}).json()
    assert {x["ticker"] for x in s["securities"]} >= {"GOOGL", "GOOG"}


def test_holders_by_stock_name(api):
    r = api.get("/holders", params={"q": "alphabet"}).json()
    assert {s["ticker"] for s in r["securities"]} >= {"GOOGL", "GOOG"}
    # Jane a acheté GOOGL ; Test Investor l'a soldé au T2 ; John a vendu GOOG sans achat connu
    assert [h["full_name"] for h in r["holders"]] == ["Jane Example"]
    assert api.get("/holders", params={"q": "AAPL"}).json()["holders"][0]["full_name"] == "Test Investor"


def test_13f_profile(api):
    slug = "test-investor"
    p = api.get(f"/persons/{slug}").json()
    assert p["n_positions"] == 2 and p["total_value_usd"] > 0 and p["perf_pct"] is not None
    pos = {x["ticker"]: x for x in api.get(f"/persons/{slug}/positions").json()}
    assert set(pos) == {"AAPL", "NVDA"}
    assert pos["AAPL"]["shares"] == 150
    assert pos["AAPL"]["cost_usd"] == pytest.approx(100 * 170 + 50 * 210)
    assert pos["AAPL"]["sector"] == "Technologie"
    assert sum(x["weight_pct"] for x in pos.values()) == pytest.approx(100)
    sectors = api.get(f"/persons/{slug}/sectors").json()
    assert sectors[0]["sector"] == "Technologie"
    snaps = api.get(f"/persons/{slug}/transactions").json()["snapshots"]
    assert [s["as_of_date"] for s in snaps] == ["2024-06-30", "2024-03-31"]


def test_activity_profile(api):
    """Profil sans patrimoine connu : flux d'achats/ventes lisibles (compteurs, volumes, mensuel, titres)."""
    p = api.get("/persons/jane-example").json()
    assert p["profile_kind"] == "activity"
    assert (p["n_buys"], p["n_sells"]) == (3, 2)  # l'option TSLA est un achat, l'obligation aussi
    assert p["buy_volume_usd"] > 0 and p["sell_volume_usd"] > 0
    act = api.get("/persons/jane-example/activity").json()
    assert sum(m["n_buys"] for m in act["monthly"]) == 3 and sum(m["n_sells"] for m in act["monthly"]) == 2
    top = {r["ticker"]: r for r in act["top"]}
    assert top["GOOGL"]["n_buys"] == 1 and top["GOOGL"]["buy_usd"] == pytest.approx(3000000.5)
    assert api.get("/persons/test-investor").json()["profile_kind"] == "portfolio"
    assert api.get("/persons", params={"sort": "volume"}).json()["items"][0]["buy_volume_usd"] > 0


def test_stock_act_profile(api):
    tx = api.get("/persons/jane-example/transactions").json()
    assert tx["total"] == 5
    assert {t["tx_type"] for t in tx["items"]} == {"BUY", "SELL"}
    buys = api.get("/persons/jane-example/transactions", params={"type": "BUY"}).json()
    assert all(t["tx_type"] == "BUY" for t in buys["items"])
    pos = {x["ticker"]: x for x in api.get("/persons/jane-example/positions").json()}
    assert "GOOGL" in pos and pos["GOOGL"]["basis"] == "transactions"


def test_hatvp_profile_eur(api):
    pos = {x["ticker"]: x for x in api.get("/persons/claire-exemple/positions").json()}
    assert set(pos) == {"TTE", "MC"}
    assert pos["TTE"]["cost_usd"] == pytest.approx(4520 * 1.10)
    unlisted = api.get("/persons/claire-exemple/unlisted").json()
    assert [u["asset_description"] for u in unlisted] == ["SCI des Orangers"]
    assert api.get("/persons/claire-exemple").json()["unlisted_value_usd"] == pytest.approx(150000 * 1.10)


def test_security_page_and_feed(api):
    s = api.get("/securities/AAPL").json()
    assert s["sector"] == "Technologie" and s["last_price"] and s["prices"]
    assert {h["full_name"] for h in s["holders"]} == {"Test Investor", "John Sample"}
    assert api.get("/securities/NOPE").status_code == 404
    assert api.get("/persons/test-investor/photo").status_code == 404
    feed = api.get("/transactions/recent").json()
    assert feed and feed[0]["tx_date"] >= feed[-1]["tx_date"]
    assert api.get("/fx").json()["EUR"] == pytest.approx(1.10)
    assert api.get("/overview").json()["totals"]["persons"] == 5


def test_cached_photo_is_served(api):
    from fortuna_common.db import transaction
    from sqlalchemy import text

    jpeg = b"\xff\xd8\xff\xe0fake-jpeg"
    with transaction() as c:
        pid = c.execute(text("SELECT id FROM persons WHERE slug='jane-example'")).scalar_one()
        c.execute(text("UPDATE persons SET photo_url='https://example.org/x.jpg' WHERE id=:p"), {"p": pid})
        c.execute(text("INSERT INTO person_photos (person_id, content_type, data, source_url) VALUES (:p, 'image/jpeg', :d, "
                       "'https://example.org/x.jpg') ON CONFLICT DO NOTHING"), {"p": pid, "d": jpeg})
    r = api.get("/persons/jane-example/photo")
    assert r.status_code == 200 and r.content == jpeg and r.headers["content-type"] == "image/jpeg"
    assert api.get("/persons/jane-example").json()["photo_url"] == "/api/persons/jane-example/photo"


def test_auth_flow(pipeline):
    import importlib.util
    import sys

    # les services api et auth ont tous deux un package `app` : on charge celui d'auth sous un autre nom
    spec = importlib.util.spec_from_file_location(
        "auth_main", Path(__file__).resolve().parents[2] / "services" / "auth" / "app" / "main.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["auth_main"] = mod
    spec.loader.exec_module(mod)
    c = TestClient(mod.app)

    r = c.post("/register", json={"email": "Alice@Example.org", "password": "motdepasse1", "display_name": "Alice"})
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    assert r.json()["settings"]["currency"] == "USD"
    assert c.post("/register", json={"email": "alice@example.org", "password": "motdepasse1", "display_name": "A2"}).status_code == 409
    assert c.post("/register", json={"email": "bad", "password": "short", "display_name": "x"}).status_code == 422
    assert c.post("/login", json={"email": "alice@example.org", "password": "wrong-pass"}).status_code == 401
    token = c.post("/login", json={"email": "alice@example.org", "password": "motdepasse1"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert c.get("/me").status_code == 401
    assert c.get("/me", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get("/me", headers=h).json()["user"]["email"] == "alice@example.org"

    s = {"currency": "GBP", "theme": "dark", "default_country": "DE", "hide_small_positions": True, "email_alerts": True,
         "language": "en"}
    assert c.put("/settings", json=s, headers=h).json() == s
    assert c.get("/settings", headers=h).json() == s
    assert c.put("/settings", json={**s, "currency": "JPY"}, headers=h).status_code == 422
    assert c.put("/settings", json={**s, "language": "de"}, headers=h).status_code == 422

    assert c.put("/favorites/test-investor", headers=h).status_code == 204
    assert c.put("/favorites/test-investor", headers=h).status_code == 204  # idempotent
    assert c.put("/favorites/inconnu", headers=h).status_code == 404
    favs = c.get("/favorites", headers=h).json()
    assert [f["slug"] for f in favs] == ["test-investor"] and favs[0]["total_value_usd"] > 0
    assert c.delete("/favorites/test-investor", headers=h).status_code == 204
    assert c.get("/favorites", headers=h).json() == []

    assert c.patch("/me", json={"display_name": "Alice B."}, headers=h).json()["display_name"] == "Alice B."
    assert c.put("/password", json={"current_password": "x", "new_password": "nouveau-mdp"}, headers=h).status_code == 400
    assert c.put("/password", json={"current_password": "motdepasse1", "new_password": "nouveau-mdp"}, headers=h).status_code == 204
    assert c.post("/login", json={"email": "alice@example.org", "password": "nouveau-mdp"}).status_code == 200
    assert c.delete("/me", headers=h).status_code == 204
    assert c.get("/me", headers=h).status_code == 401


def test_manual_photo_import(api, tmp_path):
    import io

    from PIL import Image

    from market import photos

    buf = io.BytesIO()
    Image.new("RGB", (400, 600), (20, 40, 80)).save(buf, "PNG")
    (tmp_path / "test-investor.png").write_bytes(buf.getvalue())
    (tmp_path / "unknown-slug.png").write_bytes(buf.getvalue())
    (tmp_path / "notes.txt").write_text("ignoré")
    assert photos.import_photos(tmp_path) == 1
    r = api.get("/persons/test-investor/photo")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert api.get("/persons/test-investor").json()["photo_url"] == "/api/persons/test-investor/photo"
