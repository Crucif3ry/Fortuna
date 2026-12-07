from datetime import date, timedelta

import pytest

from market.analytics import Holding, PriceBook, Tx, activity_stats, compute_positions, ownership_key, summarize


def book(**kw) -> PriceBook:
    return PriceBook(**kw)


def test_13f_cost_basis_from_successive_snapshots():
    # T1 : 100 titres valant 10 $ ; T2 : 150 titres à 20 $ ; cours actuel 30 $
    hs = [
        Holding("sec_13f", "acc1", date(2024, 3, 31), 1, 100, 1000, "USD"),
        Holding("sec_13f", "acc2", date(2024, 6, 30), 1, 150, 3000, "USD"),
    ]
    b = book(prices={1: [(date(2024, 12, 31), 30.0)]})
    (p,) = compute_positions(hs, [], b)
    assert p.shares == 150
    assert p.cost_usd == pytest.approx(100 * 10 + 50 * 20)
    assert p.value_usd == pytest.approx(4500)
    assert p.perf_pct == pytest.approx((4500 / 2000 - 1) * 100)


def test_13f_position_sold_out_disappears_and_partial_sale_keeps_avg_cost():
    hs = [
        Holding("sec_13f", "a1", date(2024, 3, 31), 1, 100, 1000, "USD"),
        Holding("sec_13f", "a1", date(2024, 3, 31), 2, 10, 100, "USD"),
        Holding("sec_13f", "a2", date(2024, 6, 30), 1, 40, 800, "USD"),
    ]
    b = book(prices={1: [(date(2024, 12, 31), 25.0)]})
    ps = compute_positions(hs, [], b)
    assert [p.security_id for p in ps] == [1]
    assert ps[0].cost_usd == pytest.approx(400)  # coût moyen 10 $ conservé


def test_stock_act_amount_range_converted_to_shares_with_close_price():
    txs = [
        Tx("us_house", date(2024, 1, 10), "BUY", 7, None, None, 8000.5, "USD"),   # 1 001–15 000
        Tx("us_house", date(2024, 6, 10), "SELL", 7, None, None, 8000.5, "USD"),
        Tx("us_house", date(2024, 7, 1), "BUY", 7, None, None, 32500.5, "USD"),
    ]
    b = book(prices={7: [(date(2024, 1, 10), 100.0), (date(2024, 6, 10), 200.0), (date(2024, 7, 1), 250.0),
                         (date(2024, 12, 31), 300.0)]})
    (p,) = compute_positions([], txs, b)
    # achat 80,005 titres, vente 40,0025, achat 130,002
    assert p.shares == pytest.approx(80.005 - 40.0025 + 130.002, rel=1e-6)
    assert p.realized_usd == pytest.approx(40.0025 * 100, rel=1e-6)
    assert p.value_usd == pytest.approx(p.shares * 300)


def test_form4_shares_after_and_split_adjustment():
    # 1 000 titres achetés à 400 $ avant un split 10:1, puis 10 990 détenus déclarés après
    txs = [Tx("sec_form4", date(2024, 3, 1), "BUY", 3, 1000, 400.0, None, "USD", shares_after=1000,
              ownership_key="D|")]
    b = book(prices={3: [(date(2024, 3, 1), 40.0), (date(2024, 12, 31), 50.0)]}, splits={3: [(date(2024, 6, 10), 10.0)]})
    (p,) = compute_positions([], txs, b)
    assert p.shares == pytest.approx(10000)
    assert p.avg_cost_usd == pytest.approx(40.0)
    assert p.perf_pct == pytest.approx(25.0)


def test_hatvp_value_only_in_eur_follows_market_price():
    hs = [Holding("fr_hatvp", "x.xml", date(2024, 1, 15), 9, None, 10_000, "EUR")]
    b = book(prices={9: [(date(2024, 1, 15), 100.0), (date(2024, 12, 31), 120.0)]}, currency={9: "EUR"},
             fx={"EUR": [(date(2024, 1, 15), 1.10), (date(2024, 12, 31), 1.05)]})
    (p,) = compute_positions(hs, [], b)
    assert p.cost_usd == pytest.approx(11_000)
    # valeur = 10 000 € * 1,10 * (120*1,05)/(100*1,10)
    assert p.value_usd == pytest.approx(11_000 * (126 / 110))


