"""What time is it?

In production the answer is the wall clock. In the demo, the simulator runs
faster than real time (e.g. one hour per minute), so "now" must follow the
simulator, or every sensor would look hours old or hours in the future. The
simulator publishes its clock on ``sca/v1/sim/clock``; the ingest service
stores it in ``sim_clock``; everything else asks this module.

Between ticks the clock moves on at the simulator's speed for at most two real
seconds; if the simulator stops, simulated time stops with it (the dashboard
keeps showing the end of the demo instead of every sensor going "offline").
Set ``SCA_CLOCK=wall`` to ignore the simulator completely.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

MAX_EXTRAPOLATE_S = 2.0
RUNNING_IF_TICK_WITHIN_S = 10.0


class Clock:
    def __init__(self, mode: str = "sim"):
        self.mode = mode
        self._lock = threading.Lock()
        self._sim: datetime | None = None
        self._speed = 1.0
        self._set_at = 0.0  # time.monotonic() when the sim clock last ticked

    def set_sim(self, ts: datetime, speed: float = 1.0) -> None:
        with self._lock:
            self._sim, self._speed, self._set_at = ts, speed, time.monotonic()

    def load_from_db(self, ts: datetime | None, speed: float, updated_at: datetime | None) -> None:
        """API process: refresh from the sim_clock row written by the ingest service."""
        if ts is None or updated_at is None:
            return
        age = (datetime.now(timezone.utc) - updated_at).total_seconds()
        with self._lock:
            self._sim, self._speed = ts, speed
            self._set_at = time.monotonic() - max(age, 0.0)

    def simulated(self) -> bool:
        """True when platform time is the simulator's (running or paused)."""
        with self._lock:
            return self.mode == "sim" and self._sim is not None

    def running(self) -> bool:
        """True while the simulator is ticking."""
        with self._lock:
            return self._is_sim() and time.monotonic() - self._set_at < RUNNING_IF_TICK_WITHIN_S

    def _is_sim(self) -> bool:
        return self.mode == "sim" and self._sim is not None

    def now(self) -> datetime:
        with self._lock:
            if self._is_sim():
                elapsed = min(time.monotonic() - self._set_at, MAX_EXTRAPOLATE_S)
                return self._sim + timedelta(seconds=elapsed * self._speed)
        return datetime.now(timezone.utc)

    def plausible_times(self) -> tuple[datetime, ...]:
        """Times a fresh message could be stamped with: simulated and real.
        Lets a load test with real timestamps run while a demo clock exists."""
        wall = datetime.now(timezone.utc)
        return (self.now(), wall) if self.simulated() else (wall,)
