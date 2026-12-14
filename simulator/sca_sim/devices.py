"""Simulated sensor devices.

A device wakes up on a timer, measures the world (with noise), and transmits
a small packet over the radio. It runs on a battery, and it can break in the
ways real sensors break. Faults are what the anomaly-detection model (Stage 4)
learns to spot, so every fault is also written to a ground-truth log.

Fault kinds:

* ``stuck``   - keeps sending the same value (e.g. a jammed float or a dirty lens)
* ``spike``   - one wild reading (electrical glitch, a bird on the sensor)
* ``drift``   - an offset that grows day by day (calibration drift)
* ``dropout`` - goes silent for a few hours (loose antenna, flooded casing)
* ``dead``    - battery empty; silent until someone replaces it
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

from .messages import VALID_RANGE
from .registry import Sensor
from .world import World

# Normal sampling interval (minutes) per sensor type. Drains go faster in storms.
INTERVAL_MIN = {"drain": 5, "bin": 15, "air": 10, "rain": 5}
STORM_INTERVAL_MIN = {"drain": 1}
STATUS_EVERY_MIN = 60  # battery + signal report (readings already prove the sensor is alive)

# Battery use, in percentage points.
BATTERY_PER_TX = 0.0015
BATTERY_PER_HOUR = 0.002

NOISE_SD = {"drain": 0.8, "bin": 1.2, "air": 2.0, "rain": 0.0}

# Average days between faults of each kind, per sensor (stochastic mode only).
FAULT_EVERY_DAYS = {"stuck": 120, "spike": 25, "drift": 200, "dropout": 60}


@dataclass
class FaultEvent:
    sensor_id: str
    kind: str
    start: datetime
    end: datetime | None = None


@dataclass
class Packet:
    """What travels over the radio from a sensor to its gateway."""
    sensor: Sensor
    ts: datetime
    value: float | None
    battery: float
    seq: int
    kind: str = "reading"  # or "status"
    rssi: int = -100
    interval_min: int = 5


@dataclass
class Device:
    sensor: Sensor
    rng: np.random.Generator
    random_faults: bool = False
    battery: float = 100.0
    seq: int = 0
    interval_min: int = 5
    next_sample: datetime | None = None
    next_status: datetime | None = None
    pending_interval: int | None = None  # downlink waiting for the next uplink (LoRaWAN class A)
    force_sample: bool = False  # measure on the next tick (e.g. right after a bin is emptied)
    fault: FaultEvent | None = None
    stuck_value: float | None = None
    drift: float = 0.0
    faults_log: list[FaultEvent] = field(default_factory=list)
    dead_since: datetime | None = None
    rssi: int = -100

    def __post_init__(self) -> None:
        self.battery = self.sensor.battery
        self.interval_min = INTERVAL_MIN[self.sensor.type]
        # spread wake-ups so sensors don't all transmit in the same second
        self.seq = int(self.rng.integers(1000, 50000))
        self.rssi = int(self.rng.integers(-118, -85))

    # ------------------------------------------------------------- control
    def queue_interval(self, minutes: int) -> None:
        """Gateway asks for a new sampling interval. Applied after our next uplink."""
        if minutes != self.interval_min:
            self.pending_interval = minutes

    def start_fault(self, kind: str, t: datetime, hours: float, world: World | None = None) -> None:
        # a spike has no duration: it ends after the next reading (see _measure)
        end = t + timedelta(hours=hours) if hours > 0 else None
        self.fault = FaultEvent(self.sensor.id, kind, t, end)
        self.faults_log.append(self.fault)
        if kind == "stuck" and world is not None:
            self.stuck_value = world.true_value(self.sensor.id)
        if kind == "drift":
            self.drift = 0.0

    def replace_battery(self, t: datetime) -> None:
        self.battery = 100.0
        if self.dead_since is not None and self.faults_log and self.faults_log[-1].kind == "dead":
            self.faults_log[-1].end = t
        self.dead_since = None

    # ------------------------------------------------------------- one minute
    def tick(self, t: datetime, world: World, dt_min: float) -> list[Packet]:
        """Advance the device by ``dt_min``; return any packets it transmits."""
        self.battery -= BATTERY_PER_HOUR * dt_min / 60.0
        if self.battery <= 0 and self.dead_since is None:
            self.dead_since = t
            self.faults_log.append(FaultEvent(self.sensor.id, "dead", t))
        if self.dead_since is not None:
            self.battery = 0.0
            return []

        if self.random_faults:
            self._maybe_fault(t, world, dt_min)
        if self.fault and self.fault.end and t >= self.fault.end:
            self.fault, self.stuck_value = None, None
            self.drift = 0.0

        out: list[Packet] = []
        if self.next_sample is None:
            jitter = int(self.rng.integers(0, self.interval_min))
            self.next_sample = t + timedelta(minutes=jitter)
            self.next_status = t + timedelta(minutes=int(self.rng.integers(0, STATUS_EVERY_MIN)))
        if t >= self.next_sample or self.force_sample:
            self.force_sample = False
            out.append(self._measure(t, world))
            if self.pending_interval is not None:
                self.interval_min, self.pending_interval = self.pending_interval, None
            self.next_sample = t + timedelta(minutes=self.interval_min)
        assert self.next_status is not None
        if t >= self.next_status:
            self.seq += 1
            out.append(Packet(self.sensor, t, None, self.battery, self.seq, "status", self.rssi, self.interval_min))
            self.next_status = t + timedelta(minutes=STATUS_EVERY_MIN)
        if self.fault and self.fault.kind == "dropout":
            return []  # radio silent
        self.battery -= BATTERY_PER_TX * len(out)
        return out

    def _measure(self, t: datetime, world: World) -> Packet:
        s = self.sensor
        true = world.true_value(s.id)
        if s.type == "rain":
            value = round(true / 0.2) * 0.2  # tipping-bucket resolution
        else:
            value = true + float(self.rng.normal(0, NOISE_SD[s.type]))
        if self.fault:
            if self.fault.kind == "stuck" and self.stuck_value is not None:
                value = self.stuck_value
            elif self.fault.kind == "drift":
                self.drift += 2.0 * self.interval_min / (24 * 60)  # +2 points a day
                value += self.drift
            elif self.fault.kind == "spike":
                lo, hi = VALID_RANGE[s.type]
                value = float(self.rng.uniform(lo + 0.6 * (min(hi, 200) - lo), min(hi, 200)))
                self.fault.end = t  # one reading only
        lo, hi = VALID_RANGE[s.type]
        if s.type in ("drain", "bin"):
            value = min(max(value, lo), hi)  # a full drain/bin reads 100%
        else:
            value = max(value, lo)
        self.seq += 1
        return Packet(s, t, value, self.battery, self.seq, "reading", self.rssi, self.interval_min)

    def _maybe_fault(self, t: datetime, world: World, dt_min: float) -> None:
        if self.fault is not None:
            return
        for kind, every_days in FAULT_EVERY_DAYS.items():
            if self.sensor.type == "rain" and kind in ("drift", "stuck"):
                continue
            if self.rng.random() < dt_min / (every_days * 24 * 60):
                hours = {
                    "stuck": self.rng.uniform(6, 48),
                    "spike": 0.0,
                    "drift": self.rng.uniform(5 * 24, 12 * 24),
                    "dropout": self.rng.uniform(1, 12),
                }[kind]
                self.start_fault(kind, t, float(hours), world)
                return
