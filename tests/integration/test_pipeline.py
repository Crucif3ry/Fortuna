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


def _user(email: str, plan: str) -> int:
    from fortuna_common.db import transaction
    from sqlalchemy import text

    with transaction() as c:
        return c.execute(text("""INSERT INTO users (email, password_hash, display_name, plan) VALUES (:e, 'x', 'T', :p)
                                 ON CONFLICT (email) DO UPDATE SET plan = EXCLUDED.plan RETURNING id"""),
                         {"e": email, "p": plan}).scalar_one()


def _bearer(uid: int) -> dict:
    import jwt

    return {"Authorization": "Bearer " + jwt.encode({"sub": str(uid)}, "x" * 40, algorithm="HS256")}


@pytest.fixture(scope="module")
def api(pipeline):
    """Client Pro : les tests de contenu voient l'historique complet (les limites gratuites sont testées à part)."""
    from app.main import app as api_app  # services/api

    return TestClient(api_app, headers=_bearer(_user("pro@example.org", "pro")))


@pytest.fixture(scope="module")
def api_free(pipeline):
    """Visiteur gratuit. Les profils de la fixture sont épinglés dans le Top 10 gratuit (le verrouillage des fiches
    hors Top 10 est testé à part)."""
    from app.main import app as api_app
    from fortuna_common.db import transaction
    from sqlalchemy import text

    with transaction() as c:
        c.execute(text("UPDATE persons SET free_pinned = TRUE"))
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
    pos = {x["ticker"]: x for x in api.get(f"/persons/{slug}/positions").json()["items"]}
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
    pos = {x["ticker"]: x for x in api.get("/persons/jane-example/positions").json()["items"]}
    assert "GOOGL" in pos and pos["GOOGL"]["basis"] == "transactions"


def test_hatvp_profile_eur(api):
    pos = {x["ticker"]: x for x in api.get("/persons/claire-exemple/positions").json()["items"]}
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
    url = api.get("/persons/jane-example").json()["photo_url"]
    assert url.startswith("/api/persons/jane-example/photo?v=")
    # URL versionnée : cache immuable ; ETag -> 304 ; vignette 96 px (repli sur la grande si absente)
    r = api.get(url.removeprefix("/api"))
    assert "immutable" in r.headers["cache-control"]
    assert api.get("/persons/jane-example/photo", headers={"If-None-Match": r.headers["etag"]}).status_code == 304
    with transaction() as c:
        c.execute(text("UPDATE person_photos SET data_sm=:d WHERE person_id=:p"), {"p": pid, "d": b"small"})
    assert api.get("/persons/jane-example/photo", params={"s": "sm"}).content == b"small"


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
    assert api.get("/persons/test-investor").json()["photo_url"].startswith("/api/persons/test-investor/photo?v=")


def test_free_plan_limits(api, api_free):
    from fortuna_common.db import transaction
    from sqlalchemy import text

    # une opération récente (dans les 30 jours) visible en gratuit, les anciennes verrouillées
    with transaction() as c:
        pid, sid = c.execute(text("""SELECT t.person_id, t.security_id FROM transactions t JOIN persons p ON p.id = t.person_id
                                     WHERE p.slug = 'jane-example' AND t.security_id IS NOT NULL LIMIT 1""")).first()
        c.execute(text("""INSERT INTO transactions (person_id, security_id, source, source_ref, tx_date, tx_type, asset_description,
                                                    amount_min, amount_max, currency)
                          VALUES (:p, :s, 'us_house', 'recent-test', current_date - 3, 'BUY', 'recent-test', 1001, 15000, 'USD')"""),
                     {"p": pid, "s": sid})
    pro = api.get("/persons/jane-example/transactions").json()
    free = api_free.get("/persons/jane-example/transactions").json()
    assert pro["locked"] == 0 and pro["history_days"] is None
    assert free["history_days"] == 30 and free["total"] == 1 and len(free["items"]) == 1
    assert free["locked"] == pro["total"] - 1 > 0
    assert all(date.fromisoformat(t["tx_date"]) >= date.today() - timedelta(days=30) for t in free["items"])
    assert all(date.fromisoformat(t["tx_date"]) >= date.today() - timedelta(days=30)
               for t in api_free.get("/transactions/recent").json())
    assert api_free.get("/plan").json()["plan"] == "free" and api.get("/plan").json()["plan"] == "pro"

    # fonctions Pro : 402 en gratuit
    for url in ("/persons/test-investor/export.csv", "/persons/test-investor/performance?period=3y", "/insiders"):
        r = api_free.get(url)
        assert r.status_code == 402 and r.json()["detail"]["code"] == "pro_required", url
    # gratuit : rendement brut 1 an, ni indice ni courbe ajustée au délai (jamais envoyés)
    perf = api_free.get("/persons/test-investor/performance").json()
    assert perf["locked"] and "benchmark" not in perf and "delayed_return_pct" not in perf
    assert all(p["benchmark"] is None and p["delayed"] is None for p in perf["points"])
    csv_text = api.get("/persons/jane-example/export.csv", params={"kind": "transactions"}).text
    assert csv_text.lstrip("\ufeff").startswith("tx_date;") and "recent-test" in csv_text and csv_text.count("\n") == pro["total"] + 1
    assert api.get("/persons/test-investor/export.csv").headers["content-type"].startswith("text/csv")
    ins = api.get("/insiders", params={"days": 180})
    assert ins.status_code == 200 and ins.json()["days"] == 180
    assert api.get("/insiders", params={"days": 1000}).status_code == 422

    # troncature du portefeuille en gratuit
    with transaction() as c:
        pid = c.execute(text("SELECT id FROM persons WHERE slug='test-investor'")).scalar_one()
        secs = [c.execute(text("""INSERT INTO securities (name, market_symbol) VALUES (:n, :n)
                                     ON CONFLICT (market_symbol) DO UPDATE SET name = EXCLUDED.name RETURNING id"""),
                          {"n": f"ZZTEST{i}"}).scalar_one() for i in range(12)]
        for i, s in enumerate(secs):
            c.execute(text("""INSERT INTO positions (person_id, security_id, shares, value_usd, cost_usd, basis)
                              VALUES (:p, :s, 1, :v, :v, 'holdings') ON CONFLICT (person_id, security_id)
                              DO UPDATE SET value_usd = EXCLUDED.value_usd"""), {"p": pid, "s": s, "v": 1000 + i})
    full = api.get("/persons/test-investor/positions").json()
    cut = api_free.get("/persons/test-investor/positions").json()
    assert full["locked"] == 0 and len(full["items"]) >= 12
    assert len(cut["items"]) == 10 and cut["locked"] == len(full["items"]) - 10
    assert abs(cut["locked_value_usd"] - sum(x["value_usd"] for x in full["items"][10:])) < 1e-6


