"""Who is calling, and are they allowed to?

Staff send ``Authorization: Bearer <token>``. Locally the token is a JWT
(JSON Web Token) signed by this API after a password login. On AWS the same
API also accepts an ID token signed by Amazon Cognito (when ``COGNITO_USER_POOL_ID``
is set). A Cognito user is matched to a staff account by verified email; the role
(``ama``, ``nadmo``, ``collector``, ``admin``) and zone always come from our ``users``
table, so a suspended account is refused at once.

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

from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends, Header, Request

from ..config import get_settings
from ..db import connection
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


class CognitoVerifier:
    """Checks a Cognito ID token's signature, issuer, audience and expiry.

    From Alice's ``backend/initial`` branch (sca_api/auth.py).
    """

    def __init__(self, region: str, user_pool_id: str, client_id: str, jwks_client: Any = None):
        self.issuer = f"https://cognito-idp.{region}.amazonaws.com/{user_pool_id}"
        self.client_id = client_id
        self.jwks = jwks_client or jwt.PyJWKClient(f"{self.issuer}/.well-known/jwks.json", cache_keys=True)

    def verify(self, token: str) -> dict[str, Any]:
        try:
            key = self.jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256"], audience=self.client_id, issuer=self.issuer,
                                options={"require": ["exp", "iat", "sub", "token_use"]})
        except jwt.PyJWTError as e:
            raise ApiError(401, "unauthorized", "Your session has expired. Log in again.") from e
        if claims.get("token_use") != "id":
            raise ApiError(401, "unauthorized", "Send the Cognito ID token, not the access token.")
        return claims


@lru_cache(maxsize=1)
def cognito_verifier() -> CognitoVerifier | None:
    s = get_settings()
    if not s.cognito_user_pool_id:
        return None
    return CognitoVerifier(s.cognito_region, s.cognito_user_pool_id, s.cognito_client_id)


def _cognito_user(claims: dict[str, Any]) -> User:
    if not (claims.get("email") and claims.get("email_verified") in (True, "true")):
        raise ApiError(401, "unauthorized", "Your Cognito email is not verified.")
    with connection() as conn:
        row = conn.execute("SELECT user_id, name, role, zone_id, status FROM users WHERE lower(email) = lower(%s)",
                           (claims["email"],)).fetchone()
    if row is None:
        raise ApiError(403, "forbidden", "This login has no staff account. Ask an admin to invite you.")
    if row["status"] == "suspended":
        raise ApiError(401, "unauthorized", "This account is not active.")
    return User(row["user_id"], row["name"], row["role"], row["zone_id"])


def current_user(request: Request, authorization: str | None = Header(default=None)) -> User:
    if not authorization or not authorization.startswith("Bearer "):
        raise ApiError(401, "unauthorized", "Log in first.")
    verifier = cognito_verifier()
    if verifier is not None:
        try:
            alg = jwt.get_unverified_header(authorization[7:]).get("alg")
        except jwt.PyJWTError as e:
            raise ApiError(401, "unauthorized", "Log in first.") from e
        if alg == "RS256":
            return _cognito_user(verifier.verify(authorization[7:]))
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
