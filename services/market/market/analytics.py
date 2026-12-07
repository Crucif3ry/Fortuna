"""Calcul des positions, de la valorisation et de la performance d'une personne (fonctions pures).

Deux bases de calcul :
  * holdings     — photos déclarées (13F, HATVP) : la dernière photo donne les quantités ; le coût moyen
                   est reconstitué à partir des photos successives (prix implicite = valeur / quantité).
  * transactions — opérations déclarées (STOCK Act, Form 4, AMF) rejouées chronologiquement au coût moyen
                   pondéré. Si la quantité n'est pas déclarée (STOCK Act : fourchette de montant), elle est
                   estimée par montant médian / cours de clôture du jour.
Tous les montants sont convertis en USD. Les quantités sont ramenées à la base actuelle (splits).
"""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

HOLDING_SOURCES = {"sec_13f", "fr_hatvp", "uk_parliament"}
ACQUIRE = {"BUY", "GRANT", "EXERCISE"}
DISPOSE = {"SELL", "GIFT"}
EPS = 1e-6


def ownership_key(ownership: str | None, nature: str | None) -> str:
    """Clé de détention Form 4 : 'I' + 'By Trust' == 'I' + 'by  trust' (la casse varie d'un dépôt à l'autre)."""
    norm = " ".join((nature or "").lower().split())
    return f"{(ownership or '').strip().upper()}|{norm}"


@dataclass
class Holding:
    source: str
    source_ref: str
    as_of: date
    security_id: int | None
    shares: float | None
    value: float | None
    currency: str
    is_floor: bool = False  # valeur plancher déclarée (« plus de 70 000 £ »)


@dataclass
class Tx:
    source: str
    tx_date: date
    tx_type: str
    security_id: int | None
    shares: float | None
    price: float | None
    amount: float | None
    currency: str
    shares_after: float | None = None
    ownership_key: str | None = None
    acquired: bool | None = None


@dataclass
class Position:
    security_id: int
    shares: float | None
    cost_usd: float
    value_usd: float
    price_usd: float | None
    realized_usd: float
    basis: str
    as_of: date | None
    first_date: date | None
    is_floor: bool = False

    @property
    def avg_cost_usd(self) -> float | None:
        return self.cost_usd / self.shares if self.shares and self.shares > EPS else None

    @property
    def unrealized_usd(self) -> float | None:
        return self.value_usd - self.cost_usd if self.cost_usd > 0 else None

    @property
    def perf_pct(self) -> float | None:
        return (self.value_usd / self.cost_usd - 1) * 100 if self.cost_usd > 0 else None


@dataclass
class PriceBook:
    """Cours de clôture (devise locale), taux de change (-> USD) et splits, avec recherche à date."""
    prices: dict[int, list[tuple[date, float]]] = field(default_factory=dict)
    currency: dict[int, str] = field(default_factory=dict)
    fx: dict[str, list[tuple[date, float]]] = field(default_factory=dict)
    splits: dict[int, list[tuple[date, float]]] = field(default_factory=dict)

    @staticmethod
    def _at(series: list[tuple[date, float]] | None, d: date) -> float | None:
        if not series:
            return None
        i = bisect_right(series, (d, float("inf")))
        if i == 0:
            return series[0][1] if (series[0][0] - d).days <= 7 else None
        return series[i - 1][1]

    def fx_usd(self, currency: str, d: date | None = None) -> float | None:
        if currency == "USD":
            return 1.0
        s = self.fx.get(currency)
        if not s:
            return None
        return s[-1][1] if d is None else self._at(s, d)

    def close(self, sid: int, d: date) -> float | None:
        return self._at(self.prices.get(sid), d)

    def close_usd(self, sid: int, d: date) -> float | None:
        p = self.close(sid, d)
        fx = self.fx_usd(self.currency.get(sid, "USD"), d)
        return p * fx if p is not None and fx else None

    def first_usd(self, sid: int) -> float | None:
        """Premier cours connu (en USD) : sert d'estimation pour une opération antérieure à l'historique."""
        s = self.prices.get(sid)
        if not s:
            return None
        d, p = s[0]
        fx = self.fx_usd(self.currency.get(sid, "USD"), d)
        return p * fx if fx else None

    def latest_usd(self, sid: int) -> tuple[float | None, date | None]:
        s = self.prices.get(sid)
        if not s:
            return None, None
        d, p = s[-1]
        fx = self.fx_usd(self.currency.get(sid, "USD"))
        return (p * fx if fx else None), d

    def split_factor(self, sid: int, d: date) -> float:
        """Facteur multiplicatif pour convertir une quantité datée de d en quantité actuelle."""
        f = 1.0
        for sd, ratio in self.splits.get(sid, []):
            if sd > d and ratio > 0:
                f *= ratio
        return f


