"""When will each bin be full?

Model: a "fill-rate profile" for every bin. From history we learn how fast each
bin fills at each hour of each day of the week (Makola market bins fill fast
on weekday afternoons, slowly on Sunday nights; East Legon bins fill around
meal times). To predict, we start from the bin's current level and add the
expected fill, hour by hour, until it reaches 100%.

Each day is a little different (a busy market day, a quiet one), so the
profile is scaled by how fast the bin has *actually* filled over the last
three hours compared with what the profile expected.

It is simple on purpose: it can be explained in one sentence, it needs only a
few weeks of data per bin, and a new bin can borrow its zone's profile.

Baseline for comparison: a straight line through the last two hours of readings.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .data import SensorMeta, sensors_of

FULL = 99.0
MAX_HOURS = 72


@dataclass
class BinModel:
    version: str
    # rate[sensor_id] = 168 values (% per hour) for Monday 00:00 .. Sunday 23:00
    rate: dict[str, np.ndarray] = field(default_factory=dict)
    zone_rate: dict[str, np.ndarray] = field(default_factory=dict)

    def hourly_rates(self, sensor_id: str, zone_id: str) -> np.ndarray:
        if sensor_id in self.rate:
            return self.rate[sensor_id]
        return self.zone_rate.get(zone_id, np.full(168, 2.0))

    def pace(self, sensor_id: str, zone_id: str, recent: pd.Series) -> float:
        """Today's speed relative to the profile, from the last 3 hours of readings (0.5-2x)."""
        recent = recent.dropna()
        if len(recent) < 6 or recent.iloc[-1] < recent.iloc[0]:  # too little data, or emptied
            return 1.0
        rates = self.hourly_rates(sensor_id, zone_id)
        hows = (recent.index.dayofweek * 24 + recent.index.hour)[1:]
        expected = float(np.sum(rates[hows % 168]) * 0.25)
        actual = float(recent.iloc[-1] - recent.iloc[0])
        if expected < 2:
            return 1.0
        return float(np.clip(actual / expected, 0.5, 2.0))

    def hours_to_full(self, sensor_id: str, zone_id: str, now: pd.Timestamp, level: float,
                      pace: float = 1.0) -> float | None:
        """Hours from ``now`` until the bin reaches FULL (None if beyond MAX_HOURS)."""
        if level >= FULL:
            return 0.0
        rates = self.hourly_rates(sensor_id, zone_id) * pace
        how = now.dayofweek * 24 + now.hour
        frac = 1 - now.minute / 60  # rest of the current hour
        left, hours = FULL - level, 0.0
        step = frac
        while hours < MAX_HOURS:
            r = max(rates[how % 168], 0.05)
            gain = r * step
            if gain >= left:
                return hours + left / r
            left -= gain
            hours += step
            how += 1
            step = 1.0
        return None


def fit(grid: pd.DataFrame, reg: dict[str, SensorMeta], version: str, end: pd.Timestamp) -> BinModel:
    """Learn hour-of-week fill rates from rises in the 15-minute grid (drops = collections, ignored)."""
    model = BinModel(version)
    hist = grid[grid.index < end]
    for zone in {m.zone_id for m in reg.values()}:
        zone_profiles = []
        for sid in sensors_of(reg, "bin", zone):
            if sid not in hist:
                continue
            s = hist[sid]
            rise = s.diff()
            # only periods where the bin is filling and not already full (a full bin reads 100)
            ok = (rise > -1) & (s.shift(1) < 95) & s.notna() & s.shift(1).notna()
            # % per 15 min -> % per hour; cap single jumps (sensor spikes, refills after a gap)
            r = rise.where(ok & (rise < 12)).clip(lower=0) * 4
            how = r.index.dayofweek * 24 + r.index.hour
            # mean, not median: the gateway only forwards changes of 2+ points, so many
            # 15-minute steps show 0 followed by a jump; the mean keeps the true rate
            prof = r.groupby(how).mean().reindex(range(168)).interpolate(limit_direction="both").to_numpy()
            model.rate[sid] = prof
            zone_profiles.append(prof)
        if zone_profiles:
            model.zone_rate[zone] = np.median(np.vstack(zone_profiles), axis=0)
    return model


def evaluate(model: BinModel, grid: pd.DataFrame, reg: dict[str, SensorMeta], start: pd.Timestamp,
             every: str = "2h") -> dict:
    """At sample times in the test period, predict hours-to-full and compare with what happened."""
    test = grid[grid.index >= start]
    errs_model, errs_line = [], []
    for sid in sensors_of(reg, "bin"):
        if sid not in test:
            continue
        s = test[sid]
        zone = reg[sid].zone_id
        for t in s.resample(every).first().index:
            if t not in s.index:
                continue
            lvl = s.loc[t]
            if not (30 <= lvl < 90) or np.isnan(lvl):
                continue
            future = s.loc[t:t + pd.Timedelta(hours=MAX_HOURS)]
            drops = future[future.diff() < -20]  # emptied before it filled: no answer to compare
            hit = future[future >= FULL]
            if hit.empty or (not drops.empty and drops.index[0] < hit.index[0]):
                continue
            actual = (hit.index[0] - t).total_seconds() / 3600
            pace = model.pace(sid, zone, s.loc[t - pd.Timedelta(hours=3):t])
            pred = model.hours_to_full(sid, zone, t, lvl, pace)
            if pred is not None:
                errs_model.append(abs(pred - actual))
            past = s.loc[t - pd.Timedelta(hours=2):t].dropna()
            if len(past) >= 2:
                slope = (past.iloc[-1] - past.iloc[0]) / 2
                line = (FULL - lvl) / slope if slope > 0.1 else MAX_HOURS
                errs_line.append(abs(min(line, MAX_HOURS) - actual))
    return {
        "cases": len(errs_model),
        "mae_hours": round(float(np.mean(errs_model)), 2) if errs_model else None,
        "within_1h": round(float(np.mean(np.array(errs_model) <= 1.0)), 3) if errs_model else None,
        "baseline_straight_line_mae_hours": round(float(np.mean(errs_line)), 2) if errs_line else None,
    }
