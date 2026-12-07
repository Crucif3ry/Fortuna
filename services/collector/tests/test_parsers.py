from datetime import date
from decimal import Decimal
from pathlib import Path

from collector.companies import match_company
from collector.connectors.fr_amf import parse_declaration_text
from collector.connectors.fr_hatvp import parse_declaration, parse_list
from collector.connectors.sec_13f import parse_info_table, pick_info_table
from collector.connectors.sec_form4 import parse_form4, raw_xml_path
from collector.connectors.us_house import member_person, parse_index, parse_ptr_text
from collector.connectors.us_senate import parse_ptr_html
from collector.edgar import parse_cik_search

FIX = Path(__file__).parent / "fixtures"


def test_13f_aggregates_by_cusip_and_skips_options_and_bonds():
    rows = parse_info_table((FIX / "13f_infotable.xml").read_bytes(), date(2024, 2, 14))
    assert [r.cusip for r in rows] == ["037833100", "02079K305"]
    apple = rows[0]
    assert apple.shares == 400000 and apple.value == Decimal(100_000_000)


def test_13f_values_in_thousands_before_2023():
    rows = parse_info_table((FIX / "13f_infotable.xml").read_bytes(), date(2022, 11, 14))
    assert rows[0].value == Decimal(100_000_000_000)


def test_13f_detects_thousands_reported_after_2023():
    xml = (FIX / "13f_infotable.xml").read_text().replace("75000000", "75000").replace("25000000", "25000") \
        .replace("14000000", "14000")
    rows = parse_info_table(xml.encode(), date(2024, 2, 14))
    assert rows[0].value == Decimal(100_000_000) and rows[1].value == Decimal(14_000_000)


def test_pick_info_table():
    assert pick_info_table(["primary_doc.xml", "46994.xml", "0001-index.htm"]) == "46994.xml"
    assert pick_info_table(["primary_doc.xml", "form13fInfoTable.xml"]) == "form13fInfoTable.xml"
    assert pick_info_table(["primary_doc.xml"]) is None


def test_form4():
    rows = parse_form4((FIX / "form4.xml").read_bytes(), "0001-24-000001")
    assert len(rows) == 2
    buy, sell = rows
    assert buy["type"] == "BUY" and buy["ticker"] == "TSLA" and buy["shares"] == 1000
    assert buy["price"] == Decimal("170.50") and buy["after"] == 411063011 and buy["acquired"]
    assert sell["type"] == "SELL" and not sell["acquired"] and sell["date"] == date(2024, 3, 15)
    assert raw_xml_path("xslF345X05/wf-form4_171.xml") == "wf-form4_171.xml"
    assert raw_xml_path("doc4.xml") == "doc4.xml"


def test_house_ptr_text():
    rows = parse_ptr_text((FIX / "house_ptr.txt").read_text())
    assert len(rows) == 5
    g, n, m, t, b = rows
    assert (g["owner"], g["ticker"], g["kind"], g["type"]) == ("SP", "GOOGL", "ST", "BUY")
    assert (g["amount_min"], g["amount_max"]) == (1_000_001, 5_000_000)
    assert g["date"] == date(2025, 1, 14)
    assert (n["owner"], n["ticker"], n["type"], n["amount_max"]) == ("JT", "NVDA", "SELL", 500_000)
    assert m["owner"] is None and m["ticker"] == "MSFT"
    assert t["kind"] == "OP"
    assert b["ticker"] is None and b["kind"] == "GS"


def test_house_index_and_person():
    xml = b"""<FinancialDisclosure><Member><Prefix>Hon.</Prefix><Last>Example</Last><First>Jane</First><Suffix/>
      <FilingType>P</FilingType><StateDst>CA11</StateDst><Year>2025</Year><FilingDate>1/15/2025</FilingDate>
      <DocID>20026590</DocID></Member><Member><Last>Other</Last><First>Bob</First><FilingType>O</FilingType>
      <StateDst>TX02</StateDst><Year>2025</Year><FilingDate>5/15/2025</FilingDate><DocID>10059999</DocID></Member>
      </FinancialDisclosure>"""
    rows = parse_index(xml)
    assert len(rows) == 1 and rows[0]["doc_id"] == "20026590" and rows[0]["filing_date"] == date(2025, 1, 15)
    p = member_person(rows[0])
    assert p.full_name == "Jane Example" and p.external_id == "jane example|CA" and p.country == "US"


