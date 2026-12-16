"""Sensor metadata the jobs need: type, zone and place of each sensor, plus status thresholds.

The registry file is small, so every map and reduce task loads its own copy. Under
Hadoop Streaming it is shipped to the nodes with ``-files registry.json`` (the
distributed cache) and found through ``SCA_REGISTRY``.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

# Same thresholds as backend/sca_backend/rules.py (watch, danger). Air uses the
# WHO 24-hour PM2.5 guideline (15 ug/m3) as "watch".
THRESHOLDS = {
    "drain": (60.0, 80.0),
    "bin": (70.0, 90.0),
    "air": (15.0, 35.0),
}
STALE_SECONDS = 45 * 60  # a reading counts for at most 45 minutes (same rule as the ML data grid)
DAY = 24 * 3600


def _default_path() -> Path:
    env = os.environ.get("SCA_REGISTRY")
    if env:
        return Path(env)
    for p in (Path("registry.json"), Path(__file__).resolve().parents[2] / "shared" / "registry.json"):
        if p.exists():
            return p
    raise FileNotFoundError("registry.json not found: set SCA_REGISTRY")


@lru_cache(maxsize=4)
def sensors(path: str | None = None) -> dict[str, dict]:
    """sensor_id -> {"type", "zone", "place"}"""
    data = json.loads(Path(path or _default_path()).read_text())
    return {s["id"]: {"type": s["type"], "zone": s["zoneId"], "place": s.get("place", "")} for s in data["sensors"]}
