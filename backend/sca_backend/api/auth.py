"""Who is calling, and are they allowed to?

Staff send ``Authorization: Bearer <token>``. Locally the token is a JWT
(JSON Web Token) signed by this API after a password login. On AWS the same
code would instead check a token signed by Cognito; either way the token
carries the user's role (``ama``, ``nadmo``, ``collector``, ``admin``) and zone.

Citizens never log in. Their app sends a random ``X-Device-Id``; we store only
a salted hash of it, so reports can be tracked by the phone that made them
without the platform knowing whose phone it is.

Every route declares the roles it allows (``require(...)``). Hiding a button in
the browser is not security; this is.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, Header, Request

from ..config import get_settings
from .errors import ApiError

TOKEN_HOURS = 12


@dataclass(frozen=True)
class User:
    user_id: str
    name: str
    role: str
    zone_id: str | None  # None = all zones

    def can_see_zone(self, zone_id: str) -> bool:
        return self.zone_id is None or self.zone_id == zone_id


# ------------------------------------------------------------------ passwords (scrypt, stdlib)
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def check_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        return False
    _, salt_b64, digest_b64 = stored.split("$")
    digest = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), n=2**14, r=8, p=1)
    return hmac.compare_digest(digest, base64.b64decode(digest_b64))


# ------------------------------------------------------------------ tokens
def issue_token(user: User, version: int = 0) -> str:
    now = datetime.now(timezone.utc)
    # "ver" is the account's token version: a password change raises it, which signs out every
    # session that was signed in before the change.
    claims = {"sub": user.user_id, "name": user.name, "role": user.role, "zone": user.zone_id, "ver": version,
              "iat": now, "exp": now + timedelta(hours=TOKEN_HOURS)}
    return jwt.encode(claims, get_settings().jwt_secret, algorithm="HS256")


def current_user(request: Request, authorization: str | None = Header(default=None)) -> User:
    if not authorization or not authorization.startswith("Bearer "):
        raise ApiError(401, "unauthorized", "Log in first.")
    try:
        claims = jwt.decode(authorization[7:], get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as e:
        raise ApiError(401, "unauthorized", "Your session has expired. Log in again.") from e
    # Suspension takes effect immediately, even for tokens issued before it.
    status, version = request.app.state.user_state(claims["sub"])
    if status != "active":
        raise ApiError(401, "unauthorized", "This account is not active.")
    if claims.get("ver", 0) != version:
        raise ApiError(401, "unauthorized", "Your password was changed. Sign in again.")
    return User(claims["sub"], claims["name"], claims["role"], claims.get("zone"))


def require(*roles: str):
    """Route dependency: only these roles may call the route."""
    def check(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise ApiError(403, "forbidden", "Your role cannot do this.")
        return user
    return check


# ------------------------------------------------------------------ citizens
def device_hash(x_device_id: str | None = Header(default=None)) -> str:
    if not x_device_id or not (8 <= len(x_device_id) <= 128):
        raise ApiError(400, "bad_request", "The app must send an X-Device-Id header.")
    key = get_settings().jwt_secret.encode()
    return hmac.new(key, x_device_id.encode(), hashlib.sha256).hexdigest()
