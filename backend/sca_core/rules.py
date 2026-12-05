"""Status and health rules (data contract §3.4 and §7).

Thresholds must match frontend/src/lib/status.ts. Change both together.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

Status = Literal["safe", "watch", "danger", "offline"]
Health = Literal["ok", "low-battery", "offline", "maintenance"]


@dataclass(frozen=True)
class Threshold:
    watch: float
    danger: float


# DRAFT: Clifford to confirm (contract §8, question 3).
THRESHOLDS: dict[str, Threshold] = {
    "drain": Threshold(watch=60, danger=80),  # % of drain depth
    "bin": Threshold(watch=70, danger=90),  # fill %
    "air": Threshold(watch=15, danger=35),  # PM2.5 ug/m3 (WHO 24 h guideline = 15)
    "flood": Threshold(watch=40, danger=70),  # flood risk score 0-100
}

OFFLINE_AFTER = timedelta(minutes=30)
LOW_BATTERY_BELOW = 20


def status_for(kind: str, value: float | None) -> Status:
    """Colour status for a reading. `None` means no value, shown as offline."""
    t = THRESHOLDS[kind]
    if value is None:
        return "offline"
    if value >= t.danger:
        return "danger"
    if value >= t.watch:
        return "watch"
    return "safe"


def health_for(
    *,
    battery: float | None,
    last_seen_at: datetime | None,
    now: datetime,
    in_maintenance: bool = False,
) -> Health:
    """Sensor health. Priority: maintenance, then offline, then low battery."""
    if in_maintenance:
        return "maintenance"
    if last_seen_at is None or now - last_seen_at >= OFFLINE_AFTER:
        return "offline"
    if battery is not None and battery < LOW_BATTERY_BELOW:
        return "low-battery"
    return "ok"
