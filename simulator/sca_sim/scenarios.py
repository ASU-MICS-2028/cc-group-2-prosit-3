"""Ready-made set-ups.

* ``storm-day`` - the repeatable demo: one heavy storm peaking at 15:00 on a
  chosen day. Makola's drains start half-blocked; bin BF-EL-04's battery dies
  at 15:08; AQ-MK-02 has a low battery. Same story as the dashboard mock-up.
* ``climate`` - realistic random weather, sensor faults, battery swaps and
  drain cleaning. Used to generate months of training data for the ML models.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from .fleet import Fleet, Schedule
from .registry import Registry
from .uplink import Uplink
from .weather import ClimateRain, StormDayRain
from .world import World


@dataclass
class Scenario:
    fleet: Fleet
    start: datetime
    events: list[tuple[datetime, Callable[[Fleet], None]]] = field(default_factory=list)

    def fire_events(self, t: datetime) -> None:
        due = [e for e in self.events if e[0] <= t]
        for e in due:
            e[1](self.fleet)
            self.events.remove(e)


def _kill_battery(sensor_id: str) -> Callable[[Fleet], None]:
    def act(fleet: Fleet) -> None:
        fleet.devices[sensor_id].battery = 0.0
    return act


def storm_day(registry: Registry, day: date, uplinks: dict[str, Uplink], seed: int = 7) -> Scenario:
    midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    world = World(registry, StormDayRain(day), seed=seed, initial_blockage={"makola": 0.5, "east-legon": 0.25})
    fleet = Fleet(registry, world, uplinks, seed=seed, random_faults=False,
                  schedule=Schedule(drain_clean_every_days=0))
    events = [(midnight + timedelta(hours=15, minutes=8), _kill_battery("BF-EL-04"))]
    return Scenario(fleet, midnight, events)


def climate(registry: Registry, start: datetime, uplinks: dict[str, Uplink], seed: int = 7) -> Scenario:
    world = World(registry, ClimateRain(list(registry.zones), seed=seed), seed=seed)
    fleet = Fleet(registry, world, uplinks, seed=seed, random_faults=True, schedule=Schedule())
    return Scenario(fleet, start)


SCENARIOS = {"storm-day": storm_day, "climate": climate}