def test_api_key_business_and_quotas(api_free, monkeypatch):
    from fortuna_common.access import new_api_key
    from fortuna_common.db import transaction
    from sqlalchemy import text

    key, prefix, digest = new_api_key()
    assert key.startswith("sk_live_")
    uid = _user("dev@example.org", "business")
    with transaction() as c:
        c.execute(text("INSERT INTO api_keys (user_id, name, prefix, key_hash) VALUES (:u, 'ci', :p, :h)"),
                  {"u": uid, "p": prefix, "h": digest})
    r = api_free.get("/plan", headers={"X-API-Key": key})
    assert r.json() == {"plan": "business", "via": "api_key", "free_history_days": 30, "free_positions": 10,
                        "free_profiles": 10}
    assert r.headers["X-RateLimit-Limit"] == "100000" and int(r.headers["X-RateLimit-Remaining"]) < 100000
    assert api_free.get("/insiders", headers={"X-API-Key": key}).status_code == 200
    assert api_free.get("/insiders", headers={"X-API-Key": key + "x"}).status_code == 402
    # export massif : Business seulement
    bulk = api_free.get("/export/bulk.csv", params={"kind": "transactions"}, headers={"X-API-Key": key})
    assert bulk.status_code == 200 and bulk.text.lstrip("\ufeff").startswith("person_slug;tx_date;")
    assert int(bulk.headers["X-Rows"]) > 0
    assert api_free.get("/export/bulk.csv", params={"kind": "persons"}, headers={"X-API-Key": key}).text.count("\n") > 3
    pro = _bearer(_user("pro@example.org", "pro"))
    assert api_free.get("/export/bulk.csv", headers=pro).json()["detail"]["code"] == "business_required"
    # quotas : par minute puis par mois (compteurs en base, par compte)
    monkeypatch.setenv("API_PER_MINUTE", "6")
    codes = [api_free.get("/plan", headers={"X-API-Key": key}).status_code for _ in range(6)]
    assert codes[-1] == 429 and 200 in codes
    r = api_free.get("/plan", headers={"X-API-Key": key})
    assert r.json()["detail"]["code"] == "rate_limited" and r.headers["Retry-After"] == "60"
    monkeypatch.setenv("API_PER_MINUTE", "1000")
    monkeypatch.setenv("API_MONTHLY_QUOTA", "5")
    r = api_free.get("/plan", headers={"X-API-Key": key})
    assert r.status_code == 429 and r.json()["detail"]["code"] == "quota_exceeded"
    monkeypatch.delenv("API_MONTHLY_QUOTA")
    # une clé d'un compte redescendu en Pro (ou gratuit) ne donne plus rien : visiteur anonyme
    with transaction() as c:
        c.execute(text("UPDATE users SET plan = 'pro' WHERE id = :u"), {"u": uid})
    assert api_free.get("/plan", headers={"X-API-Key": key}).json()["plan"] == "free"
    with transaction() as c:
        c.execute(text("UPDATE users SET plan = 'business' WHERE id = :u"), {"u": uid})
        c.execute(text("UPDATE api_keys SET revoked_at = now() WHERE key_hash = :h"), {"h": digest})
    assert api_free.get("/insiders", headers={"X-API-Key": key}).status_code == 402


def test_free_top10_profiles(api, api_free):
    """Gratuit : Top 10 des personnalités (épinglées, puis suivies, puis valeur + flux) ; les autres fiches sont
    listées mais verrouillées, leurs données détaillées jamais envoyées (402 profile_locked)."""
    from fortuna_common.db import transaction
    from sqlalchemy import text

    with transaction() as c:
        c.execute(text("UPDATE persons SET free_pinned = FALSE"))
        for i in range(12):
            c.execute(text("""INSERT INTO persons (slug, full_name, category, country) VALUES (:s, :n, 'investor', 'US')
                              ON CONFLICT (slug) DO NOTHING"""), {"s": f"top-filler-{i}", "n": f"Top Filler {i}"})
        c.execute(text("UPDATE persons SET free_pinned = TRUE WHERE slug = 'top-filler-11'"))
    try:
        free = api_free.get("/persons", params={"limit": 100}).json()
        pro = api.get("/persons", params={"limit": 100}).json()
        assert free["free_profiles"] == 10 and pro["free_profiles"] is None
        assert sum(not p["locked"] for p in free["items"]) == 10 and not any(p["locked"] for p in pro["items"])
        unlocked = {p["slug"] for p in free["items"] if not p["locked"]}
        assert "top-filler-11" in unlocked  # épinglé
        assert "test-investor" in unlocked  # gros portefeuille 13F
        locked = next(p["slug"] for p in free["items"] if p["locked"])
        d = api_free.get(f"/persons/{locked}").json()
        assert d["locked"] is True and d["total_value_usd"] is None and d["perf_1y"] is None and d["full_name"]
        assert api.get(f"/persons/{locked}").json()["locked"] is False
        for part in ("positions", "transactions", "activity", "sectors", "unlisted", "performance"):
            r = api_free.get(f"/persons/{locked}/{part}")
            assert r.status_code == 402 and r.json()["detail"]["code"] == "profile_locked", part
            assert api.get(f"/persons/{locked}/{part}").status_code == 200, part
        assert api_free.get("/persons/test-investor/positions").status_code == 200
    finally:
        with transaction() as c:
            c.execute(text("DELETE FROM persons WHERE slug LIKE 'top-filler-%'"))
            c.execute(text("UPDATE persons SET free_pinned = TRUE"))


def test_stripe_webhook(pipeline, api_free, monkeypatch):
    """Facturation prête pour Stripe : événements signés, idempotents, prix → palier, résiliation → gratuit."""
    import json
    import sys

    from fortuna_common import billing

    mod = sys.modules["auth_main"]
    c = TestClient(mod.app)
    mod._attempts.clear()
    tok = c.post("/register", json={"email": "stripe@example.org", "password": "motdepasse1", "display_name": "Stripe"}).json()
    uid, h = tok["user"]["id"], {"Authorization": f"Bearer {tok['token']}"}
    secret = "whsec_test"
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("STRIPE_PRICE_PRO_MONTHLY", "price_pro_m")
    monkeypatch.setenv("STRIPE_PRICE_PRO_YEARLY", "price_pro_y")
    monkeypatch.setenv("STRIPE_PRICE_BUSINESS_MONTHLY", "price_biz_m")

    def post(evt, sig=None):
        body = json.dumps(evt).encode()
        return c.post("/billing/webhook", content=body,
                      headers={"Stripe-Signature": sig or billing.sign(body, secret), "Content-Type": "application/json"})

    def sub(status, price, sid="sub_1"):
        return {"id": sid, "object": "subscription", "customer": "cus_1", "status": status,
                "metadata": {"user_id": str(uid)}, "current_period_end": 1900000000,
                "items": {"data": [{"price": {"id": price}}]}}

    evt = {"id": "evt_1", "type": "customer.subscription.updated", "data": {"object": sub("active", "price_pro_y")}}
    assert post(evt, sig="t=1,v1=deadbeef").status_code == 400  # signature invalide / trop ancienne
    assert post(evt).json() == {"received": True, "plan": "pro"}
    assert post(evt).json()["duplicate"] is True  # rejeu : sans effet
    b = c.get("/billing", headers=h).json()
    assert b["plan"] == "pro" and b["billing_interval"] == "year" and b["has_customer"] and b["mode"] == "simulation"
    assert api_free.get("/plan", headers=h).json()["plan"] == "pro"
    # paiement réussi via Checkout : l'abonnement est relu chez Stripe (simulé ici), client retrouvé par son id
    monkeypatch.setattr(billing, "get_subscription", lambda sid: {**sub("active", "price_biz_m", sid), "metadata": {}})
    evt = {"id": "evt_2", "type": "checkout.session.completed",
           "data": {"object": {"customer": "cus_1", "subscription": "sub_2", "client_reference_id": None}}}
    assert post(evt).json()["plan"] == "business"
    assert c.get("/me", headers=h).json()["user"]["plan"] == "business"
    # résiliation à l'échéance (ou impayé définitif) : retour au gratuit
    evt = {"id": "evt_3", "type": "customer.subscription.deleted", "data": {"object": sub("canceled", "price_biz_m", "sub_2")}}
    assert post(evt).json()["plan"] == "free"
    assert api_free.get("/plan", headers=h).json()["plan"] == "free"
    # prix inconnu : pas d'accès payant
    evt = {"id": "evt_4", "type": "customer.subscription.updated", "data": {"object": sub("active", "price_autre")}}
    assert post(evt).json()["plan"] == "free"
    # simulation (sans clé Stripe) : le Checkout applique directement le palier, sans URL de paiement
    r = c.post("/billing/checkout", json={"plan": "pro", "interval": "year"}, headers=h).json()
    assert r == {"mode": "simulation", "plan": "pro", "url": None}
    assert c.post("/billing/checkout", json={"plan": "business", "interval": "year"}, headers=h).status_code == 422
    assert c.post("/billing/checkout", json={"plan": "pro"}, headers=h).status_code == 409
    assert c.post("/billing/portal", headers=h).json()["detail"]["code"] == "no_subscription"
    monkeypatch.delenv("STRIPE_WEBHOOK_SECRET")
    assert post({"id": "evt_5", "type": "x", "data": {"object": {}}}).status_code == 503


