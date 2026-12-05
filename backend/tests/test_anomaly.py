from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from psycopg.rows import dict_row

from sca_core.anomaly import check_all, days_until_low, spike, stuck
from sca_core.engine import evaluate
from tests.conftest import AMA, DEMO_NOW, as_user

T = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


def pts(values, every=10):
    return [(T + timedelta(minutes=every * i), v) for i, v in enumerate(values)]


def test_stuck():
    assert stuck(pts([40] * 14))  # 130 minutes of the same value
    assert not stuck(pts([40] * 6))  # only 50 minutes
    assert not stuck(pts([40] * 13 + [41]))


def test_spike():
    assert spike([20, 21, 90, 22, 21], "drain") == 2
    assert spike([20, 40, 60, 80, 90], "drain") is None  # a real rise is not a spike
    assert spike([20, 90, 91, 92], "drain") is None
    assert spike([1, 2, 3], "rain") is None


def test_battery_forecast():
    week = [(T + timedelta(days=d), 50 - 5 * d) for d in range(5)]  # 5% a day, now at 30%
    assert days_until_low(week) == pytest.approx(2.0)
    assert days_until_low([(T, 80), (T + timedelta(days=1), 80)]) is None
    assert days_until_low([(T, 15), (T + timedelta(days=1), 10)]) == 0.0


@pytest.fixture
def conn(demo_db_url):
    with psycopg.connect(demo_db_url, row_factory=dict_row) as c:
        yield c


def test_demo_storm_day_has_no_false_alarms(conn):
    assert check_all(conn, DEMO_NOW) == {}


def lone_high_drain_on_a_dry_day(conn):
    # Dry: rain gauge reads 0. Only DL-EL-01 says act now.
    conn.execute("UPDATE sensor_state SET last_value = 0 WHERE sensor_id = 'RG-EL-01'")
    conn.execute("UPDATE sensor_state SET last_value = 20 WHERE sensor_id LIKE 'DL-EL-%%'")
    conn.execute("UPDATE sensor_state SET last_value = 92 WHERE sensor_id = 'DL-EL-01'")


def test_lone_drain_disagrees_and_alert_is_softened(conn, api):
    lone_high_drain_on_a_dry_day(conn)
    flags = check_all(conn, DEMO_NOW)
    assert [f["code"] for f in flags["DL-EL-01"]] == ["disagrees"]
    evaluate(conn, DEMO_NOW)
    s = conn.execute("SELECT * FROM suggestions WHERE zone_id = 'east-legon' AND kind = 'flood'").fetchone()
    assert s["severity"] == "watch"
    assert "check DL-EL-01: it may be faulty" in s["evidence"]
    conn.commit()
    sensors = api.get("/api/v1/sensors?zone=east-legon&type=drain", headers=as_user(AMA)).json()
    assert sensors[0]["flags"][0]["code"] == "disagrees"


def test_stuck_sensor_found_in_database(conn):
    conn.execute(
        "UPDATE readings SET value = 33 WHERE sensor_id = 'AQ-MK-01' AND ts > %s", (DEMO_NOW - timedelta(hours=3),)
    )
    flags = check_all(conn, DEMO_NOW)
    assert [f["code"] for f in flags["AQ-MK-01"]] == ["stuck"]