def _holdings_positions(rows: list[Holding], book: PriceBook) -> dict[int, Position]:
    out: dict[int, Position] = {}
    by_source: dict[str, list[Holding]] = defaultdict(list)
    for h in rows:
        by_source[h.source].append(h)
    for source, hs in by_source.items():
        snaps: dict[tuple[date, str], list[Holding]] = defaultdict(list)
        for h in hs:
            snaps[(h.as_of, h.source_ref)].append(h)
        ordered = sorted(snaps)
        state: dict[int, dict] = {}
        for key in ordered:
            as_of = key[0]
            present = set()
            for h in snaps[key]:
                if h.security_id is None:
                    continue
                sid = h.security_id
                present.add(sid)
                fx = book.fx_usd(h.currency, as_of) or (1.0 if h.currency == "USD" else None)
                value_usd = h.value * fx if h.value is not None and fx else None
                f = book.split_factor(sid, as_of)
                shares = h.shares * f if h.shares else None
                if shares and value_usd:
                    px = value_usd / shares
                else:
                    px = book.close_usd(sid, as_of)
                st = state.setdefault(sid, {"shares": 0.0, "cost": 0.0, "first": as_of})
                if shares is None:
                    # pas de quantité : on suit la valeur déclarée (coût = valeur à la date de déclaration)
                    st.update(shares=None, cost=value_usd or 0.0, value=value_usd, px=None, as_of=as_of,
                              floor=h.is_floor)
                    continue
                prev = st["shares"] or 0.0
                delta = shares - prev
                if delta > EPS:
                    st["cost"] += delta * (px or 0.0)
                elif delta < -EPS and prev > EPS:
                    st["cost"] -= st["cost"] / prev * (-delta)
                st.update(shares=shares, value=value_usd, px=px, as_of=as_of)
            for sid in list(state):
                if sid not in present:
                    del state[sid]  # titre absent de la photo : position soldée
        latest = ordered[-1][0] if ordered else None
        for sid, st in state.items():
            if st.get("as_of") != latest:
                continue
            price_now, _ = book.latest_usd(sid)
            if st["shares"]:
                value = st["shares"] * price_now if price_now else (st.get("value") or 0.0)
            else:
                then = book.close_usd(sid, st["as_of"])
                value = (st.get("value") or 0.0) * (price_now / then) if price_now and then else (st.get("value") or 0.0)
            out[sid] = Position(sid, st["shares"], max(st["cost"], 0.0), value, price_now or st.get("px"), 0.0,
                                "holdings", st["as_of"], st["first"], bool(st.get("floor")))
    return out


def _tx_positions(txs: list[Tx], book: PriceBook) -> dict[int, Position]:
    out: dict[int, Position] = {}
    by_sec: dict[int, list[Tx]] = defaultdict(list)
    for t in txs:
        if t.security_id is not None:
            by_sec[t.security_id].append(t)
    for sid, ts in by_sec.items():
        ts.sort(key=lambda t: t.tx_date)  # tri stable : conserve l'ordre des lignes d'un même jour
        shares = cost = realized = 0.0
        last_after: dict[str, tuple[date, float]] = {}
        first_px: float | None = None
        declared_net = 0.0
        for t in ts:
            f = book.split_factor(sid, t.tx_date)
            fx = book.fx_usd(t.currency, t.tx_date) or (1.0 if t.currency == "USD" else None)
            px = None
            if t.price and t.price > 0 and fx:
                px = t.price / f * fx
            if px is None:
                # cours du jour, sinon premier cours connu (opération antérieure à l'historique de cours)
                px = book.close_usd(sid, t.tx_date) or book.first_usd(sid)
            if first_px is None:
                first_px = px
            if t.shares_after is not None:
                last_after[t.ownership_key or "-"] = (t.tx_date, t.shares_after * f)
            if t.shares:
                q = t.shares * f
            elif t.amount and px and fx:
                q = t.amount * fx / px
            else:
                # aucun cours pour ce titre : on suit le montant déclaré (milieu de fourchette), achats - ventes
                if t.amount and fx:
                    sign = 1 if (t.tx_type in ACQUIRE or (t.tx_type not in DISPOSE and t.acquired is True)) else \
                        -1 if (t.tx_type in DISPOSE or t.acquired is False) else 0
                    declared_net = max(declared_net + sign * t.amount * fx, 0.0)
                continue
            if t.tx_type in ACQUIRE or (t.tx_type not in DISPOSE and t.acquired is True):
                shares += q
                cost += q * (px or 0.0)
            elif t.tx_type in DISPOSE or t.acquired is False:
                q = min(q, shares)
                if q <= EPS:
                    continue
                avg = cost / shares
                if px:
                    realized += q * (px - avg)
                cost -= avg * q
                shares -= q
        if last_after:
            declared = sum(v for _, v in last_after.values())
            if declared > shares + EPS:
                cost += (declared - shares) * (first_px or 0.0)  # titres détenus avant la 1re opération connue
            shares = declared
        if shares <= EPS and abs(realized) < EPS:
            if declared_net > EPS:
                # titre sans aucun cours (ticker non coté chez nos fournisseurs) : valorisé au montant déclaré net,
                # coût inconnu (exclu du calcul de performance), quantité inconnue
                out[sid] = Position(sid, None, 0.0, declared_net, None, 0.0, "declared",
                                    ts[-1].tx_date, ts[0].tx_date)
            continue
        price_now, _ = book.latest_usd(sid)
        value = shares * price_now if price_now and shares > EPS else 0.0
        out[sid] = Position(sid, shares if shares > EPS else 0.0, cost if shares > EPS else 0.0, value, price_now,
                            realized, "transactions", ts[-1].tx_date, ts[0].tx_date)
    return out