def test_auth_pro_features(pipeline, api_free, monkeypatch):
    import sys

    from fortuna_common import notify

    mod = sys.modules["auth_main"]  # chargé par test_auth_flow
    monkeypatch.setenv("DEMO_ADMIN", "true")
    mod.seed_demo_admin()
    mod.seed_demo_admin()  # idempotent
    c = TestClient(mod.app)
    r = c.post("/login", json={"email": "admin", "password": "admin"})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["plan"] == "pro" and r.json()["user"]["is_admin"] is True
    admin = {"Authorization": f"Bearer {r.json()['token']}"}
    # compte de démonstration : sélecteur de palier libre (gratuit / Pro / Business), repart en Pro à la connexion
    for plan in ("business", "free"):
        assert c.put("/plan", json={"plan": plan}, headers=admin).status_code == 200
        assert api_free.get("/plan", headers=admin).json()["plan"] == plan
    r = c.post("/login", json={"email": "admin", "password": "admin"})
    assert r.json()["user"]["plan"] == "pro"
    admin = {"Authorization": f"Bearer {r.json()['token']}"}
    assert api_free.get("/plan", headers=admin).json()["plan"] == "pro"
    assert api_free.get("/plan").json()["plan"] == "free"  # visiteur déconnecté = gratuit

    tok = c.post("/register", json={"email": "bob@example.org", "password": "motdepasse1", "display_name": "Bob"}).json()
    assert tok["user"]["plan"] == "free"
    h = {"Authorization": f"Bearer {tok['token']}"}
    # gratuit : alertes et clés API refusées
    assert c.put("/alerts/test-investor", json={"by_email": True}, headers=h).status_code == 402
    assert c.post("/api-keys", json={"name": "x"}, headers=h).status_code == 402
    # bascule simulée vers Pro : l'API applique immédiatement le nouveau plan
    assert c.put("/plan", json={"plan": "pro"}, headers=h).json()["plan"] == "pro"
    assert api_free.get("/plan", headers=h).json()["plan"] == "pro"
    assert c.get("/me", headers=h).json()["user"]["plan"] == "pro"

    hook = "https://discord.com/api/webhooks/123456789012345678/" + "a" * 68
    assert c.put("/alerts/test-investor", json={"by_email": False, "discord_webhook": "https://evil.example/x"},
                 headers=h).status_code == 422
    assert c.put("/alerts/test-investor", json={"by_email": False, "sms_number": "0612"}, headers=h).status_code == 422
    assert c.put("/alerts/test-investor", json={"by_email": False}, headers=h).status_code == 422
    r = c.put("/alerts/test-investor", json={"by_email": True, "discord_webhook": hook, "sms_number": "+33 6 12 34 56 78"},
              headers=h)
    assert r.status_code == 200 and r.json()["sms_number"] == "+33612345678"
    assert [a["slug"] for a in c.get("/alerts", headers=h).json()["alerts"]] == ["test-investor"]
    sent = []
    monkeypatch.setattr(notify, "send_discord", lambda url, msg, **kw: sent.append((url, msg)))
    assert c.post("/alerts/test-discord", json={"webhook": hook}, headers=h).json() == {"ok": True}
    assert sent and sent[0][0] == hook
    assert c.post("/alerts/test-discord", json={"webhook": "http://169.254.169.254/latest"}, headers=h).status_code == 422

    # alertes : une nouvelle opération est envoyée une seule fois, e-mail/SMS sans fournisseur = not_configured
    from fortuna_common.db import fetch_all, transaction
    from market import alerts
    from sqlalchemy import text

    with transaction() as cx:
        cx.execute(text("UPDATE user_alerts SET last_checked_at = now() - interval '1 minute'"))
        pid = cx.execute(text("SELECT id FROM persons WHERE slug='test-investor'")).scalar_one()
        cx.execute(text("""INSERT INTO transactions (person_id, source, source_ref, tx_date, tx_type, asset_description,
                                                     amount, currency) VALUES (:p, 'sec_form4', 'alert-test', current_date,
                                                     'BUY', 'Test Corp', 50000, 'USD')"""), {"p": pid})
    sent.clear()
    monkeypatch.setattr(notify, "send_discord", lambda url, msg, **kw: sent.append(msg))
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert alerts.dispatch() == 1
    assert len(sent) == 1 and "Test Corp" in sent[0] and "▲ Achat" in sent[0]
    assert alerts.dispatch() == 0  # déjà envoyée
    with transaction() as cx:
        st = {r["channel"]: r["status"] for r in fetch_all(cx, "SELECT channel, status FROM alert_deliveries")}
    # sans fournisseur : e-mail et SMS gardés dans la boîte d'envoi de démonstration (rien n'est envoyé)
    assert st == {"email": "outbox", "discord": "sent", "sms": "outbox"}

    # Pro : 3 webhooks Discord distincts au plus (Business : illimité)
    with transaction() as cx:
        slugs = [r[0] for r in cx.execute(text("SELECT slug FROM persons WHERE slug <> 'test-investor' ORDER BY id LIMIT 3"))]
    for i, slug in enumerate(slugs):
        r = c.put(f"/alerts/{slug}", json={"by_email": False, "discord_webhook": hook[:-1] + "bcd"[i]}, headers=h)
        assert r.status_code == (409 if i == 2 else 200), (slug, r.text)
    assert r.json()["detail"]["code"] == "webhook_limit"
    assert c.put(f"/alerts/{slugs[2]}", json={"by_email": False, "discord_webhook": hook}, headers=h).status_code == 200

    # console développeur (Business) : la clé n'est montrée qu'une fois, donne l'accès à l'API, révocable
    assert c.post("/api-keys", json={"name": "script"}, headers=h).json()["detail"]["code"] == "business_required"
    assert c.put("/plan", json={"plan": "business"}, headers=h).json()["plan"] == "business"
    assert c.put("/plan", json={"plan": "pro"}, headers=h).json()["detail"]["code"] == "downgrade_not_allowed"
    assert c.put(f"/alerts/{slugs[2]}", json={"by_email": False, "discord_webhook": hook[:-1] + "z"}, headers=h).status_code == 200
    k = c.post("/api-keys", json={"name": "script"}, headers=h).json()
    assert k["key"].startswith("sk_live_") and k["prefix"] == k["key"][:12]
    listed = c.get("/api-keys", headers=h).json()
    assert len(listed) == 1 and "key" not in listed[0] and "key_hash" not in listed[0]
    assert api_free.get("/insiders", headers={"X-API-Key": k["key"]}).status_code == 200
    assert c.get("/api-keys", headers=h).json()[0]["month_requests"] == 1
    assert c.get("/api-usage", headers=h).json()["monthly_quota"] == 100000
    assert api_free.get("/insiders", headers={"X-API-Key": k["key"]}).status_code == 200
    assert c.delete(f"/api-keys/{k['id']}", headers=admin).status_code == 204  # clé d'un autre : sans effet
    assert api_free.get("/insiders", headers={"X-API-Key": k["key"]}).status_code == 200
    assert c.delete(f"/api-keys/{k['id']}", headers=h).status_code == 204
    assert api_free.get("/insiders", headers={"X-API-Key": k["key"]}).status_code == 402
    # l'utilisateur ne peut pas résilier lui-même ; fin d'abonnement (webhook du prestataire) -> gratuit
    assert c.put("/plan", json={"plan": "free"}, headers=h).status_code == 409
    from fortuna_common.db import transaction
    from sqlalchemy import text
    with transaction() as cx:
        cx.execute(text("UPDATE users SET plan='free' WHERE email='bob@example.org'"))
    assert api_free.get("/insiders", headers=h).status_code == 402


