"""Signing in and looking after your own account: profile, password, forgotten password.

On AWS, Amazon Cognito would do these (sign-in, MFA, reset emails). The prototype runs them
itself with the same rules, so the screens and the flows are the real ones.
"""
from __future__ import annotations

import time
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from .. import accounts
from .. import workflow as wf
from ..db import connection
from .auth import User, check_password, current_user, hash_password, issue_token
from .common import iso, rt
from .errors import ApiError

router = APIRouter(tags=["account"])

# Hash of a throw-away password, checked when the email is unknown, so a wrong email takes as long
# as a wrong password and response times do not reveal which accounts exist.
_DUMMY_HASH = hash_password("not-a-real-password-0000")


def me_json(u: dict) -> dict:
    return {
        "id": u["user_id"], "name": u["name"], "email": u["email"], "role": u["role"], "zoneId": u["zone_id"],
        "phone": u["phone"], "jobTitle": u["job_title"], "language": u["language"], "mfa": u["mfa"],
        "status": u["status"], "lastActiveAt": iso(u["last_active_at"]),
        "passwordChangedAt": iso(u["password_changed_at"]),
        "demoAccount": accounts.is_demo(u["email"]),
        "passwordLocked": accounts.is_demo(u["email"]) and accounts.demo_accounts_protected(),
    }


def _load(conn, user_id: str) -> dict:
    u = conn.execute("SELECT * FROM users WHERE user_id = %s", (user_id,)).fetchone()
    if not u:
        raise ApiError(404, "not_found", "No such user.")
    return u


# ------------------------------------------------------------------ sign in
class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


@router.post("/auth/login")
def login(body: Login, request: Request) -> dict:
    """Sign in with email and password. Five wrong passwords in a row lock the account for
    15 minutes (shared demo accounts are exempt, so nobody can lock the class out of the demo)."""
    t = accounts.now()
    error: ApiError | None = None
    # The failed-attempt counter must be saved even though the request fails, so the error is
    # raised only after the transaction has committed.
    with connection() as conn, conn.transaction():
        u = conn.execute("SELECT * FROM users WHERE lower(email) = lower(%s)", (body.email.strip(),)).fetchone()
        ok = check_password(body.password, u["password_hash"] if u else _DUMMY_HASH) and u is not None
        if u and u["locked_until"] and u["locked_until"] > t:
            mins = max(1, round((u["locked_until"] - t).total_seconds() / 60))
            error = ApiError(423, "locked", f"Too many wrong passwords. Try again in {mins} min, or reset your password.")
        elif not ok:
            if u and not (accounts.is_demo(u["email"]) and accounts.demo_accounts_protected()):
                fails = u["failed_logins"] + 1
                locks = fails >= accounts.LOCK_AFTER
                conn.execute("UPDATE users SET failed_logins = %s, locked_until = %s WHERE user_id = %s",
                             (0 if locks else fails, t + accounts.LOCK_FOR if locks else None, u["user_id"]))
            # same message whether the email or the password is wrong, so emails cannot be probed
            error = ApiError(401, "unauthorized", "Incorrect email or password.")
        elif u["status"] == "invited":
            error = ApiError(401, "unauthorized", "Finish setting up your account first: use the link in your invitation email.")
        elif u["status"] != "active":
            error = ApiError(401, "unauthorized", "This account is suspended. Contact your administrator.")
        else:
            u = conn.execute(
                "UPDATE users SET failed_logins = 0, locked_until = NULL, last_active_at = %s WHERE user_id = %s RETURNING *",
                (rt(request).now(), u["user_id"])).fetchone()
    if error:
        raise error
    user = User(u["user_id"], u["name"], u["role"], u["zone_id"])
    return {"token": issue_token(user, u["token_version"]), "user": me_json(u)}


# ------------------------------------------------------------------ your profile
@router.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    with connection() as conn:
        return me_json(_load(conn, user.user_id))


class ProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    phone: str | None = Field(default=None, max_length=20)
    jobTitle: str | None = Field(default=None, max_length=80)
    language: Literal["en", "tw", "ga"] | None = None


@router.patch("/me")
def update_me(body: ProfileUpdate, request: Request, user: User = Depends(current_user)) -> dict:
    """Change your own name, phone, job title and alert language. Email, role and zone are
    set by an administrator, because they decide what you may see."""
    fields: dict[str, object] = {}
    if body.name is not None:
        fields["name"] = " ".join(body.name.split())
    if body.phone is not None:
        phone = body.phone.strip()
        digits = phone.replace(" ", "").lstrip("+")
        if phone and (not digits.isdigit() or not 9 <= len(digits) <= 15):
            raise ApiError(400, "bad_request", "Enter a phone number like +233 24 123 4567.")
        fields["phone"] = phone or None
    if body.jobTitle is not None:
        fields["job_title"] = body.jobTitle.strip() or None
    if body.language is not None:
        fields["language"] = body.language
    if not fields:
        raise ApiError(400, "bad_request", "Nothing to change.")
    with connection() as conn, conn.transaction():
        sets = ", ".join(f"{k} = %s" for k in fields)
        u = conn.execute(f"UPDATE users SET {sets} WHERE user_id = %s RETURNING *", (*fields.values(), user.user_id)).fetchone()
        wf.audit(conn, rt(request).now(), user.user_id, user.user_id, user.role, "profile updated",
                 {"fields": sorted(body.model_dump(exclude_none=True))})
    return me_json(u)


class PasswordChange(BaseModel):
    currentPassword: str = Field(max_length=200)
    newPassword: str = Field(max_length=200)


