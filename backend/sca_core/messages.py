"""Sensor messages and MQTT topics (data contract §2 and §3)."""

import re
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

ZONES = {"east-legon": "EL", "makola": "MK"}
ZONE_BY_CODE = {code: zone for zone, code in ZONES.items()}

# Sensor type -> (ID prefix, unit). Rain gauges are stored like sensors (§4).
SENSOR_TYPES = {
    "drain": ("DL", "percent"),
    "bin": ("BF", "percent"),
    "air": ("AQ", "ug/m3"),
    "rain": ("RG", "mm/h"),
}
TYPE_BY_PREFIX = {prefix: t for t, (prefix, _) in SENSOR_TYPES.items()}

SENSOR_ID = re.compile(r"^(DL|BF|AQ|RG)-(EL|MK)-\d{2}$")
GATEWAY_ID = re.compile(r"^GW-(EL|MK)-\d{2}$")

SensorType = Literal["drain", "bin", "air", "rain"]
ZoneId = Literal["east-legon", "makola"]
Unit = Literal["percent", "ug/m3", "mm/h"]


class TopicError(ValueError):
    """The MQTT topic is malformed or does not match the payload."""


@dataclass(frozen=True)
class Topic:
    kind: Literal["reading", "status", "gateway-status"]
    device_id: str
    zone_id: str | None = None
    sensor_type: str | None = None


def parse_topic(topic: str) -> Topic:
    """Parse an `sca/v1/...` topic (contract §3.1)."""
    parts = topic.split("/")
    if parts[:2] != ["sca", "v1"]:
        raise TopicError(f"unknown topic prefix: {topic}")
    rest = parts[2:]

    if len(rest) == 3 and rest[0] == "gateway" and rest[2] == "status":
        if not GATEWAY_ID.match(rest[1]):
            raise TopicError(f"bad gateway id in topic: {topic}")
        return Topic(kind="gateway-status", device_id=rest[1])

    if len(rest) == 4 and rest[3] in ("reading", "status"):
        zone_id, sensor_type, sensor_id, kind = rest
        if zone_id not in ZONES:
            raise TopicError(f"unknown zone in topic: {topic}")
        if sensor_type not in SENSOR_TYPES:
            raise TopicError(f"unknown sensor type in topic: {topic}")
        if not SENSOR_ID.match(sensor_id):
            raise TopicError(f"bad sensor id in topic: {topic}")
        return Topic(kind=kind, device_id=sensor_id, zone_id=zone_id, sensor_type=sensor_type)

    raise TopicError(f"unknown topic shape: {topic}")


class _Message(BaseModel):
    """camelCase in JSON, snake_case in Python. Unknown fields are rejected."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid", frozen=True)


class ReadingMessage(_Message):
    """A measurement (contract §3.2)."""

    v: Literal[1]
    sensor_id: str = Field(pattern=SENSOR_ID.pattern)
    type: SensorType
    zone_id: ZoneId
    ts: AwareDatetime
    value: float | None
    unit: Unit
    battery: int = Field(ge=0, le=100)
    seq: int = Field(ge=0)
    gateway_id: str = Field(pattern=GATEWAY_ID.pattern)
    buffered: bool
    simulated: bool

    @model_validator(mode="after")
    def _consistent(self) -> "ReadingMessage":
        prefix, zone_code, _ = self.sensor_id.split("-")
        if TYPE_BY_PREFIX[prefix] != self.type:
            raise ValueError(f"sensorId {self.sensor_id} is not a {self.type} sensor")
        if ZONE_BY_CODE[zone_code] != self.zone_id:
            raise ValueError(f"sensorId {self.sensor_id} is not in zone {self.zone_id}")
        if self.gateway_id.split("-")[1] != zone_code:
            raise ValueError(f"gateway {self.gateway_id} is not in zone {self.zone_id}")
        expected_unit = SENSOR_TYPES[self.type][1]
        if self.unit != expected_unit:
            raise ValueError(f"{self.type} readings use unit {expected_unit!r}, got {self.unit!r}")
        return self


def parse_reading(topic: str, payload: dict[str, Any]) -> ReadingMessage:
    """Validate a reading and check that it was published on its own topic."""
    t = parse_topic(topic)
    if t.kind != "reading":
        raise TopicError(f"not a reading topic: {topic}")
    msg = ReadingMessage.model_validate(payload)
    if (t.zone_id, t.sensor_type, t.device_id) != (msg.zone_id, msg.type, msg.sensor_id):
        raise TopicError(f"topic {topic} does not match payload for {msg.sensor_id}")
    return msg