def test_period_perf_sort_and_estimated_amount(api):
    """Tri par performance 1 mois / 1 an / 5 ans et montant estimé des opérations sans prix (exercice, don…)."""
    from fortuna_common.db import transaction
    from sqlalchemy import text

    for key in ("perf_1m", "perf_1y", "perf_3y", "perf_5y"):
        r = api.get("/persons", params={"sort": key})
        assert r.status_code == 200, key
        vals = [p[key] for p in r.json()["items"] if p[key] is not None]
        assert vals == sorted(vals, reverse=True)
    with transaction() as c:
        pid, sid = c.execute(text("""SELECT p.id, s.id FROM persons p, securities s
                                     WHERE p.slug = 'test-investor' AND s.market_symbol = 'AAPL'""")).first()
        c.execute(text("INSERT INTO prices (security_id, date, close) VALUES (:s, current_date - 2, 100) ON CONFLICT DO NOTHING"),
                  {"s": sid})
        c.execute(text("""INSERT INTO transactions (person_id, security_id, source, source_ref, tx_date, tx_type,
                                                    asset_description, shares, currency)
                          VALUES (:p, :s, 'sec_form4', 'est-test', current_date - 1, 'GIFT', 'est-test', 10, 'USD')"""),
                     {"p": pid, "s": sid})
        close = c.execute(text("SELECT close::float FROM prices WHERE security_id=:s AND date <= current_date - 1 "
                               "ORDER BY date DESC LIMIT 1"), {"s": sid}).scalar_one()
    items = api.get("/persons/test-investor/transactions").json()["items"]
    gift = next(t for t in items if t["asset_description"] == "est-test")
    assert gift["amount"] is None and gift["amount_est"] == pytest.approx(10 * close)


def test_benchmark_etf_fallback(api):
    """Indice pas encore chargé : la courbe de comparaison utilise l'ETF qui le réplique (SPY pour le S&P 500)."""
    from fortuna_common.db import transaction
    from sqlalchemy import text

    with transaction() as c:
        c.execute(text("DELETE FROM benchmark_prices WHERE symbol='^GSPC'"))
        sid = c.execute(text("""INSERT INTO securities (name, ticker, market_symbol) VALUES ('SPDR S&P 500', 'SPY', 'SPY')
                                ON CONFLICT (market_symbol) DO UPDATE SET name=EXCLUDED.name RETURNING id""")).scalar_one()
        for i in range(30):
            c.execute(text("INSERT INTO prices (security_id, date, close) VALUES (:s, current_date - :i, :c) ON CONFLICT DO NOTHING"),
                      {"s": sid, "i": i, "c": 500 + i})
    d = api.get("/persons/test-investor/performance", params={"benchmark": "^GSPC"}).json()
    assert d["benchmark_source"] == "etf:SPY"
    assert any(p["benchmark"] is not None for p in d["points"])
    d = api.get("/persons/test-investor/performance", params={"benchmark": "^IBEX"}).json()
    assert d["benchmark_source"] is None  # ni indice ni ETF : l'interface l'explique


def test_user_avatar(pipeline):
    import io
    import sys

    from PIL import Image

    mod = sys.modules["auth_main"]  # chargé par test_auth_flow
    mod._attempts.clear()  # limitation des tentatives en mémoire, partagée avec les tests précédents
    c = TestClient(mod.app)
    tok = c.post("/register", json={"email": "ava@example.org", "password": "motdepasse1", "display_name": "Ava"}).json()
    h = {"Authorization": f"Bearer {tok['token']}"}
    assert tok["user"]["avatar_url"] is None
    buf = io.BytesIO()
    Image.new("RGB", (800, 400), (200, 30, 30)).save(buf, "PNG")
    r = c.put("/me/avatar", content=buf.getvalue(), headers={**h, "Content-Type": "image/png"})
    assert r.status_code == 200, r.text
    url = r.json()["avatar_url"]
    assert url.startswith("/auth/avatars/") and c.get("/me", headers=h).json()["user"]["avatar_url"] == url
    img = c.get(url.removeprefix("/auth"))
    assert img.headers["content-type"] == "image/jpeg" and "immutable" in img.headers["cache-control"]
    assert Image.open(io.BytesIO(img.content)).size == (256, 256)  # recadrée en carré et ré-encodée
    # refus : pas une image, mauvais type, sans jeton
    assert c.put("/me/avatar", content=b"<svg onload=alert(1)>", headers={**h, "Content-Type": "image/png"}).status_code == 422
    assert c.put("/me/avatar", content=b"x", headers={**h, "Content-Type": "text/plain"}).status_code == 415
    assert c.put("/me/avatar", content=buf.getvalue(), headers={"Content-Type": "image/png"}).status_code == 401
    assert c.delete("/me/avatar", headers=h).json()["avatar_url"] is None
    assert c.get(url.removeprefix("/auth")).status_code == 404


def test_curate_spain(pipeline):
    """Espagne : seuls les N profils les plus marquants sont gardés (émetteur IBEX 35, poste de premier plan…)."""
    from fortuna_common.db import transaction
    from market import jobs
    from sqlalchemy import text

    with transaction() as c:
        san = c.execute(text("""INSERT INTO securities (name, ticker, market_symbol, country) VALUES ('Banco Santander', 'SAN', 'SAN.MC', 'ES')
                                ON CONFLICT (market_symbol) DO UPDATE SET country='ES' RETURNING id""")).scalar_one()
        ids = {}
        for slug, role in (("es-presidenta", "Presidenta"), ("es-consejero", "Consejero"), ("es-pequeno", "Consejero")):
            ids[slug] = c.execute(text("""INSERT INTO persons (slug, full_name, category, country, role)
                                          VALUES (:s, :s, 'executive', 'ES', :r) RETURNING id"""), {"s": slug, "r": role}).scalar_one()
        for slug in ("es-presidenta", "es-consejero"):
            c.execute(text("""INSERT INTO transactions (person_id, security_id, source, source_ref, tx_date, tx_type,
                                                        asset_description, shares, price, currency)
                              VALUES (:p, :s, 'es_cnmv', :r, current_date - 5, 'BUY', 'SAN', 100, 4, 'EUR')"""),
                      {"p": ids[slug], "s": san, "r": f"cur-{slug}"})
    assert jobs.curate_spain(0) == 0  # 0 = pas de limite
    assert jobs.curate_spain(2) >= 1
    with transaction() as c:
        left = {r[0] for r in c.execute(text("SELECT slug FROM persons WHERE country='ES'"))}
    assert left == {"es-presidenta", "es-consejero"}


