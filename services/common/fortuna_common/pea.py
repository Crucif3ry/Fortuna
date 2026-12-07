"""Éligibilité au PEA (indicative) : action d'une société dont le siège est dans l'Union européenne ou l'Espace
économique européen. Aucune liste officielle gratuite n'existe : on se fonde sur le code pays de l'ISIN (à défaut, le
pays de cotation connu), hors ETF / fonds, avec des exceptions manuelles (pea_exceptions.yaml). L'interface affiche
« PEA* » et rappelle de vérifier auprès de son courtier."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml

EU_EEA = {"AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU",
          "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE", "IS", "LI", "NO"}
FUND_RE = re.compile(r"\b(etf|ucits|fund|fonds|sicav|tracker|index)\b", re.I)


@lru_cache
def _exceptions() -> tuple[frozenset[str], frozenset[str]]:
    data = yaml.safe_load(Path(__file__).with_name("pea_exceptions.yaml").read_text()) or {}
    return frozenset(x.upper() for x in data.get("include") or []), frozenset(x.upper() for x in data.get("exclude") or [])


def pea_eligible(isin: str | None, country: str | None = None, name: str | None = None) -> bool:
    include, exclude = _exceptions()
    code = (isin or "").strip().upper()
    if code in include:
        return True
    if code in exclude or (name and FUND_RE.search(name)):
        return False
    if len(code) == 12:
        return code[:2] in EU_EEA
    return (country or "").upper() in EU_EEA
