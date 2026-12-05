"""Collector route planning: which bins to visit today, and in what order.

A simple, explainable method that fits a pilot of a few dozen bins:
1. A bin needs a visit if it is at or above the "watch" fill level, or the
   model predicts it will be full within the planning window.
2. Start at the most urgent bin (fullest, or soonest to be full).
3. Then always go to the nearest bin not yet visited (nearest neighbour).
Bins that do not need a visit yet are listed after the route, fullest first.
Offline bins are included as "check" stops: nobody knows how full they are.
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from .rules import THRESHOLDS

PLAN_AHEAD = timedelta(hours=4)


@dataclass(frozen=True)
class Bin:
    sensor_id: str
    place: str
    lat: float
    lng: float
    fill: float | None  # None when offline
    predicted_full_at: datetime | None = None
    offline: bool = False


@dataclass(frozen=True)
class Stop:
    bin: Bin
    reason: str  # "full", "filling", "full soon", "offline: check", "" (later)


def distance_km(a: Bin, b: Bin) -> float:
    """Straight-line distance; good enough inside one zone."""
    lat = math.radians((a.lat + b.lat) / 2)
    dx = (b.lng - a.lng) * 111.32 * math.cos(lat)
    dy = (b.lat - a.lat) * 110.57
    return math.hypot(dx, dy)


def _reason(b: Bin, now: datetime) -> str:
    if b.offline:
        return "offline: check"
    t = THRESHOLDS["bin"]
    if b.fill is not None and b.fill >= t.danger:
        return "full"
    if b.predicted_full_at is not None and b.predicted_full_at <= now + PLAN_AHEAD:
        return "full soon"
    if b.fill is not None and b.fill >= t.watch:
        return "filling"
    return ""


def _urgency(b: Bin, now: datetime) -> tuple:
    """Smaller sorts first: full bins, then soonest predicted, then fullest."""
    soon = (b.predicted_full_at - now).total_seconds() if b.predicted_full_at else float("inf")
    return (0 if (b.fill or 0) >= THRESHOLDS["bin"].danger else 1, soon, -(b.fill or 0))


def plan(bins: list[Bin], now: datetime) -> tuple[list[Stop], list[Stop]]:
    """Returns (route, later)."""
    due = [b for b in bins if _reason(b, now)]
    later = sorted((b for b in bins if not _reason(b, now)), key=lambda b: -(b.fill or 0))
    route: list[Stop] = []
    if due:
        current = min(due, key=lambda b: _urgency(b, now))
        left = [b for b in due if b is not current]
        route.append(Stop(current, _reason(current, now)))
        while left:
            current = min(left, key=lambda b: (distance_km(current, b), b.sensor_id))
            left.remove(current)
            route.append(Stop(current, _reason(current, now)))
    return route, [Stop(b, "") for b in later]
