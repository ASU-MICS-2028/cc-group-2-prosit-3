"""Rain and seasons for Accra.

Accra has two rainy seasons (a major one around April-July, peaking in June,
and a minor one around September-November) and a dry, dusty Harmattan season
(roughly December-February) when Saharan dust raises PM2.5.

Rain falls as *storms*: short convective events, mostly in the afternoon and
evening, that start suddenly and fade out slowly. Each storm usually hits both
pilot zones, with a slightly different strength and timing in each.

Two rain sources share one interface (``rain(zone_id, t) -> mm/h``):

* :class:`ClimateRain` - random storms whose frequency follows the season.
  Deterministic for a given seed, and generated lazily one day at a time, so
  it works for a one-hour demo or a year of training data.
* :class:`StormDayRain` - one fixed storm (peak 15:00) for repeatable demos.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Protocol

import numpy as np

# Expected number of storms per day, by month (Jan..Dec). Roughly 80 storm
# days a year, which gives ~800 mm of rain with the intensities below.
STORMS_PER_DAY = [0.05, 0.10, 0.20, 0.30, 0.45, 0.55, 0.25, 0.12, 0.20, 0.30, 0.20, 0.08]


class RainSource(Protocol):
    def rain(self, zone_id: str, t: datetime) -> float: ...


def harmattan_factor(t: datetime) -> float:
    """Multiplier on background PM2.5 for Saharan dust. Peaks (~2.6x) in mid-January."""
    doy = t.timetuple().tm_yday
    d = min(abs(doy - 10), 365 - abs(doy - 10))  # days from 10 January, wrapping the year
    return 1.0 + 1.6 * math.exp(-(d**2) / (2 * 25**2))


def storm_profile(x: float, peak_at: float = 0.3) -> float:
    """Intensity (0..1) at fraction ``x`` of a storm: sharp rise, slow fade."""
    if x <= 0.0 or x >= 1.0:
        return 0.0
    k = 2.0
    r = x / peak_at
    edge = 1.0 - x  # fade to zero at the end
    return min(1.0, (r**k) * math.exp(k * (1 - r))) * min(1.0, edge / 0.15)


@dataclass(frozen=True)
class Storm:
    start: datetime
    hours: float
    zone_peaks: dict[str, float]  # mm/h at the peak, per zone (0 = missed)
    zone_shift_h: dict[str, float]

    def rain(self, zone_id: str, t: datetime) -> float:
        peak = self.zone_peaks.get(zone_id, 0.0)
        if peak <= 0:
            return 0.0
        start = self.start + timedelta(hours=self.zone_shift_h.get(zone_id, 0.0))
        x = (t - start).total_seconds() / 3600.0 / self.hours
        return peak * storm_profile(x)


class ClimateRain:
    """Random seasonal storms. Same seed + same day = same storms."""

    def __init__(self, zone_ids: list[str], seed: int = 7):
        self.zone_ids = zone_ids
        self.seed = seed
        self._cache: dict[date, list[Storm]] = {}

    def _rng(self, day: date) -> np.random.Generator:
        h = hashlib.sha256(f"{self.seed}:{day.isoformat()}".encode()).digest()
        return np.random.default_rng(int.from_bytes(h[:8], "little"))

    def storms_on(self, day: date) -> list[Storm]:
        if day in self._cache:
            return self._cache[day]
        rng = self._rng(day)
        n = rng.poisson(STORMS_PER_DAY[day.month - 1])
        storms = []
        midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
        for _ in range(n):
            # Convective storms favour the afternoon/evening; some come at night.
            start_h = rng.normal(15.0, 2.5) if rng.random() < 0.75 else rng.uniform(0, 24)
            start_h = float(np.clip(start_h, 0, 23.5))
            hours = float(np.clip(rng.lognormal(math.log(2.2), 0.45), 0.7, 7.0))
            # Peak intensity: mostly light/moderate, with a heavy tail of downpours.
            peak = float(np.clip(rng.gamma(1.4, 9.0), 1.0, 110.0))
            hits_all = rng.random() < 0.75
            hit = self.zone_ids if hits_all else [self.zone_ids[rng.integers(len(self.zone_ids))]]
            zone_peaks = {
                z: (peak * float(rng.lognormal(0, 0.25)) if z in hit else 0.0) for z in self.zone_ids
            }
            zone_shift = {z: float(rng.normal(0, 0.3)) for z in self.zone_ids}
            storms.append(Storm(midnight + timedelta(hours=start_h), hours, zone_peaks, zone_shift))
        self._cache[day] = storms
        if len(self._cache) > 64:  # keep memory flat during long runs
            self._cache.pop(next(iter(self._cache)))
        return storms

    def rain(self, zone_id: str, t: datetime) -> float:
        d = t.date()
        total = 0.0
        for day in (d - timedelta(days=1), d):  # a storm can run past midnight
            for s in self.storms_on(day):
                total += s.rain(zone_id, t)
        return round(total, 2)


class StormDayRain:
    """The demo storm: light drizzle around 04:00, a heavy storm peaking at 15:00.

    Matches the storm day the dashboard mock-up was designed around
    (``frontend/src/data/mock.ts``), so screens look the same on real data.
    """

    def __init__(self, day: date, peak_mm_h: float = 27.0, zone_scale: dict[str, float] | None = None):
        midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
        self.day = day
        self.zone_scale = zone_scale or {"makola": 1.1}
        hours = 6.0
        start = midnight + timedelta(hours=15.0 - 0.3 * hours)  # peak at 15:00
        self.main = Storm(start, hours, {}, {})
        self.peak = peak_mm_h
        self.drizzle = Storm(midnight + timedelta(hours=3.4), 2.0, {}, {})

    def rain(self, zone_id: str, t: datetime) -> float:
        scale = self.zone_scale.get(zone_id, 1.0)
        main = self.peak * scale * storm_profile(
            (t - self.main.start).total_seconds() / 3600.0 / self.main.hours
        )
        light = 2.0 * scale * storm_profile(
            (t - self.drizzle.start).total_seconds() / 3600.0 / self.drizzle.hours
        )
        return round(main + light, 2)


WEATHER_MODES = {"dry": 0.0, "rain": 12.0, "downpour": 40.0}  # mm/h held while a mode is set


class WithExtraStorms:
    """Wraps another rain source and lets the demo steer it.

    * ``add`` starts an extra storm on top of the scenario's own weather (the old buttons).
    * ``set_mode`` holds a zone's weather: "dry" stops all rain, "rain" and "downpour" keep it
      raining steadily, and "natural" hands the zone back to the scenario.
    """

    def __init__(self, inner: RainSource):
        self.inner = inner
        self.extra: list[Storm] = []
        self.modes: dict[str, str] = {}

    def add(self, start: datetime, hours: float, zone_peaks: dict[str, float]) -> None:
        self.extra.append(Storm(start, hours, zone_peaks, {}))

    def set_mode(self, zone_id: str, mode: str) -> None:
        if mode in WEATHER_MODES:
            self.modes[zone_id] = mode
        else:
            self.modes.pop(zone_id, None)

    def mode(self, zone_id: str) -> str:
        return self.modes.get(zone_id, "natural")

    def rain(self, zone_id: str, t: datetime) -> float:
        held = self.modes.get(zone_id)
        if held is not None:
            if held == "dry":
                return 0.0
            # a little slow wobble so a held rain still looks alive on the charts
            wobble = 1.0 + 0.12 * math.sin(t.timestamp() / 600.0 + len(zone_id))
            return round(WEATHER_MODES[held] * wobble * (1.1 if zone_id == "makola" else 1.0), 2)
        return round(self.inner.rain(zone_id, t) + sum(s.rain(zone_id, t) for s in self.extra), 2)