def test_senate_ptr_html():
    rows = parse_ptr_html((FIX / "senate_ptr.html").read_bytes())
    assert [r["ticker"] for r in rows] == ["AAPL", "GOOG", None]
    assert rows[0]["type"] == "BUY" and rows[0]["amount_min"] == "15,001" and rows[0]["owner"] == "Spouse"
    assert rows[1]["type"] == "SELL"


def test_hatvp_declaration():
    d = parse_declaration((FIX / "hatvp_di.xml").read_bytes())
    assert d["date"] == date(2024, 9, 12)
    names = [p["societe"] for p in d["participations"]]
    assert names == ["TOTALENERGIES SE", "LVMH", "SCI des Orangers"]
    assert d["participations"][0]["evaluation"] == Decimal(4520)
    assert d["participations"][1]["evaluation"] == Decimal("12000.50")


def test_hatvp_list_filter():
    csv = ("civilite;prenom;nom;classement;type_mandat;qualite;type_document;open_data;url_photo\n"
           "Mme;Claire;EXEMPLE;e;depute;Députée;di;abc.xml;\n"
           "M.;Paul;MAIRE;m;commune;Maire;di;def.xml;\n"
           "M.;Luc;SANSXML;s;senateur;Sénateur;di;;\n"
           "M.;Max;DSP;d;depute;Député;dsp;ghi.xml;\n")
    rows = parse_list(csv, {"depute", "senateur"})
    assert [r["nom"] for r in rows] == ["EXEMPLE"]


def test_company_matching():
    assert match_company("TOTALENERGIES SE").ticker == "TTE"
    assert match_company("Total").ticker == "TTE"
    assert match_company("LVMH Moët Hennessy Louis Vuitton").ticker == "MC"
    assert match_company("ENI S.p.A.").ticker == "ENI"
    assert match_company("SCI des Orangers") is None
    assert match_company("Totalement Bio SARL") is None
    assert match_company("Caisse locale - Crédit Agricole") is None
    assert match_company("credit agricole").ticker == "ACA"
    assert match_company("PEA BANQUE POSTALE") is None
    assert match_company("Air France").ticker == "AF"
    assert match_company("fnac darty").ticker == "FNAC"


def test_amf_declaration():
    d = parse_declaration_text((FIX / "amf_dd.txt").read_text())
    assert d["name"] == "Jean EXEMPLE" and d["function"] == "Président-directeur général"
    assert d["issuer"] == "LVMH MOET HENNESSY LOUIS VUITTON"
    (t,) = d["transactions"]
    assert t["type"] == "BUY" and t["date"] == date(2024, 7, 25)
    assert t["price"] == Decimal("645.0000") and t["volume"] == Decimal("2000.0000") and t["isin"] == "FR0000121014"



def test_amf_holding_rectificative_two_trades():
    """PDF BDIF réel (anonymisé) : holding liée au dirigeant, deux opérations, déclaration rectificative."""
    d = parse_declaration_text((FIX / "amf_dd_holding.txt").read_text())
    assert d["name"] == "Paul EXEMPLE" and d["linked"] == "HOLDING EXEMPLE N.V."
    assert d["issuer"] == "LOUIS HACHETTE GROUP S.A." and d["replaces"] == "2026DD1120583"
    t1, t2 = d["transactions"]
    assert t1["type"] == t2["type"] == "BUY" and t1["date"] == date(2026, 6, 9)
    assert t1["price"] == Decimal("1.7492") and t1["volume"] == Decimal("3623.0000") and t1["isin"] == "FR001400TL40"
    assert t1["venue"] == "Euronext Growth Paris" and not t1["off_market"] and t2["volume"] == Decimal("5250.0000")


def test_amf_free_shares_are_grants_and_english_copy_ignored():
    d = parse_declaration_text((FIX / "amf_dd_grant.txt").read_text())
    (t,) = d["transactions"]          # la copie anglaise (et sa « Cession ») est ignorée
    assert t["type"] == "GRANT" and t["options_linked"] and t["isin"] == "FR0000052292" and t["date"] == date(2026, 6, 4)
    assert d["name"] == "Marie EXEMPLE" and d["linked"] is None


