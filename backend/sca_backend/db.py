"""Database helpers: connection pool, migrations, and seeding from the registry."""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from importlib import resources
from pathlib import Path
from typing import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

log = logging.getLogger(__name__)

_pool: ConnectionPool | None = None


def init_pool(url: str, min_size: int = 1, max_size: int = 10) -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(url, min_size=min_size, max_size=max_size,
                               kwargs={"row_factory": dict_row}, open=True)
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def connection() -> Iterator[psycopg.Connection]:
    assert _pool is not None, "call init_pool() first"
    with _pool.connection() as conn:
        yield conn


def migrate(url: str) -> list[str]:
    """Apply any migration files not yet applied, in name order. Safe to run every start-up."""
    applied_now = []
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(424242)")  # two services starting together won't race
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, "
                         "applied_at timestamptz NOT NULL DEFAULT now())")
            done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
            files = sorted(
                (p for p in resources.files("sca_backend.migrations").iterdir() if p.name.endswith(".sql")),
                key=lambda p: p.name,
            )
            for f in files:
                if f.name in done:
                    continue
                log.info("applying migration %s", f.name)
                with conn.transaction():
                    conn.execute(f.read_text(encoding="utf-8"))
                    conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
                applied_now.append(f.name)
        finally:
            conn.execute("SELECT pg_advisory_unlock(424242)")
    return applied_now


def seed(url: str, registry_path: Path) -> None:
    """Insert or update zones, gateways and sensors from shared/registry.json (idempotent)."""
    reg = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    with psycopg.connect(url) as conn, conn.transaction():
        for z in reg["zones"]:
            conn.execute(
                """INSERT INTO zones (zone_id, code, name, kind, outline, depot, subscribers, collectors)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (zone_id) DO UPDATE SET code = EXCLUDED.code, name = EXCLUDED.name,
                     kind = EXCLUDED.kind, outline = EXCLUDED.outline, depot = EXCLUDED.depot,
                     subscribers = EXCLUDED.subscribers, collectors = EXCLUDED.collectors""",
                (z["id"], z["code"], z["name"], z["kind"], json.dumps(z["outline"]), json.dumps(z["depot"]),
                 z["subscribers"], z["collectors"]),
            )
        for g in reg["gateways"]:
            conn.execute(
                """INSERT INTO gateways (gateway_id, zone_id, lat, lng) VALUES (%s, %s, %s, %s)
                   ON CONFLICT (gateway_id) DO UPDATE SET zone_id = EXCLUDED.zone_id,
                     lat = EXCLUDED.lat, lng = EXCLUDED.lng""",
                (g["id"], g["zoneId"], g["lat"], g["lng"]),
            )
        for s in reg["sensors"]:
            conn.execute(
                """INSERT INTO sensors (sensor_id, type, zone_id, gateway_id, place, lat, lng, battery)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (sensor_id) DO UPDATE SET type = EXCLUDED.type, zone_id = EXCLUDED.zone_id,
                     gateway_id = EXCLUDED.gateway_id, place = EXCLUDED.place,
                     lat = EXCLUDED.lat, lng = EXCLUDED.lng""",
                (s["id"], s["type"], s["zoneId"], s["gatewayId"], s["place"], s["lat"], s["lng"], s["battery"]),
            )
        seed_demo_users(conn)
    log.info("seeded %d zones, %d gateways, %d sensors", len(reg["zones"]), len(reg["gateways"]), len(reg["sensors"]))


# Fake staff accounts, the same ones the dashboard mock-up shows (frontend/src/stores/admin.ts).
# Role labels, not real names: the repository is public.
DEMO_USERS = [
    ("U-01", "AMA Officer 1", "ama1@demo.sca", "ama", None, "active", True),
    ("U-02", "AMA Officer 2", "ama2@demo.sca", "ama", None, "active", True),
    ("U-03", "NADMO Officer 1", "nadmo1@demo.sca", "nadmo", None, "active", True),
    ("U-04", "NADMO Officer 2", "nadmo2@demo.sca", "nadmo", None, "invited", False),
    ("U-05", "Team Makola 1", "makola1@demo.sca", "collector", "makola", "active", False),
    ("U-06", "Team Makola 2", "makola2@demo.sca", "collector", "makola", "active", False),
    ("U-07", "Team East Legon 1", "eastlegon1@demo.sca", "collector", "east-legon", "active", False),
    ("U-08", "Team East Legon 2", "eastlegon2@demo.sca", "collector", "east-legon", "suspended", False),
    ("U-09", "System Admin", "admin@demo.sca", "admin", None, "active", True),
]
DEMO_PASSWORD = "demo1234"  # local demo only; real staff sign in through Cognito


def seed_demo_users(conn: psycopg.Connection) -> None:
    if conn.execute("SELECT to_regclass('users')").fetchone()[0] is None:
        return  # schema older than migration 002
    if conn.execute("SELECT count(*) FROM users").fetchone()[0]:
        return  # never overwrite real changes (suspensions, invites)
    from .api.auth import hash_password

    pw = hash_password(DEMO_PASSWORD)
    for uid, name, email, role, zone, status, mfa in DEMO_USERS:
        conn.execute(
            """INSERT INTO users (user_id, name, email, role, zone_id, status, mfa, password_hash)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (uid, name, email, role, zone, status, mfa, pw if status == "active" else None),
        )


def seed_stress(url: str, n: int) -> None:
    """Register N load-test sensors (zone 'stress') so the ingest service accepts them."""
    with psycopg.connect(url) as conn, conn.transaction():
        conn.execute(
            """INSERT INTO zones (zone_id, code, name, kind, outline, depot)
               VALUES ('stress', 'ST', 'Load test', 'Test', '[]', '[0, 0]') ON CONFLICT DO NOTHING""")
        conn.execute("INSERT INTO gateways (gateway_id, zone_id) VALUES ('GW-ST-01', 'stress') ON CONFLICT DO NOTHING")
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO sensors (sensor_id, type, zone_id, gateway_id, place, lat, lng)
                   VALUES (%s, 'drain', 'stress', 'GW-ST-01', 'load test', 0, 0) ON CONFLICT DO NOTHING""",
                [(f"DL-ST-{i:04d}",) for i in range(1, n + 1)],
            )


def drop_stress(url: str) -> None:
    with psycopg.connect(url) as conn, conn.transaction():
        conn.execute("DELETE FROM latest_readings WHERE sensor_id LIKE 'DL-ST-%'")
        conn.execute("DELETE FROM readings WHERE sensor_id LIKE 'DL-ST-%'")
        conn.execute("DELETE FROM sensors WHERE zone_id = 'stress'")
        conn.execute("DELETE FROM gateways WHERE zone_id = 'stress'")
        conn.execute("DELETE FROM zones WHERE zone_id = 'stress'")