def test_targeted_recompute_after_ingest(pipeline):
    """Après une collecte, seules les personnes touchées sont recalculées tout de suite (sans attendre les cours)."""
    from fortuna_common.db import transaction
    from market import jobs
    from sqlalchemy import text

    jobs.compute_all()
    assert jobs.persons_changed_since_last_compute() == []
    with transaction() as c:
        pid = c.execute(text("""INSERT INTO persons (slug, full_name, category, country)
                                VALUES ('nouvel-elu', 'Nouvel Élu', 'politician', 'US') RETURNING id""")).scalar_one()
        sid = c.execute(text("SELECT id FROM securities WHERE market_symbol='AAPL'")).scalar_one()
        c.execute(text("""INSERT INTO transactions (person_id, security_id, source, source_ref, tx_date, tx_type,
                                                    asset_description, amount, currency)
                          VALUES (:p, :s, 'us_house', 'ciblé-1', current_date - 20, 'BUY', 'Apple', 32500, 'USD')"""),
                  {"p": pid, "s": sid})
    assert jobs.persons_changed_since_last_compute() == [pid]
    assert jobs.compute_all([pid]) == 1
    with transaction() as c:
        n_buys = c.execute(text("SELECT n_buys FROM person_stats WHERE person_id=:p"), {"p": pid}).scalar()
    assert n_buys == 1
    assert jobs.persons_changed_since_last_compute() == [pid]  # le calcul complet reste à faire
    jobs.compute_all()
    assert jobs.persons_changed_since_last_compute() == []


def test_curate_germany_keeps_dax_leaders_and_remembers_dropped():
    """Allemagne : 10 profils DAX 40 au plus ; un profil écarté ne revient pas avec ses anciennes opérations."""
    from collector.connectors.de_bafin import DeBafinConnector
    from fortuna_common.db import transaction
    from market import jobs
    from sqlalchemy import text

    from fakes import FakeHttp

    rows = [
        # (déclarant, fonction, émetteur, ISIN, nature, prix, volume)
        ("Klein, Christian", "Vorstand", "SAP SE", "DE0007164600", "Kauf", "200,00 EUR", "2.000.000,00 EUR"),
        ("Busch, Dr. Roland", "Vorstand", "Siemens AG", "DE0007236101", "Kauf", "180,00 EUR", "900.000,00 EUR"),
        ("Muster, Hans", "Aufsichtsrat", "Kleine Firma AG", "DE000A0XYZ12", "Kauf", "10,00 EUR", "50.000,00 EUR"),
        ("Petit, Paul", "Aufsichtsrat", "Allianz SE", "DE0008404005", "Verkauf", "250,00 EUR", "10.000,00 EUR"),
    ]
    head = ("Emittent;BaFin-ID;ISIN;Meldepflichtiger;Position / Status;Art des Instruments;Art des Geschäfts;"
            "Durchschnittspreis;Aggregiertes Volumen;Mitteilungsdatum;Datum des Geschäfts;Ort des Geschäfts;"
            "Datum der Aktivierung\n")
    csv_text = head + "".join(f"{e};1;{i};{p};{f};Aktie;{k};{pr};{v};01.12.2026;20.11.2026;XETRA;01.12.2026\n"
                              for p, f, e, i, k, pr, v in rows)
    http = FakeHttp([("GET", r"sucheForm\.do\?d-4000784-e=1&emittentName=A&", csv_text.encode("utf-8")),
                     ("GET", r"DealingsInfo", b"<html></html>")])
    assert DeBafinConnector(http).run() == 3  # « Kleine Firma » hors DAX 40 : ignorée
    jobs.compute_all()
    assert jobs.curate_germany(2) == 1
    with transaction() as c:
        left = {r[0] for r in c.execute(text("SELECT full_name FROM persons WHERE country='DE'"))}
    assert left == {"Christian Klein", "Roland Busch"}  # dirigeants acheteurs gardés, vendeur du conseil écarté
    assert DeBafinConnector(http).run() == 0  # nouveau passage : le profil écarté ne revient pas


def test_real_buys_filter(api):
    """« Achat réel » : seuls les achats au marché libre (Form 4 code P) ; l'attribution (code A) et une vente
    programmée (10b5-1) sont exclues partout (profil, fil récent, Insiders)."""
    from fortuna_common.db import transaction
    from sqlalchemy import text

    all_tx = api.get("/persons/test-exec/transactions").json()["items"]
    real = api.get("/persons/test-exec/transactions", params={"real": "true"}).json()["items"]
    assert {t["tx_type"] for t in all_tx} - {"BUY"}  # la fixture contient autre chose qu'un achat au marché
    assert real and all(t["tx_type"] == "BUY" and t["open_market"] for t in real)
    with transaction() as c:
        pid = c.execute(text("SELECT id FROM persons WHERE slug='test-exec'")).scalar_one()
        sid = c.execute(text("SELECT id FROM securities WHERE market_symbol='TSLA'")).scalar()
        for ref, code, ttype, planned in (("plan-1", "S", "SELL", True), ("grant-1", "A", "GRANT", False)):
            c.execute(text("""INSERT INTO transactions (person_id, security_id, source, source_ref, tx_date, tx_type,
                                  asset_description, shares, price, currency, is_planned, raw)
                              VALUES (:p, :s, 'sec_form4', :r, current_date - 3, :t, 'Tesla', 10, 200, 'USD', :pl,
                                      CAST(:raw AS jsonb))"""),
                      {"p": pid, "s": sid, "r": ref, "t": ttype, "pl": planned, "raw": f'{{"code": "{code}"}}'})
        flags = dict(c.execute(text("SELECT source_ref, open_market FROM transactions WHERE source_ref IN ('plan-1', 'grant-1')")).all())
    assert flags == {"plan-1": False, "grant-1": False}
    feed = api.get("/transactions/recent", params={"real": "true"}).json()
    assert feed and all(t["tx_type"] == "BUY" and t["open_market"] for t in feed)
    ins = api.get("/insiders", params={"days": 365}).json()
    assert ins["real"] is True and not any(t.get("tx_type") == "SELL" for t in ins["recent"])


def test_convergence_scores(api, api_free):
    """Élu + PDG de l'entreprise achètent NVDA au marché dans le même mois -> score élevé, visible en Pro seulement."""
    from fortuna_common.db import transaction
    from market import convergence
    from sqlalchemy import text

    with transaction() as c:
        nvda = c.execute(text("SELECT id FROM securities WHERE market_symbol='NVDA'")).scalar_one()
        ids = {}
        for slug, cat in (("conv-elue", "politician"), ("conv-pdg", "executive")):
            ids[slug] = c.execute(text("""INSERT INTO persons (slug, full_name, category, country, role)
                                          VALUES (:s, :s, :c, 'US', 'CEO') RETURNING id"""), {"s": slug, "c": cat}).scalar_one()
        for slug, src, code in (("conv-elue", "us_senate", None), ("conv-pdg", "sec_form4", "P")):
            c.execute(text("""INSERT INTO transactions (person_id, security_id, source, source_ref, tx_date, tx_type,
                                  asset_description, amount, currency, raw)
                              VALUES (:p, :s, :src, :r, current_date - 4, 'BUY', 'NVIDIA', 50000, 'USD',
                                      CAST(:raw AS jsonb))"""),
                      {"p": ids[slug], "s": nvda, "src": src, "r": f"conv-{slug}", "raw": f'{{"code": "{code}"}}'})
    assert convergence.refresh_scores() >= 1
    items = {i["market_symbol"]: i for i in api.get("/convergence").json()["items"]}
    nv = items["NVDA"]
    assert nv["score"] >= 2 + 3 + 2 and nv["n_politicians"] >= 1 and nv["n_insiders"] >= 1 and nv["level"] == "high"
    assert api.get("/securities/NVDA").json()["convergence"]["score"] == nv["score"]
    assert api_free.get("/securities/NVDA").json()["convergence"] == {"locked": True}
    assert api_free.get("/convergence").status_code == 402


