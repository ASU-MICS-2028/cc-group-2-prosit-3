import json
import time
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from psycopg.rows import dict_row

from sca_backend.clock import Clock
from sca_backend.config import Settings
from sca_backend.ingest.service import Incoming, IngestService
from sca_backend.ingest.validate import Invalid, SensorInfo, parse_reading

NOW = datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc)
SENSORS = {
    "DL-MK-02": SensorInfo("DL-MK-02", "drain", "makola", "GW-MK-01"),
    "AQ-EL-01": SensorInfo("AQ-EL-01", "air", "east-legon", "GW-EL-01"),
}
TOPIC = "sca/v1/makola/drain/DL-MK-02/reading"


def msg(**over):
    m = {"v": 1, "sensorId": "DL-MK-02", "type": "drain", "zoneId": "makola", "ts": "2026-12-05T16:00:00Z",
         "value": 89.0, "unit": "percent", "battery": 69, "seq": 10422, "gatewayId": "GW-MK-01",
         "buffered": False, "simulated": True}
    m.update(over)
    return json.dumps(m).encode()


# ------------------------------------------------------------------ validation (no database)
def test_valid_reading_is_parsed():
    r = parse_reading(TOPIC, msg(), SENSORS, NOW)
    assert r.sensor_id == "DL-MK-02" and r.value == 89.0 and r.ts == NOW and r.seq == 10422


@pytest.mark.parametrize("payload,topic,reason", [
    (b"not json", TOPIC, "not JSON"),
    (msg(v=2), TOPIC, "version"),
    (msg(sensorId="DL-MK-01"), TOPIC, "does not match topic"),
    (msg(), "sca/v1/east-legon/drain/DL-MK-02/reading", "does not match"),
    (msg(sensorId="XX-MK-99"), "sca/v1/makola/drain/XX-MK-99/reading", "unknown sensor"),
    (msg(value=140), TOPIC, "physical range"),
    (msg(value="high"), TOPIC, "number"),
    (msg(unit="cm"), TOPIC, "unit"),
    (msg(ts="2026-12-05 16:00"), TOPIC, "ts"),
    (msg(ts="2026-12-05T17:00:00Z"), TOPIC, "future"),
    (msg(ts="2026-12-03T16:00:00Z"), TOPIC, "too old"),
    (msg(battery=150), TOPIC, "battery"),
    (msg(gatewayId="GW-EL-01"), TOPIC, "wrong gateway"),
])
def test_bad_messages_are_rejected(payload, topic, reason):
    with pytest.raises(Invalid, match=reason):
        parse_reading(topic, payload, SENSORS, NOW)


def test_null_value_is_allowed():
    assert parse_reading(TOPIC, msg(value=None), SENSORS, NOW).value is None


# ------------------------------------------------------------------ clock
def test_clock_follows_simulator_and_pauses_when_it_stops():
    c = Clock("sim")
    c.set_sim(NOW, speed=60)
    assert c.running() and (c.now() - NOW).total_seconds() < 130
    c._set_at -= 500  # the simulator stopped ticking long ago
    assert c.simulated() and not c.running()
    assert c.now() == NOW + timedelta(seconds=2 * 60)  # frozen, not racing ahead
    assert Clock("wall").now() > NOW


# ------------------------------------------------------------------ service + database
class FakeClient:
    def __init__(self):
        self.acked = []

    def ack(self, mid, qos):
        self.acked.append(mid)


def service(db_url):
    clock = Clock("sim")
    clock.set_sim(NOW, 1)
    svc = IngestService(Settings(database_url=db_url), clock=clock)
    svc.client = FakeClient()
    return svc


def incoming(topic, payload, mid):
    return Incoming(topic, payload, mid, 1, time.monotonic())


