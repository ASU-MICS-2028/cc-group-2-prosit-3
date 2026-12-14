"""The "real world" the sensors measure: drains, bins and air in the pilot zones.

This is a small cause-and-effect model, not a hydrology model. It exists so
that the data has the same *links* the project is about:

* **Rain -> drains.** Each drain is a leaky bucket: rain runs in, water drains
  out. The level rises during a storm and falls slowly after it.
* **Waste -> drains -> floods.** Overflowing bins leave litter in the street.
  Litter (washed in faster when it rains) slowly *blocks* nearby drains, and a
  blocked drain empties more slowly, so the same storm floods it sooner.
* **Waste -> burning -> air.** Overflowing bins are sometimes burned in the
  evening, which sends PM2.5 up at nearby air sensors.
* **Rain -> air.** Rain washes particles out of the air.
* **Harmattan -> air.** Dry-season dust raises the background level.

Everything is held in NumPy arrays so one simulated minute is cheap, which
lets us generate a year of training data in minutes.

Ground truth (true levels, blockage, burning) is available from
:meth:`World.truth`. Sensors only see noisy, clipped versions of it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

import numpy as np

from .registry import Registry, distance_m
from .weather import RainSource, harmattan_factor

DRAIN_TAU_H = 1.2  # how fast an unblocked drain empties (hours)
NEAR_BIN_M = 400.0  # litter from bins within this distance reaches a drain
BURN_REACH_M = 250.0  # distance over which smoke from burning fades


def _gauss(x: float, mu: float, sd: float) -> float:
    return math.exp(-((x - mu) ** 2) / (2 * sd**2))


def bin_activity(zone_id: str, t: datetime) -> float:
    """How fast people fill bins at this hour (0..~1.2), by zone type and weekday."""
    h = t.hour + t.minute / 60
    wd = t.weekday()  # Monday = 0
    if zone_id == "makola":  # market: busy all day, quiet on Sunday, busiest Saturday
        if h < 5.5:
            a = 0.12
        elif h < 8:
            a = 0.12 + 0.88 * (h - 5.5) / 2.5
        elif h < 17.5:
            a = 1.0
        elif h < 20.5:
            a = 0.55
        else:
            a = 0.2
        return a * (0.45 if wd == 6 else 1.2 if wd == 5 else 1.0)
    # residential: morning and evening peaks, more at weekends
    a = 0.08 + 0.8 * _gauss(h, 7.5, 1.2) + 0.45 * _gauss(h, 13, 2.5) + 1.0 * _gauss(h, 19.5, 1.6)
    return a * (1.2 if wd >= 5 else 1.0)


def traffic_pm(t: datetime) -> float:
    """Extra PM2.5 (ug/m3) from traffic: morning and evening rush, lighter at weekends."""
    h = t.hour + t.minute / 60
    rush = 16 * _gauss(h, 8, 1.4) + 22 * _gauss(h, 19, 1.6)
    return rush * (0.7 if t.weekday() >= 5 else 1.0)


@dataclass
class TruthRow:
    ts: datetime
    sensor_id: str
    true_value: float
    blockage: float | None = None
    overflow: float | None = None
    burning: float | None = None


class World:
    """State of drains, bins and air. Advance it with :meth:`step`."""

    def __init__(
        self,
        registry: Registry,
        rain: RainSource,
        seed: int = 7,
        initial_blockage: dict[str, float] | None = None,
        burning_enabled: bool = True,
    ):
        self.reg = registry
        self.rain_source = rain
        self.rng = np.random.default_rng(seed)
        self.burning_enabled = burning_enabled
        self.zone_ids = list(registry.zones)

        drains = registry.of_type("drain")
        bins = registry.of_type("bin")
        airs = registry.of_type("air")
        self.drain_ids = [s.id for s in drains]
        self.bin_ids = [s.id for s in bins]
        self.air_ids = [s.id for s in airs]
        self._d_index = {sid: i for i, sid in enumerate(self.drain_ids)}
        self._b_index = {sid: i for i, sid in enumerate(self.bin_ids)}
        self._a_index = {sid: i for i, sid in enumerate(self.air_ids)}

        # --- drains
        self.d_zone = [s.zone_id for s in drains]
        self.d_dry = np.array([s.sim["dryLevel"] for s in drains], float)
        self.d_gain = np.array([3.2 * s.sim["catchment"] for s in drains], float)
        self.d_level = self.d_dry.copy()
        blk = initial_blockage or {}
        self.d_block = np.array(
            [blk.get(s.id, blk.get(s.zone_id, 0.45 if s.zone_id == "makola" else 0.25)) for s in drains],
            float,
        )
        # which bins drop litter into which drain
        self.d_near = np.zeros((len(drains), len(bins)))
        for i, d in enumerate(drains):
            for j, b in enumerate(bins):
                if d.zone_id == b.zone_id and distance_m(d.lat, d.lng, b.lat, b.lng) <= NEAR_BIN_M:
                    self.d_near[i, j] = 1.0

        # --- bins
        self.b_zone = [s.zone_id for s in bins]
        self.b_rate = np.array([s.sim["peakRate"] for s in bins], float)  # %/h at full activity
        self.b_fill = np.array([s.sim["startFill"] for s in bins], float)  # may exceed 100
        self.b_daily = np.ones(len(bins))  # day-to-day randomness in use
        self.fill_boost: dict[str, float] = {}  # demo control "heavy use": zone -> extra fill in %/hour
        self._day = None

        # --- air
        self.a_zone = [s.zone_id for s in airs]
        self.a_bg = np.array([s.sim["background"] for s in airs], float)
        self.a_noise = np.zeros(len(airs))  # slow random weather/traffic variation (AR(1))
        self.a_wash = np.zeros(len(airs))  # how much recent rain has cleaned the air (0..0.6)
        # smoke reach from each bin to each air sensor
        self.a_from_bin = np.zeros((len(airs), len(bins)))
        for i, a in enumerate(airs):
            for j, b in enumerate(bins):
                if a.zone_id == b.zone_id:
                    d = distance_m(a.lat, a.lng, b.lat, b.lng)
                    self.a_from_bin[i, j] = math.exp(-d / BURN_REACH_M)
        self.burn_left_min = np.zeros(len(bins))  # minutes of burning left per bin
        self.burn_strength = np.zeros(len(bins))

        self.t: datetime | None = None
        self.rain_now: dict[str, float] = {z: 0.0 for z in self.zone_ids}

    # ------------------------------------------------------------------ dynamics
    def step(self, t: datetime, dt_min: float) -> None:
        """Advance the world to time ``t`` (``dt_min`` minutes after the last step)."""
        dt_h = dt_min / 60.0
        self.t = t
        if self._day != t.date():  # new day: some bins get more use than others
            self._day = t.date()
            self.b_daily = self.rng.lognormal(0.0, 0.18, len(self.bin_ids))
        self.rain_now = {z: self.rain_source.rain(z, t) for z in self.zone_ids}
        d_rain = np.array([self.rain_now[z] for z in self.d_zone])
        a_rain = np.array([self.rain_now[z] for z in self.a_zone])

        # Bins fill with use. Above 100% the extra is litter on the street.
        activity = np.array([bin_activity(z, t) for z in self.b_zone])
        extra = np.array([self.fill_boost.get(z, 0.0) for z in self.b_zone])
        self.b_fill += (self.b_rate * activity * self.b_daily + extra) * dt_h
        overflow = np.clip(self.b_fill - 100.0, 0, None)

        # Litter blocks drains: slow silting + street litter, washed in faster by rain.
        litter = self.d_near @ overflow
        self.d_block += dt_h * (0.0006 + 0.000025 * litter * (1.0 + d_rain / 5.0))
        np.clip(self.d_block, 0.02, 0.85, out=self.d_block)

        # Drain level: rain in, water out (slower when blocked). Can pass 100 = overflowing.
        outflow = (self.d_level - self.d_dry) / DRAIN_TAU_H * (1.0 - 0.75 * self.d_block)
        self.d_level += dt_h * (self.d_gain * d_rain - outflow)
        np.maximum(self.d_level, self.d_dry * 0.8, out=self.d_level)

        # Burning: overflowing bins are sometimes set alight in the evening.
        if self.burning_enabled:
            h = t.hour
            if 17 <= h <= 22:
                hazard = np.where([z == "makola" for z in self.b_zone], 0.25, 0.12) / 60.0 * dt_min
                start = (overflow > 15) & (self.burn_left_min <= 0) & (self.rng.random(len(overflow)) < hazard)
                if start.any():
                    n = int(start.sum())
                    self.burn_left_min[start] = self.rng.uniform(60, 150, n)
                    self.burn_strength[start] = self.rng.uniform(30, 100, n)
                    # burning removes most of the litter
                    self.b_fill[start] = 100.0 + overflow[start] * 0.3
            self.burn_left_min = np.maximum(self.burn_left_min - dt_min, 0)
            self.burn_strength[self.burn_left_min <= 0] = 0.0

        # Air: background x Harmattan + traffic, washed out by rain, plus smoke and noise.
        phi = 0.985 ** dt_min
        self.a_noise = phi * self.a_noise + math.sqrt(1 - phi**2) * self.rng.normal(0, 5.0, len(self.air_ids))
        target_wash = np.minimum(0.6, a_rain / 40.0)
        self.a_wash = np.maximum(self.a_wash * math.exp(-dt_h / 3.0), target_wash)
        self._pm = (
            (self.a_bg * harmattan_factor(t) + traffic_pm(t)) * (1.0 - self.a_wash)
            + self.a_from_bin @ self.burn_strength
            + self.a_noise
        )
        np.maximum(self._pm, 3.0, out=self._pm)

    # ------------------------------------------------------------------ actions
    def empty_bin(self, sensor_id: str) -> None:
        """A collector empties the bin (and picks up the litter around it)."""
        self.b_fill[self._b_index[sensor_id]] = 0.0

    def clean_drain(self, sensor_id: str) -> None:
        """A crew de-silts the drain."""
        self.d_block[self._d_index[sensor_id]] = 0.05

    # ------------------------------------------------------------------ readings
    def true_value(self, sensor_id: str) -> float:
        """What a perfect sensor would read now (before noise and clipping)."""
        if sensor_id in self._d_index:
            return float(self.d_level[self._d_index[sensor_id]])
        if sensor_id in self._b_index:
            return float(self.b_fill[self._b_index[sensor_id]])
        if sensor_id in self._a_index:
            return float(self._pm[self._a_index[sensor_id]])
        zone = self.reg.sensors[sensor_id].zone_id  # rain gauge
        return self.rain_now[zone]

    def truth(self) -> list[TruthRow]:
        """Hidden state for checking models later (never sent by sensors)."""
        assert self.t is not None
        rows = [
            TruthRow(self.t, sid, float(self.d_level[i]), blockage=float(self.d_block[i]))
            for i, sid in enumerate(self.drain_ids)
        ]
        rows += [
            TruthRow(
                self.t, sid, float(self.b_fill[j]),
                overflow=float(max(0.0, self.b_fill[j] - 100)), burning=float(self.burn_strength[j]),
            )
            for j, sid in enumerate(self.bin_ids)
        ]
        rows += [TruthRow(self.t, sid, float(self._pm[k])) for k, sid in enumerate(self.air_ids)]
        return rows

    def is_raining(self) -> bool:
        return any(v > 0.05 for v in self.rain_now.values())