def test_pea_badge(api, api_free):
    """PEA* (Pro) : actions européennes éligibles d'après l'ISIN ou le pays ; jamais pour les actions américaines."""
    fr = {p["ticker"]: p["pea_eligible"] for p in api.get("/persons/claire-exemple/positions").json()["items"]}
    assert fr and all(fr.values())
    us = [p["pea_eligible"] for p in api.get("/persons/test-investor/positions").json()["items"]]
    assert us and not any(us)
    assert all(p["pea_eligible"] is None for p in api_free.get("/persons/claire-exemple/positions").json()["items"])
    assert api.get("/securities/MC.PA").json()["pea_eligible"] is True
    assert api_free.get("/securities/MC.PA").json()["pea_eligible"] is None


def test_delay_adjusted_performance(api):
    """Courbe ajustée au délai : achat le jour J (théorique) contre le jour de publication J+30 (atteignable)."""
    from fortuna_common.db import transaction
    from sqlalchemy import text

    with transaction() as c:
        pid = c.execute(text("""INSERT INTO persons (slug, full_name, category, country)
                                VALUES ('delay-test', 'Delay Test', 'politician', 'US')
                                ON CONFLICT (slug) DO UPDATE SET full_name = EXCLUDED.full_name RETURNING id""")).scalar_one()
        sid = c.execute(text("""INSERT INTO securities (name, ticker, market_symbol) VALUES ('Delay Corp', 'DLY', 'DLY')
                                ON CONFLICT (market_symbol) DO UPDATE SET name = EXCLUDED.name RETURNING id""")).scalar_one()
        for i in range(0, 121):  # +1 $ par jour : 100 $ il y a 120 jours, 220 $ aujourd'hui
            c.execute(text("""INSERT INTO prices (security_id, date, close) VALUES (:s, current_date - :i, :c)
                              ON CONFLICT (security_id, date) DO UPDATE SET close = EXCLUDED.close"""),
                      {"s": sid, "i": i, "c": 220 - i})
        c.execute(text("""INSERT INTO transactions (person_id, security_id, source, source_ref, tx_date, filed_date, tx_type,
                                                    asset_description, amount_min, amount_max, amount, currency)
                          VALUES (:p, :s, 'us_house', 'delay-test', current_date - 90, current_date - 60, 'BUY',
                                  'Delay Corp', 1001, 15000, 8000, 'USD') ON CONFLICT DO NOTHING"""), {"p": pid, "s": sid})
    d = api.get("/persons/delay-test/performance").json()
    assert d["method"] == "replay" and not d["locked"]
    assert date.fromisoformat(d["started"]) <= date.today() - timedelta(days=88)
    # théorique : 130 $ → 220 $ ; atteignable : 160 $ → 220 $ ; le délai coûte ~31 points
    assert abs(d["portfolio_return_pct"] - (220 / 130 - 1) * 100) < 2
    assert abs(d["delayed_return_pct"] - (220 / 160 - 1) * 100) < 2
    assert d["delay_gap_pts"] < -25 and d["median_delay_days"] == 30
    assert all(p["delayed"] == 100 for p in d["points"] if p["date"] < (date.today() - timedelta(days=60)).isoformat()
               and p["portfolio"] is not None)


def test_copy_portfolio(api, api_free):
    """Simulateur Copy-Portfolio (Pro) : actions entières, reliquat, rééquilibrage, paniers ; 402 en gratuit."""
    body = {"person": "test-investor", "capital": 10000, "currency": "EUR"}
    assert api_free.post("/copy/simulate", json=body).status_code == 402
    assert api_free.get("/copy/baskets").status_code == 402
    r = api.post("/copy/simulate", json=body).json()
    assert r["currency"] == "EUR" and r["lines"] and r["source"]["person"] == "test-investor"
    assert abs(r["invested"] + r["cash_left"] - 10000) < 1e-6 and r["cash_left"] >= 0
    assert all(float(x["shares"]).is_integer() and x["order"] in ("BUY", None) for x in r["lines"])
    assert r["orders_text"].startswith("BUY ")
    first = r["lines"][0]
    # rééquilibrage : on détient déjà le double de la cible de la 1re ligne et un titre hors cible
    held = [{"symbol": first["symbol"], "shares": first["shares"] * 2 + 1}, {"symbol": "TSLA", "shares": 3}]
    r2 = api.post("/copy/simulate", json=body | {"capital": 0, "holdings": held}).json()
    by = {x["symbol"]: x for x in r2["lines"]}
    assert by[first["symbol"]]["order"] == "SELL"
    assert r2["total"] > 0 and r2["buy_amount"] <= r2["sell_amount"] + 1e-6
    baskets = {b["id"]: b for b in api.get("/copy/baskets").json()}
    assert set(baskets) == {"us-senate", "us-house", "us-insiders", "eu-insiders", "fr-cac40", "convergence"}
    for bid, b in baskets.items():
        res = api.post("/copy/simulate", json={"basket": bid, "capital": 5000, "currency": "USD"})
        assert res.status_code == 200, bid
        assert len(res.json()["lines"]) == min(b["n_lines"], 20) or res.json()["unpriced"], bid
    assert api.post("/copy/simulate", json={"capital": 10}).status_code == 422


def test_committee_badges(api, monkeypatch):
    """Commissions : tags sur le profil d'un élu, badge sur ses opérations dans un secteur régulé, filtre d'alerte."""
    from fortuna_common import notify
    from fortuna_common.db import transaction
    from market import alerts
    from sqlalchemy import text

    with transaction() as c:
        pid = c.execute(text("SELECT id FROM persons WHERE slug = 'jane-example'")).scalar_one()
        sector = c.execute(text("""SELECT s.sector FROM transactions t JOIN securities s ON s.id = t.security_id
                                   WHERE t.person_id = :p AND t.tx_type IN ('BUY', 'SELL') AND s.sector IS NOT NULL
                                   LIMIT 1"""), {"p": pid}).scalar_one()
        c.execute(text("""INSERT INTO committees (id, chamber, name, label_fr, label_en, sectors) VALUES
                          ('HSBA', 'house', 'House Committee on Financial Services', 'Services financiers',
                           'Financial Services', ARRAY[:sec]),
                          ('HSAP', 'house', 'House Committee on Appropriations', 'Crédits', 'Appropriations', '{}')
                          ON CONFLICT (id) DO UPDATE SET sectors = EXCLUDED.sectors"""), {"sec": sector})
        c.execute(text("""INSERT INTO person_committees (person_id, committee_id, role, rank) VALUES
                          (:p, 'HSBA', 'Ranking Member', 2), (:p, 'HSAP', NULL, 9) ON CONFLICT DO NOTHING"""), {"p": pid})
    d = api.get("/persons/jane-example").json()
    assert [x["id"] for x in d["committees"]] == ["HSBA", "HSAP"]  # avec secteurs d'abord
    assert d["committees"][0]["label_fr"] == "Services financiers" and d["committees"][0]["role"] == "Ranking Member"
    items = api.get("/persons/jane-example/transactions").json()["items"]
    flagged = [t for t in items if t["committee_fr"]]
    assert flagged and all(t["sector"] == sector and t["tx_type"] in ("BUY", "SELL") for t in flagged)
    assert all(t["committee_fr"] is None for t in items if t["sector"] != sector)
    assert any(t["committee_en"] == "Financial Services" for t in api.get("/transactions/recent", params={"limit": 100}).json())
    assert api.get("/persons/test-investor").json()["committees"] == []

    # alerte « secteur de sa commission » : seule l'opération dans le secteur régulé part
    with transaction() as c:
        uid = c.execute(text("SELECT id FROM users WHERE plan = 'pro' ORDER BY id LIMIT 1")).scalar_one()
        other = c.execute(text("SELECT id FROM securities WHERE sector IS DISTINCT FROM :s LIMIT 1"), {"s": sector}).scalar_one()
        inside = c.execute(text("SELECT id FROM securities WHERE sector = :s LIMIT 1"), {"s": sector}).scalar_one()
        c.execute(text("""INSERT INTO user_alerts (user_id, person_id, by_email, discord_webhook, only_committee, last_checked_at)
                          VALUES (:u, :p, FALSE, 'https://discord.com/api/webhooks/1/x', TRUE, now() - interval '1 minute')
                          ON CONFLICT (user_id, person_id) DO UPDATE SET only_committee = TRUE, by_email = FALSE,
                              sms_number = NULL, discord_webhook = EXCLUDED.discord_webhook,
                              last_checked_at = EXCLUDED.last_checked_at"""), {"u": uid, "p": pid})
        for ref, sid in (("com-in", inside), ("com-out", other)):
            c.execute(text("""INSERT INTO transactions (person_id, security_id, source, source_ref, tx_date, tx_type,
                                                        asset_description, amount, currency)
                              VALUES (:p, :s, 'us_house', :r, current_date, 'BUY', :r, 1000, 'USD')"""),
                      {"p": pid, "s": sid, "r": ref})
    sent = []
    monkeypatch.setattr(notify, "send_discord", lambda url, msg, **kw: sent.append(msg))
    alerts.dispatch()
    jane = [m for m in sent if "jane-example" in m]
    assert len(jane) == 1 and "commission « Services financiers »" in jane[0]
    ops = [ln for ln in jane[0].splitlines() if ln.startswith(("▲", "▼"))]
    assert ops and all("commission « Services financiers »" in ln for ln in ops)  # com-out (autre secteur) filtrée


