"""Registre des investisseurs / dirigeants suivis (les politiciens sont découverts automatiquement)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from fortuna_common.store import PersonIn
from fortuna_common.text import slugify

DEFAULT_PATH = Path(__file__).with_name("registry.yaml")


@dataclass
class RegistryEntry:
    name: str
    country: str
    category: str
    role: str | None = None
    organization: str | None = None
    sources: dict[str, dict] = field(default_factory=dict)
    entity: bool = False  # fonds / institution : pas de photo de personne


@lru_cache
def load_registry(path: str | None = None) -> list[RegistryEntry]:
    p = Path(path or os.environ.get("REGISTRY_PATH", DEFAULT_PATH))
    data = yaml.safe_load(p.read_text()) or []
    out = []
    for d in data:
        srcs = {k: (v or {}) for k, v in (d.get("sources") or {}).items()}
        out.append(RegistryEntry(d["name"], d["country"], d["category"], d.get("role"), d.get("organization"), srcs,
                                 bool(d.get("entity"))))
    return out


def person_for(e: RegistryEntry) -> PersonIn:
    return PersonIn(source="registry", external_id=slugify(e.name), full_name=e.name, category=e.category,
                    country=e.country, role=e.role, organization=e.organization, is_entity=e.entity)
