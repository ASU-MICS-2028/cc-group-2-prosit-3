"""Admin: staff accounts and sensor maintenance (data contract §6.2)."""

import json
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from sca_core.access import require_role

from ..deps import Caller, Conn, Now
from ..errors import ApiError, bad_request, conflict, not_found
from ..jsonutil import z

router = APIRouter(tags=["admin"])

Role = Literal["ama", "nadmo", "collector", "admin"]
ZoneScope = Literal["east-legon", "makola", "all"]


def _user(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": r["user_id"],
        "name": r["name"],
        "email": r["email"],
        "role": r["role"],
        "zone": r["zone_id"] or "all",
        "status": r["status"],
        "createdAt": r["created_at"],
    }


def _audit(conn, now, subject, who, action, detail):
    conn.execute(
        "INSERT INTO audit (at, subject, who, role, action, detail) VALUES (%s, %s, %s, 'admin', %s, %s)",
        (now, subject, who.user_id, action, json.dumps(detail)),
    )


@router.get("/users")
def list_users(conn: Conn, who: Caller):
    require_role(who, "admin")
    return z([_user(r) for r in conn.execute("SELECT * FROM users ORDER BY user_id").fetchall()])


class Invite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=80)
    email: EmailStr
    role: Role
    zone: ZoneScope = "all"

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


@router.post("/users", status_code=201)
def invite_user(body: Invite, request: Request, conn: Conn, who: Caller, now: Now):
    """Invite a staff member. Field workers must be tied to one zone."""
    require_role(who, "admin")
    if body.role == "collector" and body.zone == "all":
        raise bad_request("Collectors must be tied to one zone.")
    if conn.execute("SELECT 1 FROM users WHERE lower(email) = lower(%s)", (body.email,)).fetchone():
        raise conflict("Someone with this email already has an account.")
    n = conn.execute(
        "SELECT coalesce(max(substring(user_id from 3)::int), 0) + 1 AS n FROM users WHERE user_id ~ '^U-[0-9]+$'"
    ).fetchone()["n"]
    user_id = f"U-{n:02d}"
    zone = None if body.zone == "all" else body.zone
    row = conn.execute(
        """INSERT INTO users (user_id, name, email, role, zone_id, status, created_at)
           VALUES (%s, %s, %s, %s, %s, 'invited', %s) RETURNING *""",
        (user_id, body.name, body.email, body.role, zone, now),
    ).fetchone()
    # If Cognito fails, the request fails and the insert above is rolled back.
    request.app.state.identity.invite(body.email, body.name, body.role, zone)
    _audit(conn, now, user_id, who, "invite", {"role": body.role, "zone": body.zone})
    return z(_user(row))


class UserChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "suspended"]


@router.patch("/users/{user_id}")
def change_user(user_id: str, body: UserChange, request: Request, conn: Conn, who: Caller, now: Now):
    """Suspend or reactivate a staff account."""
    require_role(who, "admin")
    if user_id == who.user_id:
        raise ApiError(403, "You cannot change your own account. Ask another admin.")
    r = conn.execute("SELECT * FROM users WHERE user_id = %s FOR UPDATE", (user_id,)).fetchone()
    if r is None:
        raise not_found(f"No user {user_id}.")
    if r["status"] == body.status:
        return z(_user(r))
    if body.status == "active" and r["status"] == "invited":
        raise bad_request("Invited users become active when they first log in.")
    row = conn.execute("UPDATE users SET status = %s WHERE user_id = %s RETURNING *", (body.status, user_id)).fetchone()
    request.app.state.identity.set_enabled(r["email"], body.status == "active")
    _audit(
        conn,
        now,
        user_id,
        who,
        "suspend" if body.status == "suspended" else "reactivate",
        {"before": r["status"], "after": body.status},
    )
    return z(_user(row))


class SensorChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inMaintenance: bool


@router.patch("/sensors/{sensor_id}")
def change_sensor(sensor_id: str, body: SensorChange, conn: Conn, who: Caller, now: Now):
    """Send a sensor for maintenance, or return it to service. Its readings stop raising alerts meanwhile."""
    require_role(who, "admin")
    r = conn.execute(
        "UPDATE sensors SET in_maintenance = %s WHERE sensor_id = %s RETURNING sensor_id, in_maintenance",
        (body.inMaintenance, sensor_id),
    ).fetchone()
    if r is None:
        raise not_found(f"No sensor {sensor_id}.")
    _audit(conn, now, sensor_id, who, "maintenance-on" if body.inMaintenance else "maintenance-off", {})
    return {"sensorId": r["sensor_id"], "inMaintenance": r["in_maintenance"]}
