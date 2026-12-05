"""Who may see what (data contract §6.1, frontend stores/admin.ts PERMISSIONS).

The backend enforces these rules on every request. The frontend hiding a
button is not enough.
"""

from dataclasses import dataclass

STAFF_ROLES = ("ama", "nadmo", "collector", "admin")
ROLE_LABEL = {
    "ama": "AMA officers",
    "nadmo": "NADMO officers",
    "collector": "Collectors",
    "admin": "Admins",
    "citizen": "Citizens",
}

# Sensor types each staff role may read. Citizens get zone summaries
# (flood risk, air forecast, public alerts), never raw sensors.
SENSOR_TYPES_BY_ROLE: dict[str, frozenset[str]] = {
    "ama": frozenset({"drain", "bin", "air", "rain"}),
    "nadmo": frozenset({"drain", "rain"}),  # flood work only
    "collector": frozenset({"bin"}),  # own zone only, via zone_id
    "admin": frozenset({"drain", "bin", "air", "rain"}),  # sensor health and registry
}


class Forbidden(Exception):
    """The caller is known but not allowed to do this (HTTP 403)."""


@dataclass(frozen=True)
class Principal:
    role: str  # ama | nadmo | collector | admin | citizen
    user_id: str | None = None  # staff, e.g. "U-01"
    zone_id: str | None = None  # None = all zones
    device_hash: str | None = None  # citizens only: hash of X-Device-Id

    @property
    def is_staff(self) -> bool:
        return self.role in STAFF_ROLES


def require_role(p: Principal, *roles: str) -> None:
    if p.role not in roles:
        raise Forbidden(f"{ROLE_LABEL.get(p.role, p.role)} cannot do this.")


def check_zone(p: Principal, zone_id: str) -> None:
    """Staff tied to one zone may only act on that zone."""
    if p.zone_id is not None and zone_id != p.zone_id:
        raise Forbidden(f"{ROLE_LABEL[p.role]} can only see their own zone.")


def sensor_scope(
    p: Principal, *, zone: str | None = None, type: str | None = None
) -> tuple[list[str] | None, list[str]]:
    """Zones (None = all) and sensor types this caller may read, given optional filters.

    Asking for something outside the caller's scope is an error rather than an
    empty answer, so a bug in the app shows up instead of looking like "no data".
    """
    allowed = SENSOR_TYPES_BY_ROLE.get(p.role)
    if allowed is None:
        raise Forbidden(f"{ROLE_LABEL.get(p.role, p.role)} cannot see sensor data.")
    if type is not None:
        if type not in allowed:
            raise Forbidden(f"{ROLE_LABEL[p.role]} cannot see {type} sensors.")
        types = [type]
    else:
        types = sorted(allowed)

    if p.zone_id is not None:
        if zone is not None:
            check_zone(p, zone)
        zones: list[str] | None = [p.zone_id]
    else:
        zones = [zone] if zone is not None else None
    return zones, types