def test_holdings_take_precedence_and_summary():
    hs = [Holding("sec_13f", "a", date(2024, 9, 30), 1, 10, 1000, "USD")]
    txs = [Tx("sec_form4", date(2024, 1, 1), "BUY", 2, 5, 10.0, None, "USD")]
    b = book(prices={1: [(date(2024, 12, 31), 150.0)], 2: [(date(2024, 12, 31), 20.0)]})
    ps = {p.security_id: p for p in compute_positions(hs, txs, b)}
    assert ps[1].basis == "holdings" and ps[2].basis == "transactions"
    s = summarize(list(ps.values()))
    assert s["total_value_usd"] == pytest.approx(1500 + 100)
    assert s["total_cost_usd"] == pytest.approx(1000 + 50)
    assert s["n_positions"] == 2


def test_missing_price_and_quantity_falls_back_to_declared_amount():
    txs = [Tx("us_senate", date(2024, 1, 1), "BUY", 5, None, None, 8000, "USD")]
    (p,) = compute_positions([], txs, book())
    assert p.basis == "declared" and p.value_usd == 8000 and p.shares is None


def test_form4_ownership_key_ignores_case_and_last_line_of_day_wins():
    assert ownership_key("I", "By Trust") == ownership_key("i ", "by  trust")
    k_trust, k_direct = ownership_key("I", "By Trust"), ownership_key("D", None)
    txs = [
        Tx("sec_form4", date(2023, 3, 8), "GIFT", 1, 10, None, None, "USD", shares_after=400, ownership_key=ownership_key("I", "by Trust")),
        Tx("sec_form4", date(2025, 12, 30), "GIFT", 1, 10, None, None, "USD", shares_after=390, ownership_key=k_trust),
        Tx("sec_form4", date(2026, 6, 16), "EXERCISE", 1, 300, 20.0, None, "USD", shares_after=700, ownership_key=k_direct, acquired=True),
        Tx("sec_form4", date(2026, 6, 16), "OTHER", 1, 20, 400.0, None, "USD", shares_after=680, ownership_key=k_direct, acquired=False),
    ]
    b = book(prices={1: [(date(2023, 3, 8), 200.0), (date(2026, 12, 1), 400.0)]})
    (p,) = compute_positions([], txs, b)
    assert p.shares == 390 + 680


def test_normalize_issuer():
    from market.jobs import normalize_issuer
    assert normalize_issuer("CHUBB LIMITED") == normalize_issuer("Chubb Ltd") == "chubb"
    assert normalize_issuer("Kraft Heinz Co") == normalize_issuer("Kraft Heinz Co/The") == "kraft heinz"
    assert normalize_issuer("Procter & Gamble Co") == "procter and gamble"


def test_activity_stats_converts_to_usd():
    txs = [
        Tx("us_house", date(2024, 1, 10), "BUY", 1, None, None, 8000.5, "USD"),
        Tx("de_bafin", date(2024, 2, 1), "SELL", 2, 100, 50.0, 5000.0, "EUR"),
        Tx("es_cnmv", date(2024, 3, 1), "BUY", 3, 10, 20.0, None, "EUR"),
        Tx("sec_form4", date(2023, 5, 1), "GIFT", 4, 10, None, None, "USD"),
    ]
    b = book(fx={"EUR": [(date(2024, 1, 1), 1.1)]})
    a = activity_stats(txs, b)
    assert (a["n_buys"], a["n_sells"]) == (2, 1)
    assert a["buy_volume_usd"] == pytest.approx(8000.5 + 200 * 1.1)
    assert a["sell_volume_usd"] == pytest.approx(5000 * 1.1)
    assert a["first_activity"] == date(2024, 1, 10)