def test_amf_helpers():
    from collector.connectors.fr_amf import _date, _person, _tx_type, is_entity_name

    assert _date("1er décembre 2026") == date(2026, 12, 1) and _date("02/12/2026") == date(2026, 12, 2)
    assert _person("KER HOLDING s.à r.l. de droit luxembourgeois personne morale liée à HLD Europe SCA, administrateur") == (
        "HLD Europe SCA", "administrateur", "KER HOLDING")
    assert _person("Clara X personne liée à Isabelle X, DRH") == ("Isabelle X", "DRH", "Clara X")
    assert _tx_type("Acquisition", True, Decimal("12")) == "EXERCISE" and _tx_type("Acquisition", False, None) == "BUY"
    assert _tx_type("Attribution définitive d'actions de performance", False, None) == "GRANT"
    assert is_entity_name("SOCIETE PAUL RICARD") and not is_entity_name("Jean-Luc EXEMPLE")


def test_fr_indices():
    from fortuna_common.fr_indices import classify, in_index

    assert classify("LVMH MOET HENNESSY-LOUIS VUITTON") == ("LVMH", "cac40")
    assert classify("COMPAGNIE DE SAINT-GOBAIN") == ("Saint-Gobain", "cac40")
    assert classify("VUSIONGROUP") == ("Vusion", "sbf120") and classify("ABC ARBITRAGE") is None
    assert in_index("TOTALENERGIES SE", "cac40") and in_index("WENDEL") and not in_index("WENDEL", "cac40")

def test_edgar_cik_search():
    atom = b"""<?xml version="1.0" encoding="ISO-8859-1" ?><feed xmlns="http://www.w3.org/2005/Atom">
      <entry><content type="text/xml"><company-info><cik>0001656456</cik><name>Appaloosa LP</name></company-info></content></entry>
      <entry><content type="text/xml"><company-info><cik>0001006438</cik><name>APPALOOSA MANAGEMENT LP</name></company-info></content></entry>
      </feed>"""
    assert parse_cik_search(atom)[0] == ("0001656456", "Appaloosa LP")


FORM4_PLAN = b"""<?xml version="1.0"?><ownershipDocument><schemaVersion>X0508</schemaVersion>
<issuer><issuerCik>1</issuerCik><issuerName>Demo Corp</issuerName><issuerTradingSymbol>DEMO</issuerTradingSymbol></issuer>
<aff10b5One>1</aff10b5One>
<nonDerivativeTable>
 <nonDerivativeTransaction><securityTitle><value>Common Stock</value></securityTitle>
  <transactionDate><value>2025-05-01</value></transactionDate>
  <transactionCoding><transactionCode>S</transactionCode><footnoteId id="F1"/></transactionCoding>
  <transactionAmounts><transactionShares><value>500</value></transactionShares>
   <transactionPricePerShare><value>10</value></transactionPricePerShare>
   <transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode></transactionAmounts>
 </nonDerivativeTransaction>
 <nonDerivativeTransaction><securityTitle><value>Common Stock</value></securityTitle>
  <transactionDate><value>2025-05-02</value></transactionDate>
  <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
  <transactionAmounts><transactionShares><value>100</value></transactionShares>
   <transactionPricePerShare><value>9</value></transactionPricePerShare>
   <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode></transactionAmounts>
 </nonDerivativeTransaction>
</nonDerivativeTable>
<footnotes><footnote id="F1">Sold pursuant to a Rule 10b5-1 trading plan adopted on January 3, 2025.</footnote></footnotes>
</ownershipDocument>"""


def test_form4_10b5_1_plan_detection():
    sale, buy = parse_form4(FORM4_PLAN, "acc")
    assert sale["planned"] is True and buy["planned"] is False  # note explicite : seule la vente est programmée
    box_only = FORM4_PLAN.replace(b"10b5-1", b"trading")
    assert all(r["planned"] for r in parse_form4(box_only, "acc"))  # case cochée sans précision : tout programmé
    no_box = box_only.replace(b"<aff10b5One>1</aff10b5One>", b"<aff10b5One>0</aff10b5One>")
    assert not any(r["planned"] for r in parse_form4(no_box, "acc"))
    assert not any(r["planned"] for r in parse_form4((FIX / "form4.xml").read_bytes(), "acc"))  # avant 2023
