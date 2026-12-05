"""Test database.

Each test that asks for `db_url` gets a fresh database with the schema and seed
data loaded. By default a throwaway PostgreSQL server is started from the local
`initdb`/`pg_ctl` (no Docker needed). To use an existing server instead, e.g. the
TimescaleDB container, set SCA_TEST_ADMIN_URL to a superuser connection URL.
"""

import itertools
import os
import shutil
import socket
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

DB_DIR = Path(__file__).resolve().parent.parent / "db"
TEMPLATE = "sca_template"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def pg_admin_url(tmp_path_factory):
    if url := os.environ.get("SCA_TEST_ADMIN_URL"):
        yield url
        return
    if not shutil.which("initdb"):
        pytest.skip("no PostgreSQL found: install it or set SCA_TEST_ADMIN_URL")

    root = tmp_path_factory.mktemp("pg")
    data = root / "data"
    # Unix socket paths are limited to ~100 bytes, so keep this one short.
    sock = Path(tempfile.mkdtemp(prefix="scapg", dir="/tmp"))
    port = _free_port()
    subprocess.run(
        ["initdb", "-D", str(data), "-U", "postgres", "--auth=trust", "--no-sync", "-E", "UTF8"],
        check=True,
        capture_output=True,
    )
    opts = f"-p {port} -k {sock} -c listen_addresses='' -c fsync=off -c timezone=UTC"
    subprocess.run(
        ["pg_ctl", "-D", str(data), "-o", opts, "-l", str(root / "log"), "-w", "start"],
        check=True,
        capture_output=True,
    )
    try:
        yield f"postgresql://postgres@/postgres?host={sock}&port={port}"
    finally:
        subprocess.run(["pg_ctl", "-D", str(data), "-m", "immediate", "stop"], capture_output=True)
        shutil.rmtree(sock, ignore_errors=True)


def _with_db(admin_url: str, name: str) -> str:
    """The admin URL with its database name swapped."""
    base, _, query = admin_url.partition("?")
    base = base.rsplit("/", 1)[0] + "/" + name
    return f"{base}?{query}" if query else base


@pytest.fixture(scope="session")
def template_url(pg_admin_url):
    with psycopg.connect(pg_admin_url, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEMPLATE}")
        conn.execute(f"CREATE DATABASE {TEMPLATE}")
    url = _with_db(pg_admin_url, TEMPLATE)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute((DB_DIR / "schema.sql").read_text())
        conn.execute((DB_DIR / "seed.sql").read_text())
    return url


_counter = itertools.count()


@pytest.fixture
def db_url(pg_admin_url, template_url):
    name = f"sca_test_{os.getpid()}_{next(_counter)}"
    with psycopg.connect(pg_admin_url, autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {name} TEMPLATE {TEMPLATE}")
    yield _with_db(pg_admin_url, name)
    with psycopg.connect(pg_admin_url, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE {name} WITH (FORCE)")


# ------------------------------------------------------------------ demo data

DEMO_TEMPLATE = "sca_demo_template"
# "Now" in API tests: 16:00 on the demo storm day, an hour after peak rain.
DEMO_NOW = datetime(2026, 11, 24, 16, 0, tzinfo=UTC)


@pytest.fixture(scope="session")
def demo_template(pg_admin_url, template_url):
    from sca_core.demo import messages
    from sca_core.store import ingest_batch

    with psycopg.connect(pg_admin_url, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {DEMO_TEMPLATE}")
        conn.execute(f"CREATE DATABASE {DEMO_TEMPLATE} TEMPLATE {TEMPLATE}")
    url = _with_db(pg_admin_url, DEMO_TEMPLATE)
    start = DEMO_NOW.replace(hour=0)
    with psycopg.connect(url) as conn:
        r = ingest_batch(conn, list(messages(start, DEMO_NOW)), received_at=DEMO_NOW)
        assert not r.rejected
    return DEMO_TEMPLATE


@pytest.fixture
def demo_db_url(pg_admin_url, demo_template):
    name = f"sca_demo_{os.getpid()}_{next(_counter)}"
    with psycopg.connect(pg_admin_url, autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {name} TEMPLATE {demo_template}")
    yield _with_db(pg_admin_url, name)
    with psycopg.connect(pg_admin_url, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture
def api(demo_db_url):
    """A test client for the API in dev-login mode, with "now" fixed at DEMO_NOW."""
    from fastapi.testclient import TestClient

    from sca_api.app import create_app
    from sca_api.settings import Settings

    app = create_app(Settings(database_url=demo_db_url, auth_mode="dev", clock=lambda: DEMO_NOW))
    with TestClient(app) as client:
        yield client
    app.state.pool.close()


def as_user(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer dev:{user_id}"}


AMA, NADMO, MK_COLLECTOR, EL_COLLECTOR, SUSPENDED, ADMIN = "U-01", "U-03", "U-05", "U-07", "U-08", "U-09"
CITIZEN = {"X-Device-Id": "3f9c2a7e-demo-device-0001"}