@router.post("/me/password")
def change_password(body: PasswordChange, request: Request, user: User = Depends(current_user)) -> dict:
    """Change your password. Every other signed-in session is signed out; this one gets a new token."""
    with connection() as conn, conn.transaction():
        u = _load(conn, user.user_id)
        if accounts.is_demo(u["email"]) and accounts.demo_accounts_protected():
            raise ApiError(409, "conflict", "This is a shared demo account, so its password stays demo1234. "
                                            "Ask an admin to invite you to try changing a password.")
        if not check_password(body.currentPassword, u["password_hash"]):
            raise ApiError(400, "bad_request", "Your current password is not right.")
        if body.newPassword == body.currentPassword:
            raise ApiError(400, "bad_request", "Choose a password different from your current one.")
        accounts.check_new_password(body.newPassword, email=u["email"], name=u["name"])
        u = conn.execute(
            """UPDATE users SET password_hash = %s, password_changed_at = %s, token_version = token_version + 1
               WHERE user_id = %s RETURNING *""",
            (hash_password(body.newPassword), accounts.now(), user.user_id)).fetchone()
        conn.execute("UPDATE password_tokens SET used_at = %s WHERE user_id = %s AND used_at IS NULL",
                     (accounts.now(), user.user_id))
        accounts.send_email(conn, u["email"], "Your SmartCity Accra password was changed",
                            f"Hello {u['name']},\n\nYour password was just changed and other devices were signed out.\n"
                            "If this wasn't you, contact your administrator straight away.")
        wf.audit(conn, rt(request).now(), user.user_id, user.user_id, user.role, "password changed")
    rt(request).forget_user(user.user_id)
    fresh = User(u["user_id"], u["name"], u["role"], u["zone_id"])
    return {"token": issue_token(fresh, u["token_version"]), "user": me_json(u)}


# ------------------------------------------------------------------ forgotten password
class Forgot(BaseModel):
    email: str = Field(max_length=200)


FORGOT_MESSAGE = ("If an account exists for that email, we've sent a link to reset the password. "
                  "It works once and expires in 30 minutes.")


@router.post("/auth/forgot")
def forgot(body: Forgot, request: Request) -> dict:
    """Always gives the same answer and takes about the same time, so it cannot be used to find
    out which emails have accounts (OWASP)."""
    started = time.monotonic()
    t = accounts.now()
    with connection() as conn, conn.transaction():
        u = conn.execute("SELECT * FROM users WHERE lower(email) = lower(%s)", (body.email.strip(),)).fetchone()
        if u and u["status"] == "active" and not (accounts.is_demo(u["email"]) and accounts.demo_accounts_protected()):
            recent = conn.execute(
                "SELECT count(*) AS n FROM password_tokens WHERE user_id = %s AND purpose = 'reset' AND created_at > %s",
                (u["user_id"], t - accounts.timedelta(minutes=15))).fetchone()["n"]
            if recent < accounts.MAX_RESET_REQUESTS:
                accounts.email_reset(conn, u)
                wf.audit(conn, rt(request).now(), u["user_id"], u["user_id"], u["role"], "password reset requested")
    time.sleep(max(0.0, 0.4 - (time.monotonic() - started)))  # even out the response time
    return {"message": FORGOT_MESSAGE}


def _valid_token(conn, token: str) -> dict:
    row = conn.execute(
        """SELECT t.*, u.email, u.name, u.status FROM password_tokens t JOIN users u USING (user_id)
           WHERE t.token_hash = %s""", (accounts.token_hash(token),)).fetchone()
    if not row or row["used_at"] is not None or row["expires_at"] <= accounts.now() or row["status"] == "suspended":
        raise ApiError(400, "invalid_token", "This link has expired or was already used. Ask for a new one.")
    return row


@router.get("/auth/reset/{token}")
def check_reset(token: str) -> dict:
    """Lets the reset page say whose password it is and whether the link still works."""
    with connection() as conn:
        row = _valid_token(conn, token)
    return {"purpose": row["purpose"], "email": row["email"], "name": row["name"], "expiresAt": iso(row["expires_at"])}


class Reset(BaseModel):
    token: str = Field(max_length=200)
    newPassword: str = Field(max_length=200)


@router.post("/auth/reset")
def reset(body: Reset, request: Request) -> dict:
    """Set a new password with a one-time link. The person then signs in as usual (no automatic
    sign-in, OWASP), and every existing session is signed out."""
    with connection() as conn, conn.transaction():
        row = _valid_token(conn, body.token)
        accounts.check_new_password(body.newPassword, email=row["email"], name=row["name"])
        u = conn.execute(
            """UPDATE users SET password_hash = %s, password_changed_at = %s, token_version = token_version + 1,
                   failed_logins = 0, locked_until = NULL,
                   status = CASE WHEN status = 'invited' THEN 'active' ELSE status END
               WHERE user_id = %s RETURNING *""",
            (hash_password(body.newPassword), accounts.now(), row["user_id"])).fetchone()
        conn.execute("UPDATE password_tokens SET used_at = %s WHERE user_id = %s AND used_at IS NULL",
                     (accounts.now(), row["user_id"]))
        accounts.send_email(conn, u["email"], "Your SmartCity Accra password was set",
                            f"Hello {u['name']},\n\nYour password was just set. You can now sign in.\n"
                            "If this wasn't you, contact your administrator straight away.")
        wf.audit(conn, rt(request).now(), u["user_id"], u["user_id"], u["role"],
                 "account activated" if row["purpose"] == "invite" else "password reset")
    rt(request).forget_user(u["user_id"])
    return {"ok": True, "email": u["email"]}