def test_batch_is_stored_duplicates_ignored_and_acked_after_commit(clean_db):
    svc = service(clean_db)
    items = [
        incoming(TOPIC, msg(ts="2026-12-05T15:58:00Z", value=80.0, seq=1), 1),
        incoming(TOPIC, msg(ts="2026-12-05T15:59:00Z", value=85.0, seq=2), 2),
        incoming(TOPIC, msg(ts="2026-12-05T15:59:00Z", value=85.0, seq=2), 3),  # QoS 1 duplicate
        incoming(TOPIC, msg(value=140), 4),  # invalid -> dead-letter table
        incoming("sca/v1/sim/clock", json.dumps({"ts": "2026-12-05T16:00:00Z", "speed": 60}).encode(), 5),
    ]
    with psycopg.connect(clean_db, row_factory=dict_row, autocommit=True) as conn:
        svc.process(conn, items)
        n = conn.execute("SELECT count(*) AS n FROM readings").fetchone()["n"]
        latest = conn.execute("SELECT value FROM latest_readings WHERE sensor_id = 'DL-MK-02'").fetchone()
        rejected = conn.execute("SELECT reason FROM rejected_messages").fetchall()
        sensor = conn.execute("SELECT last_seen_at, last_seq FROM sensors WHERE sensor_id = 'DL-MK-02'").fetchone()
        clock = conn.execute("SELECT ts, speed FROM sim_clock").fetchone()
        metrics = conn.execute("SELECT received, inserted, duplicates, rejected FROM ingest_metrics").fetchone()
    assert n == 2
    assert latest["value"] == 85.0
    assert [r["reason"] for r in rejected] == ["value out of physical range"]
    assert sensor["last_seq"] == 2 and sensor["last_seen_at"] == NOW - timedelta(minutes=1)
    assert clock["speed"] == 60
    assert metrics == {"received": 5, "inserted": 2, "duplicates": 1, "rejected": 1}
    assert svc.client.acked == [1, 2, 3, 4, 5]  # everything acknowledged, after the commit


def test_late_buffered_reading_does_not_overwrite_newer_latest(clean_db):
    svc = service(clean_db)
    with psycopg.connect(clean_db, row_factory=dict_row, autocommit=True) as conn:
        svc.process(conn, [incoming(TOPIC, msg(ts="2026-12-05T15:59:00Z", value=70.0, seq=9), 1)])
        svc.process(conn, [incoming(TOPIC, msg(ts="2026-12-05T15:30:00Z", value=40.0, seq=5, buffered=True), 2)])
        latest = conn.execute("SELECT value FROM latest_readings WHERE sensor_id = 'DL-MK-02'").fetchone()
        buffered = conn.execute("SELECT buffered FROM readings WHERE ts = '2026-12-05T15:30:00Z'").fetchone()
    assert latest["value"] == 70.0 and buffered["buffered"] is True


def test_gateway_and_sensor_status_update_health(clean_db):
    svc = service(clean_db)
    gw = {"v": 1, "gatewayId": "GW-MK-01", "zoneId": "makola", "ts": "2026-12-05T16:00:00Z",
          "online": True, "stormMode": True, "backlog": 12}
    st = {"v": 1, "sensorId": "AQ-EL-01", "type": "air", "zoneId": "east-legon", "ts": "2026-12-05T15:55:00Z",
          "battery": 14, "rssi": -101, "gatewayId": "GW-EL-01"}
    with psycopg.connect(clean_db, row_factory=dict_row, autocommit=True) as conn:
        svc.process(conn, [
            incoming("sca/v1/gateway/GW-MK-01/status", json.dumps(gw).encode(), 1),
            incoming("sca/v1/east-legon/air/AQ-EL-01/status", json.dumps(st).encode(), 2),
        ])
        g = conn.execute("SELECT online, storm_mode, backlog FROM gateways WHERE gateway_id = 'GW-MK-01'").fetchone()
        s = conn.execute("SELECT battery, rssi FROM sensors WHERE sensor_id = 'AQ-EL-01'").fetchone()
    assert g == {"online": True, "storm_mode": True, "backlog": 12}
    assert s == {"battery": 14, "rssi": -101}
