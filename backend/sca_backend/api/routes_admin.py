"""Logins, staff accounts and sensor maintenance."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from .. import workflow as wf
from ..db import connection
from .. import accounts
from .auth import User, require
from .common import iso, rt
from .errors import ApiError

router = APIRouter(tags=["admin"])


@router.get("/clock")
def clock(request: Request) -> dict:
    r = rt(request)
    now = r.now()
    return {"now": iso(now), "simulated": r.clock.simulated(), "running": r.clock.running()}


@router.get("/health")
def health() -> dict:
    with connection() as conn:
        conn.execute("SELECT 1")
    return {"ok": True}


def user_json(u: dict) -> dict:
    locked = u.get("locked_until") is not None and u["locked_until"] > accounts.now()
    return {"id": u["user_id"], "name": u["name"], "email": u["email"], "role": u["role"],
            "zone": u["zone_id"] or "all", "status": u["status"], "mfa": u["mfa"],
            "lastActiveAt": iso(u["last_active_at"]), "locked": locked}


@router.get("/users")
def users(user: User = Depends(require("admin"))) -> list[dict]:
    with connection() as conn:
        rows = conn.execute("SELECT * FROM users ORDER BY user_id").fetchall()
    return [user_json(u) for u in rows]


class Invite(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(min_length=5, max_length=200)
    role: Literal["ama", "nadmo", "collector", "admin"]
    zone: str = "all"


@router.post("/users", status_code=201)
def invite(body: Invite, request: Request, admin: User = Depends(require("admin"))) -> dict:
    if body.role == "collector" and body.zone == "all":
        raise ApiError(400, "bad_request", "Collectors must belong to one zone.")
    now = rt(request).now()
    with connection() as conn, conn.transaction():
        n = conn.execute("SELECT count(*) AS n FROM users").fetchone()["n"]
        uid = f"U-{n + 1:02d}"
        while conn.execute("SELECT 1 FROM users WHERE user_id = %s", (uid,)).fetchone():
            n += 1
            uid = f"U-{n + 1:02d}"
        try:
            row = conn.execute(
                """INSERT INTO users (user_id, name, email, role, zone_id, status) VALUES (%s, %s, %s, %s, %s, 'invited')
                   RETURNING *""",
                (uid, body.name, body.email, body.role, None if body.zone == "all" else body.zone),
            ).fetchone()
        except Exception as e:
            raise ApiError(409, "conflict", "That email is already in use.") from e
        wf.audit(conn, now, uid, admin.user_id, admin.role, "invited", {"role": body.role, "zone": body.zone})
        accounts.email_invite(conn, row)  # link to choose a password (simulated email)
    return user_json(row)


class UserUpdate(BaseModel):
    status: Literal["active", "suspended"]


@router.patch("/users/{uid}")
def update_user(uid: str, body: UserUpdate, request: Request, admin: User = Depends(require("admin"))) -> dict:
    if uid == admin.user_id and body.status == "suspended":
        raise ApiError(409, "conflict", "You cannot suspend your own account.")
    now = rt(request).now()
    with connection() as conn, conn.transaction():
        row = conn.execute("UPDATE users SET status = %s WHERE user_id = %s RETURNING *", (body.status, uid)).fetchone()
        if not row:
            raise ApiError(404, "not_found", "No such user.")
        wf.audit(conn, now, uid, admin.user_id, admin.role, body.status)
    rt(request).forget_user(uid)
    return user_json(row)


@router.post("/users/{uid}/reset-password")
def admin_reset_password(uid: str, request: Request, admin: User = Depends(require("admin"))) -> dict:
    """Email the person a one-time link to choose a new password (the admin never sees or sets it).
    Also unlocks the account if too many failed sign-ins locked it."""
    now = rt(request).now()
    with connection() as conn, conn.transaction():
        u = conn.execute("SELECT * FROM users WHERE user_id = %s", (uid,)).fetchone()
        if not u:
            raise ApiError(404, "not_found", "No such user.")
        if u["status"] == "suspended":
            raise ApiError(409, "conflict", "Reactivate the account first.")
        if accounts.is_demo(u["email"]) and accounts.demo_accounts_protected():
            raise ApiError(409, "conflict", "Shared demo accounts keep their password (demo1234). Invite a new user to try this.")
        conn.execute("UPDATE users SET failed_logins = 0, locked_until = NULL WHERE user_id = %s", (uid,))
        if u["status"] == "invited":
            accounts.email_invite(conn, u)
        else:
            accounts.email_reset(conn, u, by_admin=True)
        wf.audit(conn, now, uid, admin.user_id, admin.role, "password reset sent")
    return {"sent": True, "to": u["email"]}


@router.get("/outbox")
def outbox(admin: User = Depends(require("admin"))) -> list[dict]:
    """SIMULATED email: what the platform would have sent (newest first)."""
    with connection() as conn:
        rows = conn.execute("SELECT * FROM email_outbox ORDER BY id DESC LIMIT 50").fetchall()
    return [{"id": r["id"], "to": r["to_email"], "subject": r["subject"], "body": r["body"], "link": r["link"],
             "sentAt": iso(r["created_at"])} for r in rows]


class SensorUpdate(BaseModel):
    inMaintenance: bool


@router.patch("/sensors/{sensor_id}")
def update_sensor(sensor_id: str, body: SensorUpdate, request: Request, admin: User = Depends(require("admin"))) -> dict:
    now = rt(request).now()
    with connection() as conn, conn.transaction():
        row = conn.execute("UPDATE sensors SET in_maintenance = %s WHERE sensor_id = %s RETURNING sensor_id",
                           (body.inMaintenance, sensor_id)).fetchone()
        if not row:
            raise ApiError(404, "not_found", "No such sensor.")
        wf.audit(conn, now, sensor_id, admin.user_id, admin.role,
                 "maintenance on" if body.inMaintenance else "maintenance off")
    return {"sensorId": sensor_id, "inMaintenance": body.inMaintenance}
