"""Digital twin: try a policy on a copy of the city before trying it on the real one.

The simulator's world model (rain -> drains, overflowing bins -> litter ->
blocked drains, overflowing bins -> burning -> PM2.5) is run twice over the
same weeks of the same weather:

* **today**: Makola bins emptied every day at 06:00; East Legon on Monday,
  Wednesday and Friday at 07:00 (all bins each time);
* **AI plan**: the *same number of bin pick-ups*, but the coordinator decides
  which bins and when. It uses the bin model's predicted full times, and when
  rain is forecast it empties bins next to drains first. Makola gets two
  smaller rounds (06:00 and 14:00) instead of one big one.

Same trucks, same weather, same drain cleaning. Only the decisions differ, so
any difference in overflows, blocked drains, floods and smoke comes from the
decisions. Both runs assume sensors that work perfectly.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
from sca_sim.forecast import forecast_mm
from sca_sim.registry import distance_m as straight_m
from sca_sim.registry import load_registry
from sca_sim.weather import ClimateRain
from sca_sim.world import World

from . import registry
from .routing import Stop, plan, prioritise

STEP_MIN = 5
CLEAN_EVERY_DAYS = 45


class Baseline:
    name = "today"

    def __init__(self, reg) -> None:
        self.reg = reg

    def decide(self, world: World, t: datetime) -> list[list[str]]:
        rounds = []
        if t.hour == 6 and t.minute == 0:
            rounds.append([b for b in world.bin_ids if self.reg.sensors[b].zone_id == "makola"])
        if t.hour == 7 and t.minute == 0 and t.weekday() in (0, 2, 4):
            rounds.append([b for b in world.bin_ids if self.reg.sensors[b].zone_id == "east-legon"])
        return rounds


class AIPlan:
    name = "ai"

    def __init__(self, reg, seed: int) -> None:
        self.reg = reg
        self.seed = seed
        self.bins_model = registry.load("bins")
        self.drains = {z: [s for s in reg.of_type("drain", z)] for z in reg.zones}
        self.el_picks_this_week = 0

    def _stops(self, world: World, zone: str, t: datetime) -> list[Stop]:
        import pandas as pd

        stops = []
        now = pd.Timestamp(t)
        for b in world.bin_ids:
            s = self.reg.sensors[b]
            if s.zone_id != zone:
                continue
            fill = float(min(world.true_value(b), 100.0))
            hrs = self.bins_model.hours_to_full(b, zone, now, fill) if self.bins_model else None
            near = any(straight_m(s.lat, s.lng, d.lat, d.lng) <= 400 for d in self.drains[zone])
            stops.append(Stop(b, s.lat, s.lng, fill, hrs, near_drain=near))
        return stops

    def _rain_expected(self, world: World, zone: str, t: datetime) -> bool:
        future = sum(world.rain_source.rain(zone, t + timedelta(minutes=k)) for k in range(15, 6 * 60 + 1, 15)) * 0.25
        return forecast_mm(future, zone, t, self.seed) >= 5

    def decide(self, world: World, t: datetime) -> list[list[str]]:
        rounds = []
        if t.weekday() == 0 and t.hour == 0 and t.minute == 0:
            self.el_picks_this_week = 0
        if t.minute == 0 and t.hour in (6, 14):  # Makola: 3 bins a round, twice a day (6 a day, like today)
            ranked = prioritise(self._stops(world, "makola", t), self._rain_expected(world, "makola", t))
            rounds.append([s.sensor_id for s in ranked[:3]])
        if t.minute == 0 and t.hour == 7 and t.weekday() < 6:  # East Legon: up to 2 a day, 12 a week (like today)
            budget = min(2, 12 - self.el_picks_this_week)
            if budget > 0:
                ranked = prioritise(self._stops(world, "east-legon", t), self._rain_expected(world, "east-legon", t))
                pick = [s.sensor_id for s in ranked if s.fill >= 40][:budget]
                self.el_picks_this_week += len(pick)
                if pick:
                    rounds.append(pick)
        return rounds


def simulate(policy, start: datetime, days: int, seed: int) -> dict:
    reg = load_registry()
    world = World(reg, ClimateRain(list(reg.zones), seed=seed), seed=seed)
    if isinstance(policy, AIPlan):
        policy.reg = reg
    depots = {z.id: z.depot for z in reg.zones.values()}
    acc = {"bin_overflow_hours": 0.0, "drain_act_now_hours": 0.0, "drain_overflow_hours": 0.0,
           "burning_bin_hours": 0.0, "pm25_makola_sum": 0.0, "steps": 0, "pickups": 0, "truck_km": 0.0, "rounds": 0}
    t, end = start, start + timedelta(days=days)
    clean_offset = {d: (i * 11) % CLEAN_EVERY_DAYS for i, d in enumerate(world.drain_ids)}
    while t < end:
        world.step(t, STEP_MIN)
        day_no = (t - start).days
        if t.hour == 6 and t.minute == 0:
            for d, off in clean_offset.items():
                if day_no % CLEAN_EVERY_DAYS == off:
                    world.clean_drain(d)
        for round_bins in policy.decide(world, t):
            if not round_bins:
                continue
            zone = reg.sensors[round_bins[0]].zone_id
            stops = [Stop(b, reg.sensors[b].lat, reg.sensors[b].lng, 100.0, 0.0) for b in round_bins]
            for s in stops:
                s.priority = 1.0
            route = plan(tuple(depots[zone]), stops, shift_minutes=600, time_limit_s=0.2)
            for b in round_bins:
                world.empty_bin(b)
            acc["pickups"] += len(round_bins)
            acc["truck_km"] += route.km
            acc["rounds"] += 1
        h = STEP_MIN / 60
        acc["bin_overflow_hours"] += float(np.sum(world.b_fill > 100.0)) * h
        acc["drain_act_now_hours"] += float(np.sum(world.d_level >= 80)) * h
        acc["drain_overflow_hours"] += float(np.sum(world.d_level >= 100)) * h
        acc["burning_bin_hours"] += float(np.sum(world.burn_strength > 0)) * h
        mk_air = [i for i, z in enumerate(world.a_zone) if z == "makola"]
        acc["pm25_makola_sum"] += float(np.mean(world._pm[mk_air]))
        acc["steps"] += 1
        t += timedelta(minutes=STEP_MIN)
    return {
        "bin_overflow_hours": round(acc["bin_overflow_hours"], 1),
        "drain_act_now_hours": round(acc["drain_act_now_hours"], 1),
        "drain_overflow_hours": round(acc["drain_overflow_hours"], 1),
        "burning_bin_hours": round(acc["burning_bin_hours"], 1),
        "pm25_makola_mean": round(acc["pm25_makola_sum"] / max(acc["steps"], 1), 1),
        "drain_blockage_end_makola": round(float(np.mean([world.d_block[i] for i, z in enumerate(world.d_zone) if z == "makola"])), 3),
        "pickups": acc["pickups"],
        "truck_rounds": acc["rounds"],
        "truck_km": round(acc["truck_km"], 1),
    }


def compare(start: str = "2026-05-01", days: int = 60, seed: int = 7) -> dict:
    t0 = datetime.fromisoformat(start).replace(tzinfo=timezone.utc)
    reg = load_registry()
    base = simulate(Baseline(reg), t0, days, seed)
    ai = simulate(AIPlan(reg, seed), t0, days, seed)
    change = {k: (round((ai[k] - base[k]) / base[k] * 100, 1) if base[k] else None) for k in base}
    out = {"period": {"start": start, "days": days, "seed": seed}, "today": base, "ai": ai, "change_percent": change}
    (registry.ROOT / "twin.json").write_text(__import__("json").dumps(out, indent=2))
    return out