def compute_positions(holdings: list[Holding], txs: list[Tx], book: PriceBook) -> list[Position]:
    hp = _holdings_positions(holdings, book)
    tp = _tx_positions([t for t in txs if t.source not in HOLDING_SOURCES], book)
    merged = dict(tp)
    for sid, p in hp.items():
        # la photo déclarée prime, mais on garde la plus-value réalisée issue des transactions
        realized = tp[sid].realized_usd if sid in tp else 0.0
        p.realized_usd = realized
        merged[sid] = p
    return list(merged.values())


def tx_amount_usd(t: Tx, book: PriceBook) -> float | None:
    """Montant d'une opération en USD : montant déclaré (milieu de fourchette), sinon quantité x prix."""
    fx = book.fx_usd(t.currency, t.tx_date) or (1.0 if t.currency == "USD" else None)
    if t.amount and fx:
        return t.amount * fx
    if t.shares and t.price and fx:
        return t.shares * t.price * fx
    if t.shares and t.security_id is not None:
        px = book.close_usd(t.security_id, t.tx_date)
        return t.shares * px if px else None
    return None


def activity_stats(txs: list[Tx], book: PriceBook) -> dict:
    """Flux déclarés : nombre et volume (USD) des achats et des ventes, première opération."""
    out = {"n_buys": 0, "n_sells": 0, "buy_volume_usd": 0.0, "sell_volume_usd": 0.0, "first_activity": None}
    for t in txs:
        if t.tx_type not in ("BUY", "SELL"):
            continue
        side = "buy" if t.tx_type == "BUY" else "sell"
        out[f"n_{side}s"] += 1
        out[f"{side}_volume_usd"] += tx_amount_usd(t, book) or 0.0
        if out["first_activity"] is None or t.tx_date < out["first_activity"]:
            out["first_activity"] = t.tx_date
    return out


PERIODS = {"1m": 30, "1y": 365, "3y": 1096, "5y": 1826}


def period_returns(positions: list[Position], book: PriceBook, today: date, min_coverage: float = 50.0) -> dict:
    """Performance du portefeuille ACTUEL sur 1 mois / 1 an / 3 ans / 5 ans (achat-conservation, poids d'aujourd'hui).

    Chaque ligne cotée contribue au prorata de sa valeur actuelle : rendement = sum(w * P_fin / P_debut) / sum(w) - 1,
    en devise de cotation (comme un indice). Une ligne sans cours au début de la période est ignorée ; si les lignes
    retenues pèsent moins de `min_coverage` % de la valeur, la performance de la période n'est pas calculée (None).
    `coverage_1y` : part couverte sur 1 an (affichée comme indice de confiance)."""
    held = [p for p in positions if p.value_usd > 0]
    total = sum(p.value_usd for p in held)
    out: dict = {f"perf_{k}": None for k in PERIODS} | {"coverage_1y": 0.0}
    if not total:
        return out
    for key, days in PERIODS.items():
        start = today - timedelta(days=days)
        num = covered = 0.0
        for p in held:
            if p.is_floor:
                continue
            series = book.prices.get(p.security_id)
            if not series:
                continue
            p0 = book.close(p.security_id, start)
            p1 = series[-1][1]
            if p0 and p1 and series[0][0] <= start + timedelta(days=7):
                num += p.value_usd * p1 / p0
                covered += p.value_usd
        cov = covered / total * 100
        if key == "1y":
            out["coverage_1y"] = cov
        if covered and cov >= min_coverage:
            out[f"perf_{key}"] = (num / covered - 1) * 100
    return out


def summarize(positions: list[Position]) -> dict:
    held = [p for p in positions if p.value_usd > 0]
    total = sum(p.value_usd for p in held)
    with_cost = [p for p in held if p.cost_usd > 0]
    cost = sum(p.cost_usd for p in with_cost)
    value_with_cost = sum(p.value_usd for p in with_cost)
    return {
        "total_value_usd": total,
        "total_cost_usd": cost,
        "unrealized_usd": value_with_cost - cost,
        "realized_usd": sum(p.realized_usd for p in positions),
        "perf_pct": (value_with_cost / cost - 1) * 100 if cost > 0 else None,
        "n_positions": len(held),
        "has_floor_values": any(p.is_floor for p in held),
    }
