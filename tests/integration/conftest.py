"""Tests d'intégration : base Postgres dédiée `fortuna_test` (créée si besoin).

Prérequis : un Postgres accessible (ex. `docker compose up -d postgres`) ; TEST_DATABASE_ADMIN_URL permet de
changer l'instance (défaut : postgresql+psycopg://fortuna:fortuna@localhost:5432/postgres).
"""
import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

ADMIN = os.environ.get("TEST_DATABASE_ADMIN_URL", "postgresql+psycopg://fortuna:fortuna@localhost:5432/postgres")
TEST_DB = "fortuna_test"
os.environ["DATABASE_URL"] = ADMIN.rsplit("/", 1)[0] + f"/{TEST_DB}"
os.environ.setdefault("JWT_SECRET", "x" * 40)


@pytest.fixture(scope="session", autouse=True)
def database():
    try:
        admin = create_engine(ADMIN, isolation_level="AUTOCOMMIT")
        with admin.connect() as c:
            c.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
            c.execute(text(f"CREATE DATABASE {TEST_DB}"))
    except OperationalError as e:
        pytest.skip(f"Postgres indisponible : {e}")
    from pathlib import Path

    from fortuna_common.migrate import migrate

    migrate(Path(__file__).resolve().parents[2] / "db" / "migrations")
    yield