def test_floor_values_are_flagged():
    hs = [Holding("uk_parliament", "1:a", date(2026, 1, 1), 5, None, 70000, "GBP", True)]
    b = book(prices={5: [(date(2026, 1, 1), 10.0), (date(2026, 6, 1), 12.0)]}, currency={5: "GBP"},
             fx={"GBP": [(date(2026, 1, 1), 1.3)]})
    (p,) = compute_positions(hs, [], b)
    assert p.is_floor and p.value_usd == pytest.approx(70000 * 1.3 * 1.2)
    assert summarize([p])["has_floor_values"]


def test_period_returns_weighted_by_current_value_and_coverage():
    from market.analytics import Position, period_returns

    today = date(2026, 12, 1)
    b = book(prices={
        # titre 1 : 100 il y a 1 an, 150 il y a 1 mois, 200 aujourd'hui ; historique depuis 6 ans
        1: [(date(2020, 1, 1), 50.0), (date(2025, 12, 1), 100.0), (date(2026, 11, 1), 150.0), (today, 200.0)],
        # titre 2 : coté depuis 2 mois seulement -> exclu du calcul 1 an et 5 ans
        2: [(date(2026, 10, 1), 10.0), (date(2026, 11, 1), 10.0), (today, 11.0)],
    })
    pos = [
        Position(1, 10, 1000, 3000, 200, 0, "transactions", today, None),
        Position(2, 100, 1000, 1000, 11, 0, "transactions", today, None),
    ]
    r = period_returns(pos, b, today)
    # 1 mois : (3000 * 200/150 + 1000 * 11/10) / 4000 - 1
    assert r["perf_1m"] == pytest.approx(((3000 * 200 / 150 + 1000 * 1.1) / 4000 - 1) * 100)
    assert r["perf_1y"] == pytest.approx(100.0)  # seul le titre 1 (75 % de la valeur) : 100 -> 200
    assert r["coverage_1y"] == pytest.approx(75.0)
    assert r["perf_5y"] == pytest.approx(300.0)  # 50 -> 200
    # couverture insuffisante -> pas de chiffre
    assert period_returns(pos, b, today, min_coverage=80)["perf_1y"] is None


def test_stock_act_without_any_price_is_valued_at_declared_amount():
    """Ticker sans aucun cours : la ligne n'est plus ignorée, elle vaut le montant déclaré net (achats - ventes)."""
    txs = [
        Tx("us_house", date(2025, 1, 10), "BUY", 7, None, None, 50_000.0, "USD"),
        Tx("us_house", date(2025, 3, 10), "BUY", 7, None, None, 25_000.0, "USD"),
        Tx("us_house", date(2025, 6, 10), "SELL", 7, None, None, 15_000.0, "USD"),
    ]
    (p,) = compute_positions([], txs, book())
    assert p.basis == "declared" and p.shares is None
    assert p.value_usd == pytest.approx(60_000.0) and p.cost_usd == 0.0
    s = summarize([p])
    assert s["total_value_usd"] == pytest.approx(60_000.0) and s["perf_pct"] is None


def test_trade_before_price_history_uses_first_known_price():
    """Opération antérieure au premier cours connu : quantité estimée avec ce premier cours, plus ignorée."""
    txs = [Tx("us_senate", date(2019, 5, 2), "BUY", 3, None, None, 10_000.0, "USD")]
    b = book(prices={3: [(date(2021, 11, 18), 50.0), (date(2026, 12, 1), 100.0)]})
    (p,) = compute_positions([], txs, b)
    assert p.shares == pytest.approx(200.0) and p.value_usd == pytest.approx(20_000.0)


