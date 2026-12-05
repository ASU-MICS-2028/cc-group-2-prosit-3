"""What time is it?

In production the answer is the wall clock. In the demo, the simulator runs
faster than real time (e.g. one hour per minute), so "now" must follow the
simulator, or every sensor would look hours old or hours in the future. The
simulator publishes its clock on ``sca/v1/sim/clock``; the ingest service
stores it in ``sim_clock``; everything else asks this module.

If the simulator has not ticked for two real minutes, we fall back to the wall
clock (e.g. during a load test with real timestamps).
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

STALE_AFTER_S = 120.0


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
        with self._lock:
            return (self.mode == "sim" and self._sim is not None
                    and time.monotonic() - self._set_at < STALE_AFTER_S)

    def now(self) -> datetime:
        with self._lock:
            if self.mode == "sim" and self._sim is not None:
                elapsed = time.monotonic() - self._set_at
                if elapsed < STALE_AFTER_S:
                    # advance smoothly between ticks at the simulator's speed
                    return self._sim + timedelta(seconds=elapsed * self._speed)
        return datetime.now(timezone.utc)
