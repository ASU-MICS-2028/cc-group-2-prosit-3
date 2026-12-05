from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from psycopg.rows import dict_row

from sca_core.store import ingest_batch

# Received after every test reading was taken (readings are 16:00-16:15).
RECEIVED = datetime(2026, 11, 24, 17, 0, 5, tzinfo=UTC)
T0 = datetime(2026, 11, 24, 16, 0, tzinfo=UTC)
TOPIC = "sca/v1/makola/drain/DL-MK-02/reading"


def reading(seq, minutes=0, value=50.0, **overrides):
    msg = {
        "v": 1,
        "sensorId": "DL-MK-02",
        "type": "drain",
        "zoneId": "makola",
        "ts": (T0 + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z"),
        "value": value,
        "unit": "percent",
        "battery": 69,
        "seq": seq,
        "gatewayId": "GW-MK-01",
        "buffered": False,
        "simulated": True,
    }
    msg.update(overrides)
    return (TOPIC, msg)


@pytest.fixture
def conn(db_url):
    with psycopg.connect(db_url, row_factory=dict_row) as c:
        yield c


def state(conn, sensor_id="DL-MK-02"):
    return conn.execute("SELECT * FROM sensor_state WHERE sensor_id = %s", (sensor_id,)).fetchone()


def count(conn):
    return conn.execute("SELECT count(*) AS n FROM readings").fetchone()["n"]


def test_stores_readings_and_updates_state(conn):
    result = ingest_batch(conn, [reading(1, 0, 40), reading(2, 1, 45)], received_at=RECEIVED)
    assert (result.stored, result.duplicates, result.missing, result.rejected) == (2, 0, 0, [])
    assert count(conn) == 2
    s = state(conn)
    assert s["last_seq"] == 2 and s["last_value"] == 45 and s["last_ts"] == T0 + timedelta(minutes=1)
    assert s["last_seen_at"] == RECEIVED and s["battery"] == 69


def test_order_inside_batch_does_not_matter(conn):
    result = ingest_batch(conn, [reading(2, 1, 45), reading(1, 0, 40)], received_at=RECEIVED)
    assert result.missing == 0
    assert state(conn)["last_value"] == 45


def test_repeat_seq_dropped_and_counted(conn):
    ingest_batch(conn, [reading(1)], received_at=RECEIVED)
    result = ingest_batch(conn, [reading(1)], received_at=RECEIVED)
    assert (result.stored, result.duplicates) == (0, 1)
    assert count(conn) == 1
    assert state(conn)["duplicate_count"] == 1


def test_same_timestamp_twice_counted_as_duplicate(conn):
    # A different seq but the same measurement time: the primary key keeps the first.
    ingest_batch(conn, [reading(1, 0)], received_at=RECEIVED)
    result = ingest_batch(conn, [reading(2, 0)], received_at=RECEIVED)
    assert (result.stored, result.duplicates) == (0, 1)


def test_gap_counts_missing(conn):
    ingest_batch(conn, [reading(1, 0)], received_at=RECEIVED)
    result = ingest_batch(conn, [reading(5, 4)], received_at=RECEIVED)
    assert result.missing == 3
    assert state(conn)["missing_count"] == 3


def test_late_buffered_reading_kept_but_does_not_replace_latest(conn):
    ingest_batch(conn, [reading(10, 10, value=70)], received_at=RECEIVED)
    later = RECEIVED + timedelta(minutes=5)
    result = ingest_batch(conn, [reading(3, 3, value=20, buffered=True)], received_at=later)
    assert result.stored == 1
    s = state(conn)
    assert s["last_value"] == 70 and s["last_seq"] == 10
    assert s["last_seen_at"] == later


def test_invalid_messages_rejected_with_reason(conn):
    bad_payload = reading(1, battery=500)
    wrong_topic = ("sca/v1/makola/drain/DL-MK-03/reading", reading(2)[1])
    unknown_sensor = (
        "sca/v1/makola/drain/DL-MK-09/reading",
        reading(3, sensorId="DL-MK-09")[1],
    )
    not_json_object = (TOPIC, "hello")
    result = ingest_batch(
        conn, [bad_payload, wrong_topic, unknown_sensor, not_json_object, reading(4)], received_at=RECEIVED
    )
    assert result.stored == 1
    assert len(result.rejected) == 4
    reasons = " | ".join(r.reason for r in result.rejected)
    assert "battery" in reasons and "does not match" in reasons and "not registered" in reasons
    assert all(r.topic and r.payload is not None for r in result.rejected)


def test_rain_gauge_reading_stored(conn):
    topic = "sca/v1/makola/rain/RG-MK-01/reading"
    msg = reading(1, sensorId="RG-MK-01", type="rain", unit="mm/h", value=31.1)[1]
    assert ingest_batch(conn, [(topic, msg)], received_at=RECEIVED).stored == 1


def test_sensor_reboot_restarts_seq(conn):
    ingest_batch(conn, [reading(500, 0), reading(501, 5)], received_at=RECEIVED)
    # Rebooted: seq starts again at 1, with a newer timestamp. Not "late", not lost.
    r = ingest_batch(conn, [reading(1, 10), reading(2, 15)], received_at=RECEIVED + timedelta(minutes=15))
    assert (r.stored, r.missing, r.duplicates) == (2, 0, 0)
    s = state(conn)
    assert s["last_seq"] == 2 and s["missing_count"] == 0
    # Repeats after the reboot are still caught.
    assert ingest_batch(conn, [reading(2, 15)], received_at=RECEIVED + timedelta(minutes=16)).duplicates == 1


def test_late_message_fills_a_counted_gap(conn):
    ingest_batch(conn, [reading(1, 0), reading(4, 15)], received_at=RECEIVED)
    assert state(conn)["missing_count"] == 2
    ingest_batch(conn, [reading(2, 5, buffered=True)], received_at=RECEIVED)
    assert state(conn)["missing_count"] == 1


def test_timestamps_from_the_future_or_too_old_are_rejected(conn):
    future = reading(1, 120)  # 18:00, an hour after RECEIVED
    old = reading(2, -49 * 60)  # 49 hours before
    r = ingest_batch(conn, [future, old], received_at=RECEIVED)
    assert r.stored == 0
    reasons = [x.reason for x in r.rejected]
    assert "in the future" in reasons[0] and "older than" in reasons[1]
