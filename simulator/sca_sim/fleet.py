"""Wires the pieces together: world -> devices -> radio -> gateways -> uplink.

One call to :meth:`Fleet.step` is one simulated minute (or more when nothing
is happening). The same Fleet is used for the live demo, for back-filling a
year of history, and (in Stage 5) inside the digital twin.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

from .devices import Device, FaultEvent
from .gateway import EdgeGateway
from .radio import LoRaLink
from .registry import Registry
from .uplink import Uplink
from .world import World

log = logging.getLogger(__name__)


@dataclass
class Schedule:
    """Who empties bins and cleans drains, and when (the 'policy' being tested).

    The default is today's practice in the pilot zones: Makola bins are emptied
    once a day at 06:00, East Legon bins on Monday, Wednesday and Friday at 07:00,
    and drains are de-silted roughly every 45 days. Stage 5 replaces this with
    the AI optimiser and compares the two.
    """
    makola_hours: tuple[int, ...] = (6,)
    east_legon_days: tuple[int, ...] = (0, 2, 4)
    east_legon_hour: int = 7
    drain_clean_every_days: float = 45.0
    battery_swap_delay_days: tuple[float, float] = (2.0, 10.0)


@dataclass
class Fleet:
    registry: Registry
    world: World
    uplinks: dict[str, Uplink]  # gateway_id -> uplink
    seed: int = 7
    random_faults: bool = False
    schedule: Schedule | None = field(default_factory=Schedule)
    report_by_exception: bool = True
    on_world_change: Callable[[str, str], None] | None = None  # (kind, sensor_id) for logging

    def __post_init__(self) -> None:
        self.rng = np.random.default_rng(self.seed + 1)
        self.devices: dict[str, Device] = {
            sid: Device(s, np.random.default_rng(self.seed * 1000 + i), random_faults=self.random_faults)
            for i, (sid, s) in enumerate(self.registry.sensors.items())
        }
        self.radios = {gid: LoRaLink(np.random.default_rng(self.seed + 50 + i)) for i, gid in enumerate(self.registry.gateways)}
        self.gateways = {
            gid: EdgeGateway(
                gid, g.zone_id, self.uplinks[gid], downlink=self._downlink,
                report_by_exception=self.report_by_exception,
            )
            for gid, g in self.registry.gateways.items()
        }
        self._battery_swap_at: dict[str, datetime] = {}
        self.t: datetime | None = None

    # ------------------------------------------------------------------ control
    def _downlink(self, sensor_id: str, interval_min: int) -> None:
        self.devices[sensor_id].queue_interval(interval_min)

    def empty_bin(self, sensor_id: str) -> None:
        self.world.empty_bin(sensor_id)
        self.devices[sensor_id].force_sample = True  # the new level shows at once, not at the next timed reading
        if self.on_world_change:
            self.on_world_change("emptied", sensor_id)

    def clean_drain(self, sensor_id: str) -> None:
        self.world.clean_drain(sensor_id)
        self.devices[sensor_id].force_sample = True
        if self.on_world_change:
            self.on_world_change("cleaned", sensor_id)

    def faults(self) -> list[FaultEvent]:
        return [f for d in self.devices.values() for f in d.faults_log]

    # ------------------------------------------------------------------ time
    def next_dt(self) -> int:
        """1 minute while it rains or sensors are in storm mode, else 5 (much faster history)."""
        if self.world.is_raining() or any(g.storm_mode for g in self.gateways.values()):
            return 1
        return 1 if self.t is None else 5 - (self.t.minute % 5) if self.t.minute % 5 else 5

    def step(self, t: datetime, dt_min: float) -> None:
        self.t = t
        self.world.step(t, dt_min)
        self._apply_schedule(t, dt_min)
        for gid, gw in self.gateways.items():
            packets = []
            for dev in self.devices.values():
                if dev.sensor.gateway_id == gid:
                    packets.extend(dev.tick(t, self.world, dt_min))
            for pk in self.radios[gid].transmit(packets, t):
                gw.on_packet(pk, t)
            gw.tick(t)

    def run(self, start: datetime, end: datetime, on_step: Callable[[datetime], None] | None = None) -> None:
        t = start
        dt = 1
        while t < end:
            self.step(t, dt)
            if on_step:
                on_step(t)
            dt = self.next_dt()
            t += timedelta(minutes=dt)

    def _apply_schedule(self, t: datetime, dt_min: float) -> None:
        sch = self.schedule
        if sch is None:
            return
        on_the_hour = t.minute < dt_min  # true once per hour whatever the step size
        if on_the_hour:
            for sid in self.world.bin_ids:
                zone = self.registry.sensors[sid].zone_id
                if zone == "makola" and t.hour in sch.makola_hours:
                    self.empty_bin(sid)
                elif zone != "makola" and t.weekday() in sch.east_legon_days and t.hour == sch.east_legon_hour:
                    self.empty_bin(sid)
        if sch.drain_clean_every_days:
            p = dt_min / (sch.drain_clean_every_days * 24 * 60)
            for sid in self.world.drain_ids:
                if self.rng.random() < p:
                    self.clean_drain(sid)
        if self.random_faults:  # someone replaces dead or nearly-dead batteries after a few days
            for sid, dev in self.devices.items():
                if dev.battery < 5 and sid not in self._battery_swap_at:
                    self._battery_swap_at[sid] = t + timedelta(days=float(self.rng.uniform(*sch.battery_swap_delay_days)))
                swap = self._battery_swap_at.get(sid)
                if swap and t >= swap:
                    dev.replace_battery(t)
                    del self._battery_swap_at[sid]