def test_weekly_digest(pipeline, api_free, monkeypatch):
    """« Le Récap des Insiders » : double opt-in sans compte, inscription directe connecté, un numéro par semaine,
    envoi unique par abonné (boîte d'envoi faute de fournisseur), désinscription en un clic, archive publique."""
    import re
    import sys
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from fortuna_common.db import fetch_all, transaction
    from market import digest
    from sqlalchemy import text

    for k in ("RESEND_API_KEY", "SMTP_HOST"):
        monkeypatch.delenv(k, raising=False)
    mod = sys.modules["auth_main"]
    mod._attempts.clear()
    c = TestClient(mod.app)
    # sans compte : e-mail de confirmation, rien n'est envoyé avant le clic
    assert c.post("/digest/subscribe", json={"email": "Lecteur@Example.org", "lang": "en"}).json() == {
        "subscribed": False, "pending": True, "lang": "en"}
    with transaction() as cx:
        conf = fetch_all(cx, "SELECT recipient, body, status, kind FROM outbox WHERE kind = 'confirm'")
    assert conf[-1]["recipient"] == "lecteur@example.org" and conf[-1]["status"] == "outbox"
    token = re.search(r"token=([\w-]+)", conf[-1]["body"]).group(1)
    r = c.get("/digest/confirm", params={"token": token}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/recap?abonnement=confirme"
    assert c.get("/digest/confirm", params={"token": "nope"}, follow_redirects=False).headers["location"].endswith("invalide")
    # connecté : inscription immédiate
    tok = c.post("/register", json={"email": "recap@example.org", "password": "motdepasse1", "display_name": "Recap"}).json()
    h = {"Authorization": f"Bearer {tok['token']}"}
    assert c.post("/digest/subscribe", json={"lang": "fr"}, headers=h).json()["subscribed"] is True
    assert c.get("/digest", headers=h).json()["subscribed"] is True

    # un achat au marché libre publié la semaine écoulée
    paris = ZoneInfo("Europe/Paris")
    now = datetime.now(paris)
    week = digest.covered_week(now)
    with transaction() as cx:
        pid, sid = cx.execute(text("""SELECT t.person_id, t.security_id FROM transactions t WHERE t.security_id IS NOT NULL
                                      AND t.source = 'us_house' LIMIT 1""")).first()
        cx.execute(text("""INSERT INTO transactions (person_id, security_id, source, source_ref, tx_date, filed_date, tx_type,
                                                     asset_description, amount, currency)
                           VALUES (:p, :s, 'us_house', 'digest-test', :d, :f, 'BUY', 'digest-test', 987654, 'USD')"""),
                   {"p": pid, "s": sid, "d": week, "f": week + timedelta(days=2)})
    n = digest.send_weekly(now, force=True)
    assert n >= 2
    assert digest.send_weekly(now, force=True) == 0  # une seule fois par abonné et par semaine
    with transaction() as cx:
        mails = fetch_all(cx, "SELECT recipient, subject, body, html FROM outbox WHERE kind = 'digest' ORDER BY id")
    by = {m["recipient"]: m for m in mails}
    assert set(by) >= {"lecteur@example.org", "recap@example.org"}
    assert by["lecteur@example.org"]["subject"].startswith("The Insiders Recap")
    assert by["recap@example.org"]["subject"].startswith("Le Récap des Insiders")
    assert "987,7 k USD" in by["recap@example.org"]["body"] or "988 k USD" in by["recap@example.org"]["body"]
    assert "/auth/digest/unsubscribe?token=" in by["recap@example.org"]["html"]
    latest = api_free.get("/digest/latest").json()
    assert latest["week"] == str(week) and latest["top"] and latest["card_url"]
    assert api_free.get(latest["card_url"].removeprefix("/api")).headers["content-type"] == "image/png"
    # désinscription en un clic (lien de l'e-mail), puis plus rien
    r = c.get("/digest/unsubscribe", params={"token": token}, follow_redirects=False)
    assert r.headers["location"] == "/recap?abonnement=desinscrit"
    assert c.post("/digest/unsubscribe", params={"token": token}).status_code == 204
    with transaction() as cx:
        assert cx.execute(text("SELECT unsubscribed_at IS NOT NULL FROM digest_subscribers WHERE email = 'lecteur@example.org'")).scalar()
    assert c.delete("/digest", headers=h).status_code == 204 and c.get("/digest", headers=h).json()["subscribed"] is False


def test_business_white_label_and_outbox(pipeline, monkeypatch):
    """Business : nom de marque + bot Telegram de l'abonné, cartes PNG jointes ; boîte d'envoi lisible par l'admin."""
    import sys

    from fortuna_common import notify
    from fortuna_common.db import transaction
    from market import alerts
    from sqlalchemy import text

    mod = sys.modules["auth_main"]
    mod._attempts.clear()
    c = TestClient(mod.app)
    tok = c.post("/register", json={"email": "club@example.org", "password": "motdepasse1", "display_name": "Club"}).json()
    h = {"Authorization": f"Bearer {tok['token']}"}
    token = "123456789:" + "B" * 35
    assert c.put("/branding", json={"brand_name": "Club Bourse"}, headers=h).status_code == 402  # gratuit
    c.put("/plan", json={"plan": "pro"}, headers=h)
    assert c.put("/alerts/test-investor", json={"by_email": False, "by_telegram": True}, headers=h).json()["detail"]["code"] == "business_required"
    c.put("/plan", json={"plan": "business"}, headers=h)
    assert c.put("/branding", json={"telegram_bot_token": "abc"}, headers=h).status_code == 422
    assert c.put("/branding", json={"telegram_chat_id": "https://evil"}, headers=h).status_code == 422
    assert c.post("/branding/test-telegram", headers=h).json()["detail"]["code"] == "telegram_not_configured"
    b = c.put("/branding", json={"brand_name": "Club Bourse", "telegram_bot_token": token, "telegram_chat_id": "-1001234567890"},
              headers=h).json()
    assert b["telegram_token_hint"] == "123456789:…BBBB" and "B" * 35 not in str(b)
    # jeton laissé vide = conservé ; "-" = supprimé
    assert c.put("/branding", json={"brand_name": "Club Bourse", "telegram_chat_id": "-1001234567890"},
                 headers=h).json()["telegram_token_hint"] == "123456789:…BBBB"

    sent = {"discord": [], "telegram": []}
    monkeypatch.setattr(notify, "send_discord", lambda url, msg, **kw: sent["discord"].append((msg, kw)))
    monkeypatch.setattr(notify, "send_telegram", lambda tk, chat, msg, image=None: sent["telegram"].append((tk, chat, msg, image)))
    assert c.post("/branding/test-telegram", headers=h).json() == {"ok": True, "status": "sent"}
    assert sent["telegram"][0][3][:8] == b"\x89PNG\r\n\x1a\n"
    hook = "https://discord.com/api/webhooks/123456789012345678/" + "w" * 68
    assert c.put("/alerts/test-investor", json={"by_email": False, "discord_webhook": hook, "by_telegram": True},
                 headers=h).status_code == 200
    assert c.get("/alerts", headers=h).json()["channels"]["telegram"] is True
    sent = {"discord": [], "telegram": []}
    with transaction() as cx:
        cx.execute(text("UPDATE user_alerts SET last_checked_at = now() - interval '1 minute' WHERE discord_webhook = :w"), {"w": hook})
        pid = cx.execute(text("SELECT id FROM persons WHERE slug='test-investor'")).scalar_one()
        cx.execute(text("""INSERT INTO transactions (person_id, source, source_ref, tx_date, filed_date, tx_type, asset_description,
                                                     amount, currency) VALUES (:p, 'sec_form4', 'wl-test', current_date, current_date,
                                                     'BUY', 'White Label Corp', 120000, 'USD')"""), {"p": pid})
    alerts.dispatch()
    msg, kw = next((m, k) for m, k in sent["discord"] if "White Label Corp" in m)
    assert kw["username"] == "Club Bourse" and kw["image"][:4] == b"\x89PNG"
    assert msg.startswith("Club Bourse — ") and "/personne/" not in msg  # marque blanche : pas de lien Fortuna
    tg = next(t for t in sent["telegram"] if "White Label Corp" in t[2])
    assert tg[0] == token and tg[1] == "-1001234567890" and tg[3][:4] == b"\x89PNG"

    # boîte d'envoi : admin seulement, cartes et HTML servis à part
    assert c.get("/admin/outbox", headers=h).status_code == 403
    monkeypatch.setenv("DEMO_ADMIN", "true")
    mod.seed_demo_admin()
    mod._attempts.clear()
    admin = {"Authorization": f"Bearer {c.post('/login', json={'email': 'admin', 'password': 'admin'}).json()['token']}"}
    box = c.get("/admin/outbox", headers=admin, params={"limit": 200}).json()
    tg_row = next(o for o in box if o["channel"] == "telegram" and "White Label" in o["body"])
    assert tg_row["status"] == "sent" and tg_row["has_image"] and tg_row["recipient"] == "Telegram -1001234567890"
    assert token not in str(box)  # le jeton du bot n'est jamais exposé
    img = c.get(f"/admin/outbox/{tg_row['id']}/image.png", headers=admin)
    assert img.status_code == 200 and img.content[:4] == b"\x89PNG"
    assert c.get(f"/admin/outbox/{tg_row['id']}/image.png", headers=h).status_code == 403
    digest_row = next((o for o in box if o["kind"] == "digest" and o["has_html"]), None)
    if digest_row:
        r = c.get(f"/admin/outbox/{digest_row['id']}/html", headers=admin)
        assert "sandbox" in r.headers["content-security-policy"] and "<html" in r.text


def test_amf_connector_and_radar(pipeline, api, api_free, monkeypatch):
    """AMF : listing BDIF mois par mois, seuls les émetteurs du SBF 120 sont téléchargés ; holding rattachée au
    dirigeant ; attribution gratuite hors marché libre ; radar CAC 40 / SBF 120 (Pro) et panier « Insiders CAC 40 »."""
    from collector.connectors.fr_amf import FrAmfConnector
    from fortuna_common.db import fetch_all, transaction

    fixtures = Path(__file__).resolve().parents[2] / "services" / "collector" / "tests" / "fixtures"

    def pdf(name):
        return make_pdf((fixtures / name).read_text().replace("’", "'").splitlines())

    def item(numero, issuer, path):
        return {"numero": numero, "datePublication": "2026-06-12T10:00:00+02:00", "dateInformation": "2026-06-11T00:00:00",
                "societes": [{"raisonSociale": issuer, "role": "SocieteConcernee"}],
                "documents": [{"path": path, "accessible": True}]}

    listing = {"total": 3, "result": [
        item("2026DD1139963", "LOUIS HACHETTE GROUP S.A.", "2026/a/holding.pdf"),
        item("2026DD1118841", "HERMES INTERNATIONAL", "2026/b/grant.pdf"),
        item("2026DD1000001", "ABC ARBITRAGE", "2026/c/hors-indice.pdf"),   # hors SBF 120 : jamais téléchargé
    ]}
    http = FakeHttp([
        ("GET", r"bdif\.amf-france\.org/back/api/v1/informations\?TypesInformation=DD", listing),
        ("GET", r"documents/2026/a/holding\.pdf", pdf("amf_dd_holding.txt")),
        ("GET", r"documents/2026/b/grant\.pdf", pdf("amf_dd_grant.txt")),
    ])
    monkeypatch.setenv("AMF_DAYS", "40")
    assert FrAmfConnector(http).execute() == 3
    assert not any("hors-indice" in c for c in http.calls)
    assert FrAmfConnector(http).execute() == 0          # idempotent
    with transaction() as c:
        rows = fetch_all(c, """SELECT p.full_name, p.organization, t.tx_type, t.open_market, t.filed_date,
                                      t.raw->>'linked' AS linked, t.raw->>'index' AS idx
                               FROM transactions t JOIN persons p ON p.id = t.person_id
                               WHERE t.source = 'fr_amf' ORDER BY t.source_ref""")
    grant = [r for r in rows if r["tx_type"] == "GRANT"]
    buys = [r for r in rows if r["tx_type"] == "BUY"]
    assert len(grant) == 1 and not grant[0]["open_market"] and grant[0]["idx"] == "cac40"
    assert len(buys) == 2 and all(r["open_market"] for r in buys)
    assert buys[0]["full_name"] == "Paul Exemple" and buys[0]["linked"] == "HOLDING EXEMPLE N.V."
    assert buys[0]["organization"] == "Louis Hachette Group" and str(buys[0]["filed_date"]) == "2026-06-12"

    assert api_free.get("/insiders/radar").status_code == 402
    sbf = api.get("/insiders/radar", params={"index": "sbf120", "days": 365}).json()
    lh = next(g for g in sbf["issuers"] if g["company"] == "Louis Hachette Group")
    assert lh["n_buys"] == 2 and lh["n_buyers"] == 1 and lh["index"] == "sbf120"
    assert sbf["recent"][0]["linked"] == "HOLDING EXEMPLE N.V." and sbf["members"] > 100
    cac = api.get("/insiders/radar", params={"index": "cac40", "days": 365}).json()
    assert all(g["index"] == "cac40" for g in cac["issuers"])
    assert "Louis Hachette Group" not in {g["company"] for g in cac["issuers"]}
    everything = api.get("/insiders/radar", params={"index": "cac40", "days": 365, "real": "false"}).json()
    assert everything["real"] is False
    assert "fr-cac40" in {b["id"] for b in api.get("/copy/baskets").json()}
