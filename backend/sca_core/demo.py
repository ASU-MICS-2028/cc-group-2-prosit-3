"""Demo "storm day" data, matching frontend/src/data/mock.ts.

This is NOT the simulator (that lives in /simulator and publishes over MQTT).
It produces the same contract messages directly, so the backend can be
developed and tested with believable data and the dashboard looks the same
when it switches from mock data to the API.

Cause and effect, as in the mock:
  - a storm peaks around 15:00; drain levels rise about 1 hour later
  - Makola bins fill about twice as fast as East Legon bins (emptied at 06:00)
  - PM2.5 peaks with traffic at 08:00 and 19:00, higher at Makola, and rain washes it out
  - BF-EL-04 stops reporting 52 minutes before the end; AQ-MK-02 has a low battery
"""

import math
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any


@dataclass(frozen=True)
class DemoSensor:
    sensor_id: str
    type: str
    zone_id: str
    base: float
    factor: float
    battery: int = 80
    silent_last_min: int = 0  # stops reporting this many minutes before the end


SENSORS = [
    DemoSensor("DL-EL-01", "drain", "east-legon", 18, 0.5, 91),
    DemoSensor("DL-EL-02", "drain", "east-legon", 22, 0.39, 77),
    DemoSensor("DL-EL-03", "drain", "east-legon", 20, 0.62, 64),
    DemoSensor("DL-EL-04", "drain", "east-legon", 15, 0.32, 88),
    DemoSensor("BF-EL-01", "bin", "east-legon", 12, 3.4, 70),
    DemoSensor("BF-EL-02", "bin", "east-legon", 8, 2.6, 82),
    DemoSensor("BF-EL-03", "bin", "east-legon", 10, 2.9, 59),
    DemoSensor("BF-EL-04", "bin", "east-legon", 30, 3.0, 4, silent_last_min=52),
    DemoSensor("AQ-EL-01", "air", "east-legon", 17, 1, 95),
    DemoSensor("AQ-EL-02", "air", "east-legon", 20, 1, 72),
    DemoSensor("RG-EL-01", "rain", "east-legon", 0, 1, 90),
    DemoSensor("DL-MK-01", "drain", "makola", 26, 0.66, 81),
    DemoSensor("DL-MK-02", "drain", "makola", 24, 0.71, 69),
    DemoSensor("DL-MK-03", "drain", "makola", 20, 0.46, 90),
    DemoSensor("DL-MK-04", "drain", "makola", 30, 0.58, 76),
    DemoSensor("BF-MK-01", "bin", "makola", 12, 7.2, 85),
    DemoSensor("BF-MK-02", "bin", "makola", 10, 6.8, 78),
    DemoSensor("BF-MK-03", "bin", "makola", 15, 7.5, 66),
    DemoSensor("BF-MK-04", "bin", "makola", 8, 5.4, 91),
    DemoSensor("BF-MK-05", "bin", "makola", 9, 6.1, 73),
    DemoSensor("BF-MK-06", "bin", "makola", 14, 7.8, 62),
    DemoSensor("AQ-MK-01", "air", "makola", 38, 1, 87),
    DemoSensor("AQ-MK-02", "air", "makola", 33, 1, 15),
    DemoSensor("RG-MK-01", "rain", "makola", 0, 1, 90),
]

UNITS = {"drain": "percent", "bin": "percent", "air": "ug/m3", "rain": "mm/h"}
GATEWAY = {"east-legon": "GW-EL-01", "makola": "GW-MK-01"}
EVERY_MIN = {"drain": 5, "bin": 15, "air": 10, "rain": 5}  # contract §3.3
STORM_EVERY_MIN = {"drain": 1}  # while rain > 10 mm/h
LAG_WEIGHTS = [0.5, 1, 0.8, 0.5, 0.25]


def _gauss(x: float, mu: float, sd: float) -> float:
    return math.exp(-((x - mu) ** 2) / (2 * sd**2))


def _noise(sensor_id: str, h: float) -> float:
    """Repeatable noise in [-1, 1], same idea as the mock."""
    seed = 0
    for c in sensor_id:
        seed = (seed * 31 + ord(c)) % 9973
    x = math.sin(seed * 12.9898 + h * 78.233) * 43758.5453
    return (x - math.floor(x)) * 2 - 1


def _clamp(v: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, v))


def rain_at(zone_id: str, hour: float) -> float:
    """Rain in mm/h; storm peak around 15:00."""
    h = hour % 24
    scale = 1.1 if zone_id == "makola" else 1
    mm = 38 * _gauss(h, 15, 1.3) + 2 * _gauss(h, 4, 1)
    return max(0.0, round(mm * scale, 1))


def value_at(s: DemoSensor, hour: float) -> float:
    if s.type == "rain":
        return rain_at(s.zone_id, hour)
    if s.type == "drain":
        recent = sum(w * rain_at(s.zone_id, hour - k) for k, w in enumerate(LAG_WEIGHTS))
        return round(_clamp(s.base + s.factor * recent + 2 * _noise(s.sensor_id, hour), 0, 100))
    if s.type == "bin":
        since = (hour - 6) % 24
        return round(_clamp(s.base + s.factor * since + 1.5 * _noise(s.sensor_id, hour), 0, 100))
    h = hour % 24
    traffic = 16 * _gauss(h, 8, 1.4) + 22 * _gauss(h, 19, 1.6)
    washout = min(0.5, rain_at(s.zone_id, hour) / 60)
    return round(_clamp((s.base + traffic) * (1 - washout) + 3 * _noise(s.sensor_id, hour), 8, 500))


def _iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat().replace("+00:00", "Z")


def messages(start: datetime, end: datetime) -> Iterator[tuple[str, dict[str, Any]]]:
    """All (topic, payload) reading messages from `start` up to `end`, per sensor in time order."""
    for s in SENSORS:
        stop = end - timedelta(minutes=s.silent_last_min)
        t, seq = start, 1
        while t <= stop:
            hour = t.hour + t.minute / 60
            yield (
                f"sca/v1/{s.zone_id}/{s.type}/{s.sensor_id}/reading",
                {
                    "v": 1,
                    "sensorId": s.sensor_id,
                    "type": s.type,
                    "zoneId": s.zone_id,
                    "ts": _iso(t),
                    "value": value_at(s, hour),
                    "unit": UNITS[s.type],
                    "battery": s.battery,
                    "seq": seq,
                    "gatewayId": GATEWAY[s.zone_id],
                    "buffered": False,
                    "simulated": True,
                },
            )
            storm = rain_at(s.zone_id, hour) > 10
            step = STORM_EVERY_MIN.get(s.type, EVERY_MIN[s.type]) if storm else EVERY_MIN[s.type]
            t += timedelta(minutes=step)
            seq += 1
