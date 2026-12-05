from datetime import UTC, datetime

import psycopg

from sca_core.demo import messages, rain_at
from sca_core.messages import parse_reading
from sca_core.store import ingest_batch

START = datetime(2026, 11, 24, 0, 0, tzinfo=UTC)
END = datetime(2026, 11, 24, 16, 0, tzinfo=UTC)


def test_every_demo_message_meets_the_contract():
    for topic, payload in messages(START, END):
        parse_reading(topic, payload)


def test_storm_shape():
    assert rain_at("makola", 15) > 30
    assert rain_at("makola", 10) == 0


def test_drains_report_every_minute_during_storm():
    times = [p["ts"] for t, p in messages(START, END) if p["sensorId"] == "DL-MK-02"]
    assert "2026-11-24T15:01:00Z" in times and "2026-11-24T15:02:00Z" in times
    assert "2026-11-24T08:01:00Z" not in times


def test_demo_day_loads_cleanly(db_url):
    with psycopg.connect(db_url) as conn:
        r = ingest_batch(conn, list(messages(START, END)), received_at=END)
        assert r.rejected == [] and r.duplicates == 0 and r.stored > 2000
        offline = conn.execute("SELECT last_ts FROM sensor_state WHERE sensor_id = 'BF-EL-04'").fetchone()[0]
        assert (END - offline).total_seconds() / 60 >= 52
