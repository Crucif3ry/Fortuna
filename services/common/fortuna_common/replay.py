"""Rejeu des déclarations d'une personne : performance « théorique » contre performance « atteignable ».

Théorique  : chaque opération est exécutée au cours de clôture du jour où elle a eu lieu (`tx_date`), chaque photo
             de portefeuille (13F, HATVP…) prend effet à sa date d'arrêté (`as_of_date`).
Atteignable : la même opération n'est copiable qu'une fois publiée → exécutée au jour du dépôt légal (`filed_date`,
             15 à 45 jours plus tard pour le STOCK Act, ~45 jours après la fin du trimestre pour un 13F).

Le portefeuille est valorisé chaque jour (titres x cours x taux de change constant) et suivi en rendement pondéré dans
le temps (base 100) : les apports et retraits (achats, ventes) ne déforment pas la courbe, seule l'évolution des cours
des titres détenus compte. Avant la première opération exécutée, le copieur reste en liquidités (courbe plate).

Fonctions pures, sans base de données (testées dans services/market/tests).
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date


@dataclass
class Event:
    """Changement de détention exécuté à la clôture de `day`.

    kind = "delta"    : variation de `shares` (achat > 0, vente < 0) sur la clé `key` ;
           "set"      : la clé `key` détient désormais `shares` titres (Form 4 : `shares_after`) ;
           "snapshot" : photo complète de la source `key` : `book` = {security_id: titres}, absents soldés."""
    day: date
    kind: str
    key: str
    security_id: int | None = None
    shares: float = 0.0
    book: dict[int, float] = field(default_factory=dict)


def _apply(state: dict[tuple[int, str], float], e: Event) -> None:
    if e.kind == "snapshot":
        for k in [k for k in state if k[1] == e.key]:
            del state[k]
        for sid, sh in e.book.items():
            if sh > 0:
                state[(sid, e.key)] = sh
    elif e.security_id is not None:
        k = (e.security_id, e.key)
        new = e.shares if e.kind == "set" else state.get(k, 0.0) + e.shares
        if new > 1e-9:
            state[k] = new
        else:
            state.pop(k, None)  # vente de titres détenus avant la première déclaration : bornée à zéro


def aligned(axis: list[date], pts: list[tuple[date, float]]) -> list[float | None]:
    """Cours reporté (dernier cours connu à chaque date de l'axe, None avant le premier)."""
    ds = [d for d, _ in pts]
    out: list[float | None] = []
    for d in axis:
        i = bisect_right(ds, d) - 1
        out.append(pts[i][1] if i >= 0 else None)
    return out


def replay_index(axis: list[date], prices: dict[int, list[float | None]], events: list[Event],
                 cash_from: date | None = None) -> tuple[list[float | None], date | None]:
    """Indice base 100 (rendement pondéré dans le temps) du portefeuille issu des `events`, sur les dates `axis`.

    `prices[security_id]` : cours en USD aligné sur `axis` (voir `aligned`). Les opérations datées au plus tard du
    premier jour de l'axe forment le portefeuille de départ. Une ligne sans cours aux deux dates d'un pas est
    ignorée sur ce pas. Retourne (valeurs, premier jour où le portefeuille a une valeur cotée) ; valeurs = None tant
    que rien n'est détenu, puis 100 au premier jour investi. `cash_from` : la courbe démarre à 100 dès cette date même
    sans titre (copieur en liquidités en attendant la publication des opérations)."""
    if not axis:
        return [], None
    evs = sorted(events, key=lambda e: e.day)
    state: dict[tuple[int, str], float] = {}
    j = 0
    while j < len(evs) and evs[j].day <= axis[0]:
        _apply(state, evs[j])
        j += 1

    def held() -> dict[int, float]:
        out: dict[int, float] = {}
        for (sid, _), sh in state.items():
            out[sid] = out.get(sid, 0.0) + sh
        return out

    def value(h: dict[int, float], i: int) -> float:
        return sum(sh * prices[sid][i] for sid, sh in h.items() if prices.get(sid) and prices[sid][i] is not None)

    def invested(i: int) -> bool:
        return value(held(), i) > 0 or (cash_from is not None and axis[i] >= cash_from)

    nav: float | None = 100.0 if invested(0) else None
    started = axis[0] if nav is not None else None
    out: list[float | None] = [nav]
    for i in range(1, len(axis)):
        h = held()
        if nav is not None:
            v0 = v1 = 0.0
            for sid, sh in h.items():
                px = prices.get(sid)
                if px and px[i - 1] is not None and px[i] is not None:
                    v0 += sh * px[i - 1]
                    v1 += sh * px[i]
            if v0 > 0:
                nav *= v1 / v0
        while j < len(evs) and evs[j].day <= axis[i]:
            _apply(state, evs[j])
            j += 1
        if nav is None and invested(i):
            nav, started = 100.0, axis[i]
        out.append(None if nav is None else nav)
    return out, started


def total_return(values: list[float | None]) -> float | None:
    """Rendement en % entre le premier et le dernier point défini."""
    vals = [v for v in values if v is not None]
    return vals[-1] / vals[0] * 100 - 100 if len(vals) >= 2 and vals[0] else None
