"""Account rules shared by the sign-in, profile and admin routes.

Follows NIST SP 800-63B for passwords (length over complexity, block common passwords, no forced
periodic changes) and the OWASP Forgot Password Cheat Sheet for resets (same answer whether or not
the account exists, random single-use tokens stored only as a hash, short expiry, no automatic
sign-in after a reset, sign out other sessions).
"""
from __future__ import annotations

import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

import psycopg

from .api.errors import ApiError

PASSWORD_MIN = 8
PASSWORD_MAX = 128
RESET_TTL = timedelta(minutes=30)
INVITE_TTL = timedelta(days=3)
MAX_RESET_REQUESTS = 3          # per account per 15 minutes, so nobody can flood an inbox
LOCK_AFTER = 5                  # failed sign-ins in a row
LOCK_FOR = timedelta(minutes=15)

# A short list of the most common passwords (NIST: block known-bad choices). A real deployment
# would also check a breached-password list such as Have I Been Pwned's k-anonymity API.
COMMON = {
    "password", "password1", "password123", "12345678", "123456789", "1234567890", "qwerty123",
    "qwertyuiop", "11111111", "00000000", "abc12345", "iloveyou", "letmein1", "welcome1",
    "admin123", "football", "sunshine", "princess", "monkey123", "passw0rd", "accra123",
    "ghana123", "demo1234", "changeme",
}


def now() -> datetime:
    """Security times use the real clock, never the simulator's (which jumps around in demos)."""
    return datetime.now(timezone.utc)


def demo_accounts_protected() -> bool:
    """The shared demo accounts (…@demo.sca) keep their password on the public demo server,
    so nobody can lock the class out. Set SCA_PROTECT_DEMO_ACCOUNTS=false to allow it."""
    return os.environ.get("SCA_PROTECT_DEMO_ACCOUNTS", "true").lower() != "false"


def is_demo(email: str) -> bool:
    return email.lower().endswith("@demo.sca")


def public_url() -> str:
    """Base address for links in emails. Never taken from the request's Host header (OWASP)."""
    return os.environ.get("SCA_PUBLIC_URL", "http://localhost:5173").rstrip("/")


def check_new_password(password: str, *, email: str = "", name: str = "") -> None:
    """Raise a clear, specific error when a new password is not acceptable."""
    if len(password) < PASSWORD_MIN:
        raise ApiError(400, "bad_request", f"Use at least {PASSWORD_MIN} characters. A short phrase is easiest to remember.")
    if len(password) > PASSWORD_MAX:
        raise ApiError(400, "bad_request", f"Use at most {PASSWORD_MAX} characters.")
    low = password.lower()
    if low in COMMON or len(set(low)) <= 2:
        raise ApiError(400, "bad_request", "That password is too common or easy to guess. Try a short phrase instead.")
    local = email.split("@")[0].lower()
    if (local and len(local) >= 4 and local in low) or (name and name.lower().replace(" ", "") == low.replace(" ", "")):
        raise ApiError(400, "bad_request", "Don't use your name or email in your password.")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token(conn: psycopg.Connection, user_id: str, purpose: str) -> str:
    """Create a single-use link token. Earlier unused tokens for the account stop working."""
    t = now()
    conn.execute("UPDATE password_tokens SET used_at = %s WHERE user_id = %s AND used_at IS NULL", (t, user_id))
    token = secrets.token_urlsafe(32)  # 256 bits from the OS's secure random source
    conn.execute(
        "INSERT INTO password_tokens (token_hash, user_id, purpose, created_at, expires_at) VALUES (%s, %s, %s, %s, %s)",
        (token_hash(token), user_id, purpose, t, t + (INVITE_TTL if purpose == "invite" else RESET_TTL)),
    )
    return token


def reset_link(token: str) -> str:
    return f"{public_url()}/#/reset?token={token}"


def send_email(conn: psycopg.Connection, to: str, subject: str, body: str, link: str | None = None) -> None:
    """SIMULATED: records the email instead of sending it (Amazon SES on AWS)."""
    conn.execute("INSERT INTO email_outbox (to_email, subject, body, link, created_at) VALUES (%s, %s, %s, %s, %s)",
                 (to, subject, body, link, now()))


def email_reset(conn: psycopg.Connection, user: dict, by_admin: bool = False) -> None:
    token = new_token(conn, user["user_id"], "reset")
    link = reset_link(token)
    why = "An administrator started a password reset for your account." if by_admin else \
        "Someone (hopefully you) asked to reset the password for your SmartCity Accra account."
    send_email(conn, user["email"], "Reset your SmartCity Accra password",
               f"Hello {user['name']},\n\n{why}\n\nOpen this link within 30 minutes to choose a new password:\n{link}\n\n"
               "The link works once. If you did not ask for this, ignore this email: your password has not changed.",
               link)


def email_invite(conn: psycopg.Connection, user: dict) -> None:
    token = new_token(conn, user["user_id"], "invite")
    link = reset_link(token)
    send_email(conn, user["email"], "You're invited to SmartCity Accra",
               f"Hello {user['name']},\n\nAn administrator created a SmartCity Accra account for you.\n\n"
               f"Open this link within 3 days to choose your password and sign in:\n{link}", link)
