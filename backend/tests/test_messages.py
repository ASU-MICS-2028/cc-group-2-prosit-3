import pytest
from pydantic import ValidationError

from sca_core.messages import (
    ReadingMessage,
    TopicError,
    parse_reading,
    parse_topic,
)

VALID = {
    "v": 1,
    "sensorId": "DL-MK-02",
    "type": "drain",
    "zoneId": "makola",
    "ts": "2026-11-24T16:00:00Z",
    "value": 89,
    "unit": "percent",
    "battery": 69,
    "seq": 10422,
    "gatewayId": "GW-MK-01",
    "buffered": False,
    "simulated": True,
}
TOPIC = "sca/v1/makola/drain/DL-MK-02/reading"


def msg(**overrides):
    return {**VALID, **overrides}


# --- topics ---------------------------------------------------------------


def test_parse_sensor_reading_topic():
    t = parse_topic(TOPIC)
    assert (t.kind, t.zone_id, t.sensor_type, t.device_id) == ("reading", "makola", "drain", "DL-MK-02")


def test_parse_sensor_status_topic():
    t = parse_topic("sca/v1/east-legon/bin/BF-EL-04/status")
    assert t.kind == "status" and t.device_id == "BF-EL-04"


def test_parse_gateway_status_topic():
    t = parse_topic("sca/v1/gateway/GW-MK-01/status")
    assert t.kind == "gateway-status" and t.device_id == "GW-MK-01" and t.zone_id is None


@pytest.mark.parametrize(
    "topic",
    [
        "sca/v2/makola/drain/DL-MK-02/reading",
        "sca/v1/makola/drain/DL-MK-02/other",
        "sca/v1/makola/drain/reading",
        "sca/v1/accra/drain/DL-MK-02/reading",
        "sca/v1/makola/water/DL-MK-02/reading",
    ],
)
def test_bad_topics_rejected(topic):
    with pytest.raises(TopicError):
        parse_topic(topic)


# --- reading message ------------------------------------------------------


def test_valid_reading_parses():
    r = ReadingMessage.model_validate(VALID)
    assert r.sensor_id == "DL-MK-02"
    assert r.ts.tzinfo is not None
    assert r.value == 89


def test_null_value_allowed():
    assert ReadingMessage.model_validate(msg(value=None)).value is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"v": 2},
        {"sensorId": "dl-mk-02"},
        {"sensorId": "XX-MK-02"},
        {"type": "water"},
        {"zoneId": "accra"},
        {"unit": "µg/m3"},
        {"battery": 101},
        {"battery": -1},
        {"seq": -1},
        {"ts": "2026-11-24T16:00:00"},  # no timezone
        {"gatewayId": "GW-01"},
    ],
)
def test_invalid_fields_rejected(overrides):
    with pytest.raises(ValidationError):
        ReadingMessage.model_validate(msg(**overrides))


def test_missing_field_rejected():
    data = dict(VALID)
    del data["seq"]
    with pytest.raises(ValidationError):
        ReadingMessage.model_validate(data)


@pytest.mark.parametrize(
    "overrides",
    [
        {"type": "bin"},  # id says drain
        {"zoneId": "east-legon"},  # id says MK
        {"unit": "ug/m3"},  # drain uses percent
        {"gatewayId": "GW-EL-01"},  # gateway in another zone
    ],
)
def test_inconsistent_fields_rejected(overrides):
    with pytest.raises(ValidationError):
        ReadingMessage.model_validate(msg(**overrides))


def test_rain_gauge_reading():
    r = ReadingMessage.model_validate(msg(sensorId="RG-MK-01", type="rain", unit="mm/h", value=31.1))
    assert r.type == "rain"


# --- topic + payload together ----------------------------------------------


def test_parse_reading_checks_topic_matches_payload():
    assert parse_reading(TOPIC, VALID).sensor_id == "DL-MK-02"
    with pytest.raises(TopicError):
        parse_reading("sca/v1/makola/drain/DL-MK-03/reading", VALID)
    with pytest.raises(TopicError):
        parse_reading("sca/v1/makola/drain/DL-MK-02/status", VALID)
