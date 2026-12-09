from datetime import UTC, datetime

import psycopg
import pytest

TS = datetime(2026, 11, 24, 16, 0, tzinfo=UTC)


@pytest.fixture
def conn(db_url):
    with psycopg.connect(db_url, autocommit=True) as c:
        yield c


def test_seed_loaded(conn):
    assert conn.execute("SELECT count(*) FROM zones").fetchone()[0] == 2
    # 22 sensors from the frontend mock + one rain gauge per zone
    assert conn.execute("SELECT count(*) FROM sensors").fetchone()[0] == 24
    assert conn.execute("SELECT count(*) FROM sensor_state").fetchone()[0] == 24


def test_duplicate_reading_blocked_by_primary_key(conn):
    conn.execute("INSERT INTO readings (sensor_id, ts, value) VALUES ('DL-MK-02', %s, 89)", (TS,))
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute("INSERT INTO readings (sensor_id, ts, value) VALUES ('DL-MK-02', %s, 90)", (TS,))


def test_reading_for_unknown_sensor_rejected(conn):
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute("INSERT INTO readings (sensor_id, ts, value) VALUES ('DL-MK-99', %s, 1)", (TS,))


def test_audit_is_append_only(conn):
    conn.execute("INSERT INTO audit (subject, who, role, action) VALUES ('sug_1', 'U-01', 'ama', 'open')")
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE audit SET action = 'approve'")
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("DELETE FROM audit")
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("TRUNCATE audit")
    assert conn.execute("SELECT action FROM audit").fetchone()[0] == "open"


def test_report_refs_count_up(conn):
    refs = [
        conn.execute(
            "INSERT INTO reports (device_hash, kind, zone_id, place) VALUES ('h', 'drain', 'makola', 'x') RETURNING ref"
        ).fetchone()[0]
        for _ in range(2)
    ]
    assert refs == ["R-1001", "R-1002"]


def test_bad_values_rejected(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO readings (sensor_id, ts, battery) VALUES ('DL-MK-02', %s, 120)", (TS,))
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE users SET role = 'mayor' WHERE user_id = 'U-01'")


def test_sms_migration_matches_schema(db_url):
    """Old database + migration == new schema, for the alerts table."""
    from tests.conftest import DB_DIR

    cols = "SELECT column_name, data_type, column_default FROM information_schema.columns "
    cols += "WHERE table_name = 'alerts' ORDER BY column_name"
    with psycopg.connect(db_url, autocommit=True) as conn:
        want = conn.execute(cols).fetchall()
        conn.execute("DROP INDEX alerts_sms_waiting")
        conn.execute("ALTER TABLE alerts DROP COLUMN sms_state, DROP COLUMN sms_claimed_at")
        for _ in range(2):  # safe to run twice
            conn.execute((DB_DIR / "migrations" / "001_alert_sms.sql").read_text())
        assert conn.execute(cols).fetchall() == want
