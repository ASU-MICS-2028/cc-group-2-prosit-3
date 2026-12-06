"""Message shapes and MQTT topics, exactly as in ``docs/data-contract.md`` §3."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

TOPIC_ROOT = "sca/v1"

UNITS = {"drain": "percent", "bin": "percent", "air": "ug/m3", "rain": "mm/h"}

# Physically possible ranges. Anything outside is a broken sensor, not data.
VALID_RANGE = {"drain": (0.0, 100.0), "bin": (0.0, 100.0), "air": (0.0, 1000.0), "rain": (0.0, 250.0)}


def iso(t: datetime) -> str:
    """ISO 8601 in UTC with a trailing Z, to the second."""
    return t.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def reading_topic(zone_id: str, sensor_type: str, sensor_id: str) -> str:
    return f"{TOPIC_ROOT}/{zone_id}/{sensor_type}/{sensor_id}/reading"


def status_topic(zone_id: str, sensor_type: str, sensor_id: str) -> str:
    return f"{TOPIC_ROOT}/{zone_id}/{sensor_type}/{sensor_id}/status"


def gateway_status_topic(gateway_id: str) -> str:
    return f"{TOPIC_ROOT}/gateway/{gateway_id}/status"


CLOCK_TOPIC = f"{TOPIC_ROOT}/sim/clock"
COMMAND_TOPIC_FILTER = f"{TOPIC_ROOT}/cmd/#"  # e.g. sca/v1/cmd/bin/BF-MK-02/emptied
# Demo only: buttons on the live view steer the simulation, and the simulator
# reports what it did. (A real deployment has no simulator, so no such topics.)
SIM_CONTROL_TOPIC = f"{TOPIC_ROOT}/sim/control"
SIM_EVENTS_TOPIC = f"{TOPIC_ROOT}/sim/events"
SIM_STATE_TOPIC = f"{TOPIC_ROOT}/sim/state"  # the simulator's own view of its gateways (demo only)


def reading_message(
    *, sensor_id: str, sensor_type: str, zone_id: str, ts: datetime, value: float | None,
    battery: float, seq: int, gateway_id: str, buffered: bool = False,
) -> dict[str, Any]:
    return {
        "v": 1,
        "sensorId": sensor_id,
        "type": sensor_type,
        "zoneId": zone_id,
        "ts": iso(ts),
        "value": None if value is None else round(float(value), 1),
        "unit": UNITS[sensor_type],
        "battery": int(round(battery)),
        "seq": seq,
        "gatewayId": gateway_id,
        "buffered": buffered,
        "simulated": True,
    }


def status_message(
    *, sensor_id: str, sensor_type: str, zone_id: str, ts: datetime, battery: float,
    rssi: int, interval_min: int, gateway_id: str,
) -> dict[str, Any]:
    return {
        "v": 1,
        "sensorId": sensor_id,
        "type": sensor_type,
        "zoneId": zone_id,
        "ts": iso(ts),
        "battery": int(round(battery)),
        "rssi": rssi,
        "intervalMin": interval_min,
        "gatewayId": gateway_id,
        "simulated": True,
    }


def encode(msg: dict[str, Any]) -> bytes:
    return json.dumps(msg, separators=(",", ":")).encode()
