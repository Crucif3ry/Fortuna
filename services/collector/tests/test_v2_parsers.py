"""Connecteurs v2 : Royaume-Uni, Allemagne, Espagne, OGE (fixtures extraites de documents officiels réels)."""
from datetime import date
from decimal import Decimal
from pathlib import Path

from collector.connectors.de_bafin import de_number, parse_export, person_name
from collector.connectors.es_cnmv import es_number, parse_list, parse_notification
from collector.connectors.uk_parliament import member_person, parse_shareholding, snapshot_ref
from collector.connectors.us_oge import classify, display_name, parse_278t, parse_ocr_date, snap_amount

FIX = Path(__file__).parent / "fixtures"


def test_bafin_export():
    rows = parse_export((FIX / "bafin_export.csv").read_text(encoding="utf-8-sig"))
    assert len(rows) == 5
    r = rows[0]
    assert r["person"] == "Patric Somlo" and r["type"] == "BUY" and r["isin"] == "DE000SPG1003"
    assert r["price"] == Decimal("21.10") and r["volume"] == Decimal("1499999.00") and r["date"] == date(2026, 11, 25)
    assert rows[1]["is_entity"] and rows[1]["type"] == "OTHER"
    assert rows[3]["type"] == "SELL"
    assert len({r["ref"] for r in rows}) == 5  # lignes quasi identiques distinguées


def test_bafin_helpers():
    assert de_number("1.499.999,00 EUR") == (Decimal("1499999.00"), "EUR")
    assert de_number("") == (None, None)
    assert person_name("Busch, Dr. Roland") == ("Roland Busch", False)
    assert person_name("Schleede, -Kristian") == ("Kristian Schleede", False)
    assert person_name("Erich Sixt Vermögensverwaltung GmbH")[1] is True


def test_cnmv_list_and_notification():
    entries = parse_list((FIX / "cnmv_list.html").read_text(encoding="utf-8"))
    assert len(entries) == 2
    assert entries[0]["reg"] == "2026150741" and entries[0]["url"].startswith("https://www.cnmv.es/webservices/verdocumento")
    d = parse_notification((FIX / "cnmv_notification.txt").read_text())
    assert d["name"] == "JOSU JON IMAZ SAN MIGUEL" and d["role"] == "CONSEJERO DELEGADO" and d["issuer"] == "REPSOL, S.A."
    assert d["pdmr"]
    (t,) = d["transactions"]
    assert (t["type"], t["date"], t["volume"], t["price"], t["currency"]) == \
        ("BUY", date(2026, 11, 30), Decimal("15000.00"), Decimal("28.41"), "EUR")
    assert es_number("1.234.567,89") == Decimal("1234567.89")


def test_uk_shareholding():
    item = {"id": 17284, "summary": "Shares in IONQ Inc", "registrationDate": "2026-10-19",
            "member": {"id": 5115, "nameDisplayAs": "Jane Doe", "memberFrom": "High Peak", "party": "Labour"},
            "fields": [{"name": "ShareholdingThreshold", "value": "(ii) Other shareholdings, valued at more than £70,000"},
                       {"name": "RegistrableDate", "value": "2026-10-16"}, {"name": "EndDate", "value": None},
                       {"name": "OrganisationName", "value": "IONQ Inc"}]}
    s = parse_shareholding(item)
    assert s["company"] == "IONQ Inc" and s["over_70k"] and not s["over_15pct"]
    assert s["start"] == date(2026, 10, 16) and s["end"] is None
    p = member_person(item["member"])
    assert p.country == "GB" and p.photo_url.endswith("/Members/5115/Thumbnail") and p.party == "Labour"
    assert snapshot_ref(5115, [{"id": 2}, {"id": 1}]) == snapshot_ref(5115, [{"id": 1}, {"id": 2}])


def test_oge_ocr_tolerance():
    lo, hi = date(2025, 1, 1), date(2026, 11, 19)
    assert parse_ocr_date("9/1812026", lo, hi) == date(2026, 9, 18)
    assert parse_ocr_date("912312026", lo, hi) == date(2026, 9, 23)
    assert parse_ocr_date("911012026", lo, hi) == date(2026, 9, 10)
    assert parse_ocr_date("9,11/2026", lo, hi) == date(2026, 9, 11)
    assert parse_ocr_date("13/45/2026", lo, hi) is None
    assert snap_amount("$1 001 -$15,000") == (1001, 15000)
    assert snap_amount("S1 ,000.001 -$5,000,000") == (1000001, 5000000)
    assert snap_amount("$1,000,001 • $5 000,000") == (1000001, 5000000)
    assert snap_amount("Over $50,000,000") == (50000001, None)
    assert [classify(x) for x in ("salo", "sole", "ourchaso", "lourt:haoo", "Purchase", "Exchange", "-")] == \
        ["SELL", "SELL", "BUY", "BUY", "BUY", "EXCHANGE", "OTHER"]
    assert display_name("Trump, Donald J") == "Donald J. Trump"


def test_oge_278t_excerpt():
    rows = parse_278t((FIX / "oge_278t.txt").read_text(), date(2026, 11, 19))
    numbered = [l for l in (FIX / "oge_278t.txt").read_text().splitlines() if l[:1].isdigit()]
    assert len(rows) == len(numbered) == 27  # toutes les lignes numérotées du scan sont reconnues
    by_line = {r["line"]: r for r in rows}
    assert by_line[15]["description"] == "JPMORGAN CHASE & CO" and by_line[15]["type"] == "SELL"
    assert (by_line[15]["amount_min"], by_line[15]["amount_max"]) == (250001, 500000)
    assert by_line[23]["type"] == "BUY" and by_line[23]["date"] == date(2026, 9, 21)
