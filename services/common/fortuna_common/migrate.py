"""Applique les fichiers SQL de db/migrations dans l'ordre (idempotent).

Usage : python -m fortuna_common.migrate [dossier]
"""
import logging
import os
import sys
import time
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from .db import get_engine
from .logs import setup_logging

log = logging.getLogger("migrate")


def wait_for_db(timeout: int = 60) -> None:
    deadline = time.time() + timeout
    while True:
        try:
            with get_engine().connect() as c:
                c.execute(text("SELECT 1"))
            return
        except OperationalError:
            if time.time() > deadline:
                raise
            log.info("Postgres pas encore prêt, nouvelle tentative…")
            time.sleep(2)


def migrate(folder: Path) -> list[str]:
    wait_for_db()
    applied: list[str] = []
    with get_engine().begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(424242)"))
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT now())"
        ))
        done = {r[0] for r in conn.execute(text("SELECT name FROM schema_migrations"))}
        for f in sorted(folder.glob("*.sql")):
            if f.name in done:
                continue
            log.info("Migration %s", f.name)
            conn.exec_driver_sql(f.read_text())
            conn.execute(text("INSERT INTO schema_migrations(name) VALUES (:n)"), {"n": f.name})
            applied.append(f.name)
    return applied


if __name__ == "__main__":
    setup_logging()
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("MIGRATIONS_DIR", "/migrations"))
    names = migrate(folder)
    log.info("Migrations appliquées : %s", names or "aucune (à jour)")
