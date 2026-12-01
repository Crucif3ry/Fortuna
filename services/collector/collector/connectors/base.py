from __future__ import annotations

import logging
import os
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import text

from fortuna_common.db import transaction
from fortuna_common.http import RateLimitedClient


class Connector:
    """Une source officielle. `run()` télécharge, parse et insère ; renvoie le nombre de lignes ajoutées."""

    name: str = "base"
    description: str = ""

    def __init__(self, http: RateLimitedClient | None = None):
        self.http = http or RateLimitedClient()
        self.log = logging.getLogger(f"collector.{self.name}")

    def run(self) -> int:
        raise NotImplementedError

    # -- helpers de config -------------------------------------------------
    @staticmethod
    def env(name: str, default: str) -> str:
        return os.environ.get(name) or default

    @staticmethod
    def env_int(name: str, default: int) -> int:
        try:
            return int(os.environ.get(name) or default)
        except ValueError:
            return default

    def execute(self) -> int:
        """Exécute run() en journalisant dans ingest_runs."""
        with transaction() as c:
            run_id = c.execute(text("INSERT INTO ingest_runs (source) VALUES (:s) RETURNING id"),
                               {"s": self.name}).scalar_one()
        try:
            n = self.run()
        except Exception as e:  # noqa: BLE001
            self.log.exception("Échec de la collecte %s", self.name)
            with transaction() as c:
                c.execute(text("UPDATE ingest_runs SET finished_at=now(), status='error', message=:m WHERE id=:id"),
                          {"m": str(e)[:1000], "id": run_id})
            raise
        with transaction() as c:
            c.execute(text("UPDATE ingest_runs SET finished_at=now(), status='ok', inserted=:n WHERE id=:id"),
                      {"n": n, "id": run_id})
        self.log.info("%s : %d nouvelles lignes", self.name, n)
        return n


def to_decimal(v: str | None) -> Decimal | None:
    if v is None:
        return None
    s = str(v).strip().replace(",", "").replace("$", "").replace(" ", "").replace(" ", "")
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def parse_date(v: str | None) -> date | None:
    if not v:
        return None
    v = v.strip()[:10]
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%m-%d-%Y", "%Y%m%d"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    return None
