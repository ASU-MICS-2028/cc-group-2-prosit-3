"""A simulated rainfall forecast, like the one the Ghana Meteorological Agency
(or a weather API) would provide.

Flood warnings work best when they combine what the drains show now with what
the sky is about to do. A real forecast is never perfect, so ours is the true
future rain multiplied by an error that changes every three hours: sometimes
too high, sometimes too low, occasionally it misses a storm almost entirely.

The same function is used to build the forecast feature for training (from
the simulator's ground truth) and to publish live forecasts during a demo, so
the model sees forecasts of the same quality in both.
"""
from __future__ import annotations

import hashlib
import math
from datetime import datetime

FORECAST_TOPIC = "sca/v1/{zone}/forecast"


def forecast_error(zone_id: str, issued_at: datetime, seed: int = 7) -> float:
    """Multiplicative error for forecasts issued in this 3-hour block (median 1)."""
    block = issued_at.replace(minute=0, second=0, microsecond=0, hour=issued_at.hour - issued_at.hour % 3)
    h = hashlib.sha256(f"{seed}:{zone_id}:{block.isoformat()}".encode()).digest()
    u1 = (int.from_bytes(h[:4], "little") + 1) / 2**32
    u2 = int.from_bytes(h[4:8], "little") / 2**32
    u3 = int.from_bytes(h[8:12], "little") / 2**32
    normal = math.sqrt(-2 * math.log(u1)) * math.cos(2 * math.pi * u2)
    error = math.exp(0.45 * normal)
    if u3 < 0.12:  # about one forecast in eight badly underestimates a storm
        error *= 0.25
    return error


def forecast_mm(true_mm: float, zone_id: str, issued_at: datetime, seed: int = 7) -> float:
    """Forecast rain total (mm) given the true total that will fall."""
    return round(true_mm * forecast_error(zone_id, issued_at, seed), 1)
