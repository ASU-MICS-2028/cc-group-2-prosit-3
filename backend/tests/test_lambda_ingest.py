import base64
import json
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from sca_ingest import handler

MSG = {
    "v": 1,
    "sensorId": "DL-MK-02",
    "type": "drain",
    "zoneId": "makola",
    # The handler stamps received_at with the real clock, so use a recent time.
    "ts": (datetime.now(UTC) - timedelta(minutes=5))
    .replace(second=0, microsecond=0)
    .isoformat()
    .replace("+00:00", "Z"),
    "value": 89,
    "unit": "percent",
    "battery": 69,
    "seq": 1,
    "gatewayId": "GW-MK-01",
    "buffered": False,
    "simulated": True,
}
TOPIC = "sca/v1/makola/drain/DL-MK-02/reading"


@pytest.fixture
def dead_letters(db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", db_url)
    handler.reset_connection()
    sent = []
    monkeypatch.setattr(handler, "send_dead_letters", sent.extend)
    yield sent
    handler.reset_connection()


def stored(db_url):
    with psycopg.connect(db_url) as c:
        return c.execute("SELECT count(*) FROM readings").fetchone()[0]


def test_iot_rule_event(db_url, dead_letters):
    # IoT rule SQL: SELECT *, topic() AS topic FROM 'sca/v1/+/+/+/reading'
    out = handler.iot_rule_handler({**MSG, "topic": TOPIC}, None)
    assert out == {"stored": 1, "duplicates": 0, "missing": 0, "rejected": 0}
    assert stored(db_url) == 1 and dead_letters == []


def test_iot_rule_bad_message_goes_to_dead_letters(db_url, dead_letters):
    out = handler.iot_rule_handler({**MSG, "battery": 500, "topic": TOPIC}, None)
    assert out["rejected"] == 1
    assert dead_letters[0]["topic"] == TOPIC and "battery" in dead_letters[0]["reason"]


def kinesis_record(obj):
    data = base64.b64encode(json.dumps(obj).encode()).decode()
    return {"kinesis": {"data": data, "sequenceNumber": "1"}}


def test_kinesis_batch(db_url, dead_letters):
    event = {
        "Records": [
            kinesis_record({**MSG, "topic": TOPIC}),
            kinesis_record({**MSG, "seq": 2, "ts": MSG["ts"].replace(":00Z", ":30Z"), "topic": TOPIC}),
            {"kinesis": {"data": base64.b64encode(b"not json").decode(), "sequenceNumber": "3"}},
        ]
    }
    out = handler.kinesis_handler(event, None)
    assert out == {"batchItemFailures": []}
    assert stored(db_url) == 2
    assert len(dead_letters) == 1 and "JSON" in dead_letters[0]["reason"]
