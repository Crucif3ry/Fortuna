"""Simulateur « Copy-Portfolio » : capital virtuel → ordres en actions entières.

Fonction pure (sans base) : à partir de pondérations cibles et des derniers cours (dans la devise de l'utilisateur),
calcule le nombre d'actions entières à détenir, les ordres à passer depuis la détention actuelle (rééquilibrage) et le
reliquat en liquidités. Aucun état n'est conservé côté serveur. Simulation pédagogique, pas un conseil en
investissement : les cours sont ceux du dernier passage du service market, frais et fiscalité non compris.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class Target:
    symbol: str          # symbole de marché (Yahoo : AAPL, MC.PA…)
    name: str
    weight: float        # pondération brute (renormalisée)
    price: float | None  # dernier cours, dans la devise de l'utilisateur


def allocate(targets: list[Target], capital: float, holdings: dict[str, float] | None = None,
             held_prices: dict[str, float] | None = None, max_lines: int = 20) -> dict:
    """Répartit `capital` + valeur des `holdings` (symbole → titres détenus) selon les `targets`.

    * seules les `max_lines` plus grosses lignes cotées sont gardées, pondérations renormalisées ;
    * une ligne dont la cible ne paie pas une demi-action est écartée (`too_expensive`), poids réparti sur les autres ;
    * actions entières : arrondi inférieur, puis le reliquat achète une action de plus aux lignes les plus en retard
      sur leur cible (chaque ligne au plus une fois, sans dépasser le reliquat) ;
    * détention hors cible : vendue en totalité (cours dans `held_prices`, sinon ignorée et signalée).
    Retourne les lignes (cible, détenu, ordre) et les totaux, dans la devise des cours."""
    holdings = {k: v for k, v in (holdings or {}).items() if v and v > 0}
    held_prices = held_prices or {}
    priced = sorted((t for t in targets if t.price and t.price > 0 and t.weight > 0), key=lambda t: -t.weight)
    skipped_unpriced = [t.symbol for t in targets if not (t.price and t.price > 0) and t.weight > 0]
    lines = priced[:max(1, max_lines)]
    wsum = sum(t.weight for t in lines) or 1.0
    price = {t.symbol: float(t.price) for t in lines}
    others = {k: v for k, v in holdings.items() if k not in price}
    unknown = [k for k in others if not held_prices.get(k)]
    held_value = sum(sh * price[k] for k, sh in holdings.items() if k in price) + \
        sum(sh * held_prices[k] for k, sh in others.items() if held_prices.get(k))
    total = max(capital, 0.0) + held_value

    # ligne dont la cible ne paie pas une demi-action : écartée, son poids est réparti sur les autres
    kept = list(lines)
    while True:
        ksum = sum(t.weight for t in kept) or 1.0
        drop = [t for t in kept if total * t.weight / ksum < price[t.symbol] / 2]
        if not drop or len(drop) == len(kept):
            break
        kept = [t for t in kept if t not in drop]
    ksum = sum(t.weight for t in kept) or 1.0
    goal = {t.symbol: total * t.weight / ksum if t in kept else 0.0 for t in lines}
    shares = {k: math.floor(goal[k] / price[k] + 1e-9) for k in goal}
    cash = total - sum(shares[k] * price[k] for k in shares)
    # reliquat : une action de plus aux lignes les plus en retard sur leur cible, si elle reste abordable
    for k in sorted(goal, key=lambda k: -(goal[k] - shares[k] * price[k])):
        if price[k] <= cash + 1e-9 and goal[k] - shares[k] * price[k] > 0:
            shares[k] += 1
            cash -= price[k]

    out = []
    for t in lines:
        k = t.symbol
        cur = holdings.get(k, 0.0)
        delta = shares[k] - cur
        out.append({"symbol": k, "name": t.name, "price": price[k], "target_weight": t.weight / wsum * 100,
                    "shares": shares[k], "value": shares[k] * price[k],
                    "weight": shares[k] * price[k] / total * 100 if total else 0.0,
                    "held": cur, "order": "BUY" if delta > 1e-9 else "SELL" if delta < -1e-9 else None,
                    "order_shares": abs(delta), "order_amount": abs(delta) * price[k]})
    for k, sh in others.items():
        px = held_prices.get(k)
        if px:
            out.append({"symbol": k, "name": k, "price": px, "target_weight": 0.0, "shares": 0, "value": 0.0,
                        "weight": 0.0, "held": sh, "order": "SELL", "order_shares": sh, "order_amount": sh * px})
    buys = sum(r["order_amount"] for r in out if r["order"] == "BUY")
    sells = sum(r["order_amount"] for r in out if r["order"] == "SELL")
    return {"lines": out, "total": total, "invested": total - cash, "cash_left": cash, "buy_amount": buys,
            "sell_amount": sells, "n_lines": sum(1 for r in out if r["shares"]),
            "too_expensive": [r["symbol"] for r in out if r["target_weight"] and not r["shares"]],
            "unpriced": skipped_unpriced, "unknown_holdings": unknown}


def orders_text(lines: list[dict]) -> str:
    """Ordres prêts à copier : « ACHAT 12 AAPL » une ligne par ordre (ventes d'abord, elles financent les achats)."""
    rows = sorted((r for r in lines if r["order"]), key=lambda r: (r["order"] != "SELL", -r["order_amount"]))
    return "\n".join(f"{r['order']} {r['order_shares']:g} {r['symbol']}" for r in rows)
