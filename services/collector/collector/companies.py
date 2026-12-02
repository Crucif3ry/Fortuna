"""Rapprochement nom de société déclaré -> titre coté (sources sans ticker : HATVP, AMF)."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml

from fortuna_common.store import SecurityIn
from fortuna_common.text import normalize_name

PATH = Path(__file__).with_name("companies_eu.yaml")
CURRENCY = {"FR": "EUR", "IT": "EUR", "US": "USD", "CA": "CAD", "GB": "GBP", "DE": "EUR", "ES": "EUR"}
# formes juridiques ignorées lors du rapprochement
# formes non cotées : parts sociales mutualistes, sociétés civiles, fonds, enveloppes fiscales
NOT_LISTED = re.compile(r"\b(caisse|parts? sociales?|mutuel\w*|sci|scpi|sarl|sasu|eurl|snc|scea|gaec|selarl|fcp|fip|fcpi|"
                        r"sicav|opcvm|pea|assurance vie|livret|cooperative)\b")
LEGAL = re.compile(r"\b(sa|sas|se|spa|s p a|inc|corp|plc|nv|n v|ag|kgaa|group|groupe|ord|actions?|titres?|shares?|ordinary|limited|ltd|holdings?)\b")


@lru_cache
def _companies() -> list[tuple[str, dict]]:
    out = []
    for c in yaml.safe_load(PATH.read_text()):
        for a in c["alias"]:
            out.append((normalize_name(a), c))
    # alias les plus longs d'abord : "total energies" avant "total"
    return sorted(out, key=lambda x: -len(x[0]))


def match_company(declared: str) -> SecurityIn | None:
    """'TOTALENERGIES SE' -> TTE (FR). Alias courts (axa, eni, total…) : uniquement en tête de nom,
    pour éviter les faux positifs du type « SCI des Orangers »."""
    n = normalize_name(declared)
    if NOT_LISTED.search(n):
        return None
    stripped = re.sub(r"\s+", " ", LEGAL.sub(" ", n)).strip()
    for alias, c in _companies():
        at_start = n == alias or stripped == alias or n.startswith(alias + " ")
        anywhere = len(alias) > 5 and re.search(rf"(^|\s){re.escape(alias)}($|\s)", n)
        if at_start or anywhere:
            return SecurityIn(name=c["name"], ticker=c["ticker"], country=c["country"],
                              currency=CURRENCY[c["country"]], sector=c["sector"])
    return None