def test_parallel_downloads_run_concurrently_and_stop_on_throttle():
    import time as _t

    from market.jobs import _parallel

    stored = []

    def slow(item, throttled):
        _t.sleep(0.2)
        return item * 2

    t0 = _t.perf_counter()
    assert _parallel(list(range(8)), slow, lambda i, r: stored.append(r), workers=4) == 8
    assert _t.perf_counter() - t0 < 0.8 and stored == [0, 2, 4, 6, 8, 10, 12, 14]  # ordre conservé

    def limited(item, throttled):
        throttled.hit()
        return None

    assert _parallel(list(range(50)), limited, lambda i, r: None, workers=1) == 0


def test_rate_limited_client_spaces_requests_across_threads():
    import threading
    import time as _t

    from fortuna_common.http import RateLimitedClient

    http = RateLimitedClient(rates={"example.org": 10.0})
    stamps = []

    def hit():
        http._throttle("https://example.org/x")
        stamps.append(_t.monotonic())

    threads = [threading.Thread(target=hit) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stamps.sort()
    assert all(b - a >= 0.09 for a, b in zip(stamps, stamps[1:]))  # 10 req/s respectées


def test_convergence_score_families_bonus_and_net_sale():
    from market.convergence import Signal, family_of, level, score_signals

    d = date(2026, 11, 20)
    sig = [
        Signal(1, 10, "politician", "BUY", d, 15_000, "Élue"),
        Signal(1, 11, "insider", "BUY", d, 500_000, "PDG"),
        Signal(1, 11, "insider", "BUY", d, 100_000, "PDG"),      # même personne : compte une fois
        Signal(1, 12, "fund", "BUY", d, 1_000_000, "Fonds"),
        Signal(2, 13, "insider", "BUY", d, 10_000, "DG"),
        Signal(2, 14, "insider", "SELL", d, 50_000, "CFO"),      # vente nette : score annulé
        Signal(3, 15, "other_insider", "BUY", d, 1_000, "Holding"),
    ]
    s = score_signals(sig)
    assert s[1].score == 2 + 3 + 1 + 2 and s[1].counts["insider"] == 1 and s[1].buyers == ["Élue", "PDG", "Fonds"]
    assert s[2].score == 0 and s[2].cancelled
    assert s[3].score == 1  # une seule famille : pas de bonus
    assert level(7) == "high" and level(6) == "medium" and level(5) == "medium" and level(3) == "low" and level(1) is None
    assert score_signals(sig, {"politician": 5, "insider": 0, "other_insider": 0, "fund": 0, "bonus": 0})[1].score == 5
    assert family_of("politician", "us_house", None, False) == "politician"
    assert family_of("executive", "de_bafin", "Personne étroitement liée", False) == "other_insider"
    assert family_of("executive", "sec_form4", "CEO", False) == "insider"
    assert family_of("investor", "sec_13f", None, False) is None


def test_pea_eligibility_rule():
    from fortuna_common.pea import pea_eligible

    assert pea_eligible("FR0000121014")            # LVMH
    assert pea_eligible("DE0007164600")            # SAP
    assert pea_eligible("NL0000235190")            # Airbus (Pays-Bas)
    assert not pea_eligible("US0378331005")        # Apple
    assert not pea_eligible("GB00B03MLX29")        # Royaume-Uni : hors UE
    assert not pea_eligible("IE00B5BMR087", name="iShares Core S&P 500 UCITS ETF")  # fonds : hors règle
    assert pea_eligible(None, "ES") and not pea_eligible(None, "US") and not pea_eligible(None, None)


def test_replay_theoretical_vs_delayed():
    """Rejeu des déclarations : exécution au jour de l'opération contre au jour de la publication."""
    from fortuna_common.replay import Event, aligned, replay_index, total_return

    d = [date(2026, 1, 5) + timedelta(days=i) for i in range(5)]
    prices = {1: aligned(d, [(x, 100.0 + 10 * i) for i, x in enumerate(d)])}  # 100 → 140
    theo, started = replay_index(d, prices, [Event(d[1], "delta", "tx", 1, 10)])
    assert theo[0] is None and started == d[1]
    assert theo[1] == 100 and abs(theo[4] - 140 / 110 * 100) < 1e-9
    late, _ = replay_index(d, prices, [Event(d[3], "delta", "tx", 1, 10)], cash_from=started)
    assert late[1:4] == [100.0, 100.0, 100.0]  # en liquidités jusqu'à la publication
    assert abs(late[4] - 140 / 130 * 100) < 1e-9
    assert total_return(late) - total_return(theo) < -19  # le délai coûte ~20 points ici
    # vente supérieure à la détention : bornée à zéro, la courbe reste plate ensuite
    flat, _ = replay_index(d, prices, [Event(d[0], "delta", "tx", 1, 5), Event(d[2], "delta", "tx", 1, -50)])
    assert flat[3] == flat[4]


def test_replay_snapshots_and_set():
    """Photo de portefeuille : un titre absent de la photo suivante est soldé ; Form 4 : shares_after remplace."""
    from fortuna_common.replay import Event, aligned, replay_index

    d = [date(2026, 3, 2) + timedelta(days=i) for i in range(4)]
    prices = {1: aligned(d, [(d[0], 10.0), (d[1], 20.0), (d[2], 20.0), (d[3], 40.0)]),
              2: aligned(d, [(d[0], 50.0), (d[1], 50.0), (d[2], 100.0), (d[3], 100.0)])}
    ev = [Event(d[0], "snapshot", "snap:sec_13f", book={1: 5, 2: 1}),   # 50 $ + 50 $
          Event(d[1], "snapshot", "snap:sec_13f", book={2: 3})]         # titre 1 soldé
    vals, _ = replay_index(d, prices, ev)
    assert vals[1] == 150.0           # titre 1 double (moitié du portefeuille) : +50 %
    assert vals[2] == 300.0           # seul le titre 2 reste, il double
    assert vals[3] == 300.0           # la hausse du titre 1 ne compte plus
    s, _ = replay_index(d, prices, [Event(d[0], "set", "f4", 1, 10), Event(d[0], "set", "f4", 1, 4)])
    assert s[3] == 400.0


def test_copy_portfolio_allocation():
    """Copy-Portfolio : actions entières, reliquat réinvesti, lignes trop chères, rééquilibrage depuis l'existant."""
    from fortuna_common.copytrade import Target, allocate, orders_text

    t = [Target("AAA", "A", 50, 100.0), Target("BBB", "B", 30, 33.0), Target("CCC", "C", 20, 3000.0),
         Target("DDD", "D", 5, None)]
    r = allocate(t, 1000.0)
    by = {x["symbol"]: x for x in r["lines"]}
    # 52,6 % de 1000 = 526 → 5 AAA ; 31,6 % = 316 → 9 BBB ; CCC (3000 €) trop cher ; puis reliquat
    assert by["AAA"]["shares"] >= 5 and by["BBB"]["shares"] >= 9 and by["CCC"]["shares"] == 0
    assert r["cash_left"] >= 0 and abs(r["invested"] + r["cash_left"] - 1000) < 1e-6
    assert r["cash_left"] < 100  # le reliquat a servi tant qu'une action restait abordable
    assert r["too_expensive"] == ["CCC"] and r["unpriced"] == ["DDD"]
    # rééquilibrage : 8 AAA déjà détenus + une ligne hors cible vendue, aucun apport
    r2 = allocate(t[:2], 0.0, {"AAA": 8, "ZZZ": 10}, {"ZZZ": 20.0})
    b2 = {x["symbol"]: x for x in r2["lines"]}
    assert r2["total"] == 8 * 100 + 10 * 20
    assert b2["ZZZ"]["order"] == "SELL" and b2["ZZZ"]["order_shares"] == 10
    assert b2["AAA"]["order"] == "SELL" and b2["BBB"]["order"] == "BUY"
    assert r2["buy_amount"] <= r2["sell_amount"] + 1e-6  # les ventes financent les achats
    assert orders_text(r2["lines"]).splitlines()[0].startswith("SELL")
    assert allocate(t, 1000.0, max_lines=1)["lines"][0]["target_weight"] == 100
