"""Appartenance indicative au CAC 40 / SBF 120 d'après la raison sociale d'un émetteur (radar AMF).

La composition vit dans `fr_indices.yaml` (à tenir à jour) ; le rapprochement compare des débuts de raison sociale
en mots entiers, sans accents ni ponctuation, alias le plus long d'abord (« SES IMAGOTAG » avant « SES SA »).
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import yaml

INDICES = ("cac40", "sbf120")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9]+", " ", s)).strip()


@lru_cache(maxsize=1)
def _aliases() -> list[tuple[str, str, str]]:
    """(alias normalisé, libellé, indice) triés du plus long au plus court."""
    data = yaml.safe_load((Path(__file__).with_name("fr_indices.yaml")).read_text(encoding="utf-8")) or {}
    out = [(norm(a), label, idx) for idx in INDICES for label, aliases in (data.get(idx) or {}).items() for a in aliases]
    return sorted(out, key=lambda x: -len(x[0]))


def classify(issuer: str | None) -> tuple[str, str] | None:
    """Raison sociale → (libellé, "cac40" | "sbf120"), ou None hors SBF 120."""
    n = norm(issuer or "")
    if not n:
        return None
    for alias, label, idx in _aliases():
        if n == alias or n.startswith(alias + " "):
            return label, idx
    return None


def in_index(issuer: str | None, index: str = "sbf120") -> bool:
    """CAC 40 ⊂ SBF 120 : index="sbf120" accepte aussi les valeurs du CAC 40."""
    c = classify(issuer)
    return bool(c) and (index == "sbf120" or c[1] == index)


def members(index: str = "sbf120") -> list[str]:
    seen = {label for _, label, idx in _aliases() if index == "sbf120" or idx == index}
    return sorted(seen)
