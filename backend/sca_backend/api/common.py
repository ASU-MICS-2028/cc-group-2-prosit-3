"""Small helpers shared by the route modules."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import Header, Request

from ..rules import THRESHOLDS, health_for, status_for
from .auth import User, current_user
from .errors import ApiError

# Which sensor types each role may see (CLARIFY §6: least privilege).
ALLOWED_TYPES = {
    "ama": {"drain", "bin", "air", "rain"},
    "admin": {"drain", "bin", "air", "rain"},  # sensor health; the admin screen shows no readings
    "nadmo": {"drain", "rain"},
    "collector": {"bin"},
}
STEPS = {"1m": "1 minute", "5m": "5 minutes", "15m": "15 minutes", "1h": "1 hour", "1d": "1 day"}


def rt(request: Request):
    return request.app.state.rt


def iso(t: datetime | None) -> str | None:
    if t is None:
        return None
    return t.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_time(s: str | None, default: datetime) -> datetime:
    if not s:
        return default
    try:
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError as e:
        raise ApiError(400, "bad_request", f"Bad time {s!r}; use ISO 8601, e.g. 2026-12-05T16:00:00Z") from e
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def scope(user: User, zone: str | None, sensor_type: str | None) -> tuple[list[str] | None, list[str]]:
    """Check a request against the user's role and zone. Returns (zones or None = all, types)."""
    allowed = ALLOWED_TYPES[user.role]
    if sensor_type:
        if sensor_type not in THRESHOLDS or sensor_type == "flood":
            raise ApiError(400, "bad_request", "type must be drain, bin, air or rain")
        if sensor_type not in allowed:
            raise ApiError(403, "forbidden", f"Your role cannot see {sensor_type} data.")
        types = [sensor_type]
    else:
        types = sorted(allowed)
    if zone and not user.can_see_zone(zone):
        raise ApiError(403, "forbidden", "You can only see your own zone.")
    zones = [zone] if zone else ([user.zone_id] if user.zone_id else None)
    return zones, types


def sensor_json(r: dict, now: datetime) -> dict:
    health = health_for(r["battery"], r["last_seen_at"], r["in_maintenance"], now)
    value = r.get("value") if health != "offline" else None
    return {
        "sensorId": r["sensor_id"],
        "type": r["type"],
        "zoneId": r["zone_id"],
        "place": r["place"],
        "lat": r["lat"],
        "lng": r["lng"],
        "battery": r["battery"],
        "lastSeenAt": iso(r["last_seen_at"]),
        "health": health,
        "inMaintenance": r["in_maintenance"],
        "latest": None if r.get("ts") is None else {
            "ts": iso(r["ts"]),
            "value": None if value is None else round(value, 1),
            "unit": THRESHOLDS[r["type"]]["unit"],
            "status": "offline" if health == "offline" else status_for(r["type"], value),
        },
    }


def optional_user(request: Request, authorization: str | None = Header(default=None)) -> User | None:
    """For routes citizens (no login) and staff (logged in) both use."""
    if not authorization:
        return None
    return current_user(request, authorization)
