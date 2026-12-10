"""The REST API: the doorway the dashboard and the apps use to read and act on data.

Run: ``sca-backend api`` then open http://localhost:8000/docs for the
interactive documentation FastAPI generates from this code.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ..clock import Clock
from ..config import get_settings
from ..db import close_pool, connection, init_pool
from ..sms import sender_from_env
from . import errors, routes_account, routes_admin, routes_data, routes_field, routes_open, routes_workflow
from .commands import CommandPublisher

log = logging.getLogger(__name__)


class Runtime:
    """Things every request needs: the clock, SMS, the MQTT command channel."""

    def __init__(self, clock: Clock, publisher: CommandPublisher | None):
        self.clock = clock
        self.sms = sender_from_env()
        self.publisher = publisher
        self._clock_checked = 0.0
        self._status_cache: dict[str, tuple[float, tuple[str, int]]] = {}
        self._lock = threading.Lock()

    def now(self) -> datetime:
        """Current platform time; re-reads the simulator clock at most once a second."""
        if time.monotonic() - self._clock_checked > 1.0:
            self._clock_checked = time.monotonic()
            with connection() as conn:
                row = conn.execute("SELECT ts, speed, updated_at FROM sim_clock WHERE id = 1").fetchone()
            if row:
                self.clock.load_from_db(row["ts"], row["speed"], row["updated_at"])
        return self.clock.now()

    def user_state(self, user_id: str) -> tuple[str, int]:
        """(status, token version) of an account, cached for 5 s. forget_user() drops the cache."""
        with self._lock:
            hit = self._status_cache.get(user_id)
            if hit and time.monotonic() - hit[0] < 5:
                return hit[1]
        with connection() as conn:
            row = conn.execute("SELECT status, token_version FROM users WHERE user_id = %s", (user_id,)).fetchone()
        state = (row["status"], row["token_version"]) if row else ("missing", -1)
        with self._lock:
            self._status_cache[user_id] = (time.monotonic(), state)
        return state

    def user_status(self, user_id: str) -> str:
        return self.user_state(user_id)[0]

    def forget_user(self, user_id: str) -> None:
        with self._lock:
            self._status_cache.pop(user_id, None)


def create_app(publish_commands: bool = True) -> FastAPI:
    s = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_pool(s.database_url)
        yield
        if app.state.rt.publisher:
            app.state.rt.publisher.close()
        close_pool()

    app = FastAPI(
        title="SmartCity Accra API",
        version="1.0",
        description="Flood, waste and air quality data for Accra's pilot zones. All sensor data is simulated.",
        lifespan=lifespan,
    )
    publisher = CommandPublisher(s) if publish_commands else None
    app.state.rt = Runtime(Clock(s.clock), publisher)
    app.state.user_status = app.state.rt.user_status
    app.state.user_state = app.state.rt.user_state
    app.add_middleware(
        CORSMiddleware, allow_origins=[o.strip() for o in s.cors_origins.split(",")],
        allow_methods=["*"], allow_headers=["*"],
    )
    errors.install(app)
    for module in (routes_data, routes_workflow, routes_field, routes_admin, routes_account, routes_open):
        app.include_router(module.router, prefix="/api/v1")
    return app
