"""Score de convergence : plusieurs signaux d'achat indépendants sur un même titre dans une fenêtre de 30 jours.

Exemple : un élu américain achète NVDA, puis le PDG de NVIDIA achète ses propres actions au marché libre
dans le même mois -> score élevé (conviction partagée par des acteurs qui n'ont rien à voir entre eux).

Signaux (achats au marché libre seulement, `transactions.open_market`, date de l'opération) :
  * élu (STOCK Act, OGE…)                                      : +2 par élu distinct
  * dirigeant de l'entreprise (Form 4, BaFin, CNMV, AMF)        : +3 par dirigeant distinct
  * autre initié (proche d'un dirigeant, société de portefeuille) : +1 par initié distinct
  * fonds 13F : nouvelle ligne ou renforcement publié (date de dépôt) : +1 par fonds distinct
  * bonus si au moins deux familles différentes achètent       : +2
Toute vente nette au marché dans la fenêtre (ventes > achats, en USD) annule le score.
Pondérations ajustables : CONVERGENCE_WEIGHTS='{"politician": 2, "insider": 3, "other_insider": 1, "fund": 1,
"bonus": 2}', fenêtre CONVERGENCE_WINDOW_DAYS (30).
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import text

from fortuna_common.db import fetch_all, transaction

log = logging.getLogger("market.convergence")

DEFAULT_WEIGHTS = {"politician": 2, "insider": 3, "other_insider": 1, "fund": 1, "bonus": 2}
FAMILIES = ("politician", "insider", "other_insider", "fund")
INSIDER_SOURCES = ("sec_form4", "de_bafin", "es_cnmv", "fr_amf")
# proches (« personne étroitement liée ») : rôle traduit par les collecteurs BaFin / CNMV / AMF
CLOSE_ASSOCIATE = ("étroitement liée", "closely associated", "in enger beziehung", "estrechamente vinculada")


def weights() -> dict[str, float]:
    try:
        custom = json.loads(os.environ.get("CONVERGENCE_WEIGHTS", "") or "{}")
    except ValueError:
        log.warning("CONVERGENCE_WEIGHTS illisible : pondérations par défaut")
        custom = {}
    return {**DEFAULT_WEIGHTS, **{k: float(v) for k, v in custom.items() if k in DEFAULT_WEIGHTS}}


def window_days() -> int:
    return int(os.environ.get("CONVERGENCE_WINDOW_DAYS", "30"))


@dataclass
class Signal:
    security_id: int
    person_id: int
    family: str          # politician | insider | other_insider | fund
    side: str            # BUY | SELL
    day: date
    amount_usd: float = 0.0
    name: str = ""


@dataclass
class Score:
    security_id: int
    score: float = 0.0
    counts: dict[str, int] = field(default_factory=lambda: {f: 0 for f in FAMILIES})
    buy_usd: float = 0.0
    sell_usd: float = 0.0
    first_day: date | None = None
    last_day: date | None = None
    buyers: list[str] = field(default_factory=list)
    cancelled: bool = False


def family_of(category: str, source: str, role: str | None, is_entity: bool) -> str | None:
    """Famille d'un acheteur : élu, dirigeant de l'émetteur, autre initié. Les investisseurs passent par les 13F."""
    if category == "politician":
        return "politician"
    if source in INSIDER_SOURCES:
        r = (role or "").lower()
        return "other_insider" if is_entity or any(k in r for k in CLOSE_ASSOCIATE) else "insider"
    return None


def score_signals(signals: list[Signal], w: dict[str, float] | None = None) -> dict[int, Score]:
    """Fonction pure : agrège les signaux (déjà limités à la fenêtre) par titre."""
    w = w or DEFAULT_WEIGHTS
    out: dict[int, Score] = {}
    seen: dict[int, dict[str, set[int]]] = {}
    for s in signals:
        sc = out.setdefault(s.security_id, Score(s.security_id))
        if s.side == "SELL":
            sc.sell_usd += s.amount_usd
            continue
        sc.buy_usd += s.amount_usd
        persons = seen.setdefault(s.security_id, {f: set() for f in FAMILIES})[s.family]
        if s.person_id not in persons:
            persons.add(s.person_id)
            sc.counts[s.family] += 1
            if s.name and len(sc.buyers) < 8:
                sc.buyers.append(s.name)
        sc.first_day = min(sc.first_day or s.day, s.day)
        sc.last_day = max(sc.last_day or s.day, s.day)
    for sc in out.values():
        families = sum(1 for f in FAMILIES if sc.counts[f])
        raw = sum(w[f] * sc.counts[f] for f in FAMILIES) + (w["bonus"] if families >= 2 else 0)
        sc.cancelled = sc.sell_usd > sc.buy_usd
        sc.score = 0.0 if sc.cancelled else raw
    return out


def level(score: float | None) -> str | None:
    """Libellé du score : forte (>= 7 : élu + dirigeant de l'émetteur), moyenne (>= 5), faible (>= 3)."""
    if not score:
        return None
    return "high" if score >= 7 else "medium" if score >= 5 else "low" if score >= 3 else None


# montant en USD : montant déclaré, sinon quantité x prix, sinon quantité x dernier cours ; dernier taux de change
_USD = """COALESCE(t.amount, t.shares * t.price,
                   t.shares * (SELECT pr.close FROM prices pr WHERE pr.security_id = t.security_id
                               AND pr.date <= t.tx_date ORDER BY pr.date DESC LIMIT 1), 0)
          * COALESCE(CASE WHEN t.currency = 'USD' THEN 1 END,
                     (SELECT f.rate_usd FROM fx_rates f WHERE f.currency = t.currency ORDER BY f.date DESC LIMIT 1), 1)"""


def load_signals(c, start: date, end: date) -> list[Signal]:
    rows = fetch_all(c, f"""
        SELECT t.security_id, t.person_id, t.tx_type, t.tx_date, t.source, p.category, p.role, p.is_entity,
               p.full_name, ({_USD})::float AS usd
        FROM transactions t JOIN persons p ON p.id = t.person_id
        WHERE t.open_market AND t.security_id IS NOT NULL AND t.tx_date BETWEEN :s AND :e""", s=start, e=end)
    out = []
    for r in rows:
        fam = family_of(r["category"], r["source"], r["role"], r["is_entity"])
        if fam is None and r["tx_type"] == "BUY":
            continue  # investisseur hors 13F : pas une famille de signal
        out.append(Signal(r["security_id"], r["person_id"], fam or "other", r["tx_type"], r["tx_date"], r["usd"] or 0.0,
                          r["full_name"]))
    # 13F : lignes nouvelles ou renforcées dans un dépôt publié pendant la fenêtre (comparé au dépôt précédent)
    funds = fetch_all(c, """
        WITH snap AS (
            SELECT person_id, as_of_date, max(filed_date) AS filed,
                   lag(as_of_date) OVER (PARTITION BY person_id ORDER BY as_of_date) AS prev
            FROM holdings WHERE source = 'sec_13f' GROUP BY person_id, as_of_date)
        SELECT h.person_id, h.security_id, s.filed, p.full_name,
               sum(h.shares)::float AS shares, sum(h.value)::float AS value,
               (SELECT sum(h2.shares) FROM holdings h2 WHERE h2.person_id = h.person_id AND h2.source = 'sec_13f'
                AND h2.as_of_date = s.prev AND h2.security_id = h.security_id)::float AS prev_shares
        FROM holdings h JOIN snap s ON s.person_id = h.person_id AND s.as_of_date = h.as_of_date
        JOIN persons p ON p.id = h.person_id
        WHERE h.source = 'sec_13f' AND h.security_id IS NOT NULL AND s.filed BETWEEN :s AND :e
        GROUP BY h.person_id, h.security_id, s.filed, s.prev, p.full_name""", s=start, e=end)
    for f in funds:
        prev = f["prev_shares"] or 0.0
        if (f["shares"] or 0) > prev * 1.0001:
            added = (f["shares"] - prev) / f["shares"] * (f["value"] or 0) if f["shares"] else 0.0
            out.append(Signal(f["security_id"], f["person_id"], "fund", "BUY", f["filed"], added, f["full_name"]))
    return out


def refresh_scores(today: date | None = None) -> int:
    """Recalcule la table convergence_scores (titres avec au moins un achat dans la fenêtre)."""
    today = today or date.today()
    start = today - timedelta(days=window_days())
    with transaction() as c:
        scores = score_signals(load_signals(c, start, today), weights())
        c.execute(text("DELETE FROM convergence_scores"))
        rows = [{"s": sc.security_id, "score": sc.score, "np": sc.counts["politician"], "ni": sc.counts["insider"],
                 "no": sc.counts["other_insider"], "nf": sc.counts["fund"], "b": sc.buy_usd, "v": sc.sell_usd,
                 "fd": sc.first_day, "ld": sc.last_day, "buyers": sc.buyers, "c": sc.cancelled, "ws": start, "we": today}
                for sc in scores.values() if sc.first_day]
        if rows:
            c.execute(text("""
                INSERT INTO convergence_scores (security_id, score, n_politicians, n_insiders, n_other_insiders, n_funds,
                    buy_usd, sell_usd, first_buy, last_buy, buyers, cancelled, window_start, window_end)
                VALUES (:s, :score, :np, :ni, :no, :nf, :b, :v, :fd, :ld, :buyers, :c, :ws, :we)"""), rows)
    log.info("Convergence : %d titres notés (%d avec un score >= 5)", len(rows),
             sum(1 for r in rows if r["score"] >= 5))
    return len(rows)
