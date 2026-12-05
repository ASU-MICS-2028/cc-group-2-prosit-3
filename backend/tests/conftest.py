"""Shared test fixtures.

Database tests use a separate, throw-away database (``TEST_DATABASE_URL``,
default ``postgresql://sca:sca@localhost:5432/sca_test``). Each test session
starts from an empty schema. If no database is reachable, those tests are
skipped and the pure-logic tests still run.
"""
from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest

from sca_backend.db import migrate, seed

TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql://sca:sca@localhost:5432/sca_test")
REGISTRY = Path(__file__).resolve().parents[2] / "shared" / "registry.json"


def _reachable() -> bool:
    try:
        psycopg.connect(TEST_DB, connect_timeout=2).close()
        return True
    except psycopg.OperationalError:
        return False


@pytest.fixture(scope="session")
def db_url() -> str:
    if not _reachable():
        pytest.skip("no test database")
    with psycopg.connect(TEST_DB, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    migrate(TEST_DB)
    seed(TEST_DB, REGISTRY)
    return TEST_DB


@pytest.fixture
def clean_db(db_url: str) -> str:
    """Empty the data tables (keep zones, gateways and sensors) before a test."""
    with psycopg.connect(db_url, autocommit=True) as conn:
        tables = [r[0] for r in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename NOT IN "
            "('zones', 'gateways', 'sensors', 'schema_migrations')")]
        if tables:
            conn.execute("SET session_replication_role = replica")  # lets tests empty the append-only audit log
            conn.execute(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE")
            conn.execute("SET session_replication_role = DEFAULT")
        conn.execute("UPDATE sensors SET last_seen_at = NULL, last_seq = NULL, battery = NULL, in_maintenance = false")
    seed(db_url, REGISTRY)  # restores the demo users
    return db_url
