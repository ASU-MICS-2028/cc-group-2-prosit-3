"""Logins, staff accounts and sensor maintenance."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from .. import workflow as wf
from ..db import connection
from .auth import User, check_password, current_user, issue_token, require
from .common import iso, rt
from .errors import ApiError

router = APIRouter(tags=["admin"])


class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


@router.post("/auth/login")
def login(body: Login, request: Request) -> dict:
    """Local demo login. On AWS, Cognito handles sign-in (with MFA) and issues the token."""
    with connection() as conn:
        u = conn.execute("SELECT * FROM users WHERE lower(email) = lower(%s)", (body.email,)).fetchone()
    # same error whether the email or the password is wrong, so emails cannot be probed
    if not u or not check_password(body.password, u["password_hash"]):
        raise ApiError(401, "unauthorized", "Wrong email or password.")
    if u["status"] != "active":
        raise ApiError(401, "unauthorized", "This account is not active.")
    user = User(u["user_id"], u["name"], u["role"], u["zone_id"])
    return {"token": issue_token(user), "user": _me(user)}


def _me(u: User) -> dict:
    return {"id": u.user_id, "name": u.name, "role": u.role, "zoneId": u.zone_id}


@router.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    return _me(user)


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
    return {"id": u["user_id"], "name": u["name"], "email": u["email"], "role": u["role"],
            "zone": u["zone_id"] or "all", "status": u["status"], "mfa": u["mfa"],
            "lastActiveAt": iso(u["last_active_at"])}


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
