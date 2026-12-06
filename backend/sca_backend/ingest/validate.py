"""Check each MQTT message against the data contract before it reaches the database.

Never trust input, even from our own devices: a buggy firmware update, a
replayed message or a spoofed device should end up in ``rejected_messages``,
not in the readings the ML models learn from and officers act on.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta

UNITS = {"drain": "percent", "bin": "percent", "air": "ug/m3", "rain": "mm/h"}
RANGES = {"drain": (0.0, 100.0), "bin": (0.0, 100.0), "air": (0.0, 1000.0), "rain": (0.0, 250.0)}
MAX_FUTURE = timedelta(minutes=5)  # sensor clocks drift a little; more than this is wrong
MAX_PAST = timedelta(hours=25)  # the gateway buffers 24 h at most


class Invalid(ValueError):
    pass


@dataclass(frozen=True)
class SensorInfo:
    sensor_id: str
    type: str
    zone_id: str
    gateway_id: str | None


@dataclass(frozen=True)
class Reading:
    sensor_id: str
    ts: datetime
    value: float | None
    battery: int | None
    seq: int | None
    buffered: bool
    simulated: bool


@dataclass(frozen=True)
class SensorStatus:
    sensor_id: str
    ts: datetime
    battery: int | None
    rssi: int | None


def _ts(raw: object) -> datetime:
    if not isinstance(raw, str) or not raw.endswith("Z"):
        raise Invalid("ts must be ISO 8601 UTC ending in Z")
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as e:
        raise Invalid(f"bad ts: {raw}") from e


def parse_topic(topic: str) -> tuple[str, str, str, str]:
    """``sca/v1/{zone}/{type}/{sensor}/{reading|status}`` -> its four parts."""
    parts = topic.split("/")
    if len(parts) != 6 or parts[:2] != ["sca", "v1"] or parts[5] not in ("reading", "status"):
        raise Invalid("unexpected topic")
    return parts[2], parts[3], parts[4], parts[5]


def _common(topic: str, payload: bytes, sensors: dict[str, SensorInfo],
            now: datetime | tuple[datetime, ...]) -> tuple[dict, SensorInfo]:
    zone, stype, sid, _ = parse_topic(topic)
    try:
        msg = json.loads(payload)
    except (ValueError, UnicodeDecodeError) as e:
        raise Invalid("not JSON") from e
    if not isinstance(msg, dict) or msg.get("v") != 1:
        raise Invalid("missing or unsupported version v")
    info = sensors.get(sid)
    if info is None:
        raise Invalid(f"unknown sensor {sid}")
    # The topic, the payload and the registry must all agree. A device that
    # publishes for another sensor or zone is rejected (spoofing / misconfiguration).
    if msg.get("sensorId") != sid or msg.get("zoneId") != zone or msg.get("type") != stype:
        raise Invalid("payload does not match topic")
    if info.zone_id != zone or info.type != stype:
        raise Invalid("topic does not match the sensor registry")
    if info.gateway_id and msg.get("gatewayId") not in (None, info.gateway_id):
        raise Invalid("sent through the wrong gateway")
    ts = _ts(msg.get("ts"))
    nows = now if isinstance(now, tuple) else (now,)
    if all(ts > n + MAX_FUTURE for n in nows):
        raise Invalid("timestamp in the future")
    if all(ts < n - MAX_PAST for n in nows):
        raise Invalid("timestamp too old")
    return msg, info


def _int_or_none(v: object, lo: int, hi: int, name: str) -> int | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not (lo <= v <= hi):
        raise Invalid(f"{name} out of range")
    return int(v)


def parse_reading(topic: str, payload: bytes, sensors: dict[str, SensorInfo],
                  now: datetime | tuple[datetime, ...]) -> Reading:
    msg, info = _common(topic, payload, sensors, now)
    if msg.get("unit") != UNITS[info.type]:
        raise Invalid(f"unit must be {UNITS[info.type]}")
    value = msg.get("value")
    if value is not None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise Invalid("value must be a number or null")
        lo, hi = RANGES[info.type]
        if not lo <= value <= hi:
            raise Invalid("value out of physical range")
        value = float(value)
    seq = msg.get("seq")
    if seq is not None and (isinstance(seq, bool) or not isinstance(seq, int) or seq < 0):
        raise Invalid("seq must be a non-negative integer")
    return Reading(
        sensor_id=info.sensor_id,
        ts=_ts(msg["ts"]),
        value=value,
        battery=_int_or_none(msg.get("battery"), 0, 100, "battery"),
        seq=seq,
        buffered=bool(msg.get("buffered", False)),
        simulated=bool(msg.get("simulated", True)),
    )


def parse_status(topic: str, payload: bytes, sensors: dict[str, SensorInfo],
                 now: datetime | tuple[datetime, ...]) -> SensorStatus:
    msg, info = _common(topic, payload, sensors, now)
    return SensorStatus(
        sensor_id=info.sensor_id,
        ts=_ts(msg["ts"]),
        battery=_int_or_none(msg.get("battery"), 0, 100, "battery"),
        rssi=_int_or_none(msg.get("rssi"), -200, 0, "rssi"),
    )
