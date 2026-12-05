"""Simulated sensors and edge gateway (stands in for a Raspberry Pi on LoRaWAN).

What the gateway does at the edge (brief week 1: edge computing, offline-resilient):
* **Storm mode.** It reads its zone's rain gauge. Above 10 mm/h it tells the
  drain sensors to report every minute instead of every 5 (contract §3.3).
* **Sanity check.** A value outside the physical range (e.g. 130% full) is a
  sensor fault: it is sent as `null`, never as a number (contract §1).
* **Store and forward.** When the uplink to the cloud is down, readings are kept
  for up to 24 hours and sent later, oldest first, with `buffered: true`
  (contract §3.4). Older ones are dropped and counted.
* **Local alarm.** If a drain reaches the act-now level while the uplink is
  down, the gateway raises a local alarm (a siren or light in a real install),
  so a flood warning does not depend on the cloud being reachable.
"""

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sca_core.demo import GATEWAY, SENSORS, UNITS, DemoSensor, rain_at, value_at
from sca_core.rules import THRESHOLDS

EVERY = {"drain": timedelta(minutes=5), "bin": timedelta(minutes=15), "air": timedelta(minutes=10),
         "rain": timedelta(minutes=5)}  # fmt: skip
STORM_EVERY = {"drain": timedelta(minutes=1)}
STORM_MM_H = 10
KEEP = timedelta(hours=24)
RANGE = {"percent": (0, 100), "ug/m3": (0, 1000), "mm/h": (0, 300)}

Message = tuple[str, dict[str, Any]]
ValueFn = Callable[[DemoSensor, datetime], float | None]


def demo_value(s: DemoSensor, t: datetime) -> float | None:
    """The same storm-day model the dashboard mock uses."""
    return value_at(s, t.hour + t.minute / 60)


def iso(t: datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


@dataclass
class SimSensor:
    spec: DemoSensor
    next_at: datetime
    seq: int = 0
    battery: float = 0.0
    silent: bool = False  # a dead sensor sends nothing

    def __post_init__(self) -> None:
        self.battery = float(self.spec.battery)


@dataclass
class Gateway:
    gateway_id: str
    zone_id: str
    sensors: list[SimSensor]
    value_fn: ValueFn = demo_value
    uplink_up: bool = True
    storm: bool = False
    buffer: deque[Message] = field(default_factory=deque)
    dropped: int = 0
    alarms: list[str] = field(default_factory=list)
    _alarmed: set[str] = field(default_factory=set)

    @classmethod
    def for_zone(cls, zone_id: str, start: datetime, value_fn: ValueFn = demo_value) -> "Gateway":
        sensors = [SimSensor(s, next_at=start) for s in SENSORS if s.zone_id == zone_id]
        return cls(GATEWAY[zone_id], zone_id, sensors, value_fn)

    # ---------------------------------------------------------------- edge

    def _reading(self, s: SimSensor, t: datetime) -> Message:
        unit = UNITS[s.spec.type]
        value = self.value_fn(s.spec, t)
        lo, hi = RANGE[unit]
        if value is not None and not lo <= value <= hi:
            value = None  # impossible reading: a fault, not data
        s.seq += 1
        s.battery = max(0.0, s.battery - 0.002)  # slow drain, ~0.5% a day at 5-minute reporting
        topic = f"sca/v1/{self.zone_id}/{s.spec.type}/{s.spec.sensor_id}/reading"
        return topic, {
            "v": 1, "sensorId": s.spec.sensor_id, "type": s.spec.type, "zoneId": self.zone_id, "ts": iso(t),
            "value": value, "unit": unit, "battery": round(s.battery), "seq": s.seq, "gatewayId": self.gateway_id,
            "buffered": False, "simulated": True,
        }  # fmt: skip

    def _interval(self, s: SimSensor) -> timedelta:
        return STORM_EVERY.get(s.spec.type, EVERY[s.spec.type]) if self.storm else EVERY[s.spec.type]

    def step(self, now: datetime) -> list[Message]:
        """Collect every reading due at `now`. Returns what to send now (empty while the uplink is down)."""
        # The rain gauge goes first: its reading decides storm mode for the drains.
        due = sorted(
            (s for s in self.sensors if not s.silent and s.next_at <= now), key=lambda s: s.spec.type != "rain"
        )
        fresh: list[Message] = []
        for s in due:
            msg = self._reading(s, s.next_at)
            fresh.append(msg)
            if s.spec.type == "rain" and msg[1]["value"] is not None:
                self.storm = msg[1]["value"] > STORM_MM_H
            s.next_at = s.next_at + self._interval(s)
            if s.next_at <= now:  # never fall behind by more than one interval
                s.next_at = now + self._interval(s)

        if self.uplink_up:
            return fresh
        for topic, payload in fresh:
            self._local_alarm(payload)
            self.buffer.append((topic, {**payload, "buffered": True}))
        self._trim(now)
        return []

    def _local_alarm(self, p: dict[str, Any]) -> None:
        if p["type"] == "drain" and p["value"] is not None and p["value"] >= THRESHOLDS["drain"].danger:
            if p["sensorId"] not in self._alarmed:
                self._alarmed.add(p["sensorId"])
                self.alarms.append(f"{p['ts']} LOCAL ALARM {p['sensorId']} at {p['value']:g}% (uplink down)")

    def _trim(self, now: datetime) -> None:
        while self.buffer and datetime.fromisoformat(self.buffer[0][1]["ts"]) < now - KEEP:
            self.buffer.popleft()
            self.dropped += 1

    # -------------------------------------------------------------- uplink

    def set_uplink(self, up: bool) -> list[Message]:
        """Change the uplink. Coming back up returns the buffered readings, oldest first."""
        self.uplink_up = up
        if not up:
            return []
        self._alarmed.clear()
        out = list(self.buffer)
        self.buffer.clear()
        return out


def rain_now(zone_id: str, t: datetime) -> float:
    return rain_at(zone_id, t.hour + t.minute / 60)
