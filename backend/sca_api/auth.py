"""Who is calling (data contract §6.1).

* Staff send `Authorization: Bearer <Cognito ID token>`. The token proves who
  they are; their role, zone and status come from the `users` table, which the
  admin API keeps in step with Cognito. A suspended account is refused at once,
  even if its token has not expired yet.
* Citizens do not log in. They send `X-Device-Id` (a random ID the app makes on
  first launch). Only a peppered hash of it is ever stored.
* In AUTH_MODE=dev, `Bearer dev:U-01` logs in as user U-01, for local work.
"""

import hashlib
import re
from typing import Any

import jwt
import psycopg
from fastapi import Request

from sca_core.access import Principal

from .errors import ApiError
from .settings import Settings

DEVICE_ID = re.compile(r"^[A-Za-z0-9-]{8,128}$")


def unauthorized(message: str) -> ApiError:
    return ApiError(401, message)


class CognitoVerifier:
    """Checks a Cognito ID token's signature, issuer, audience and expiry."""

    def __init__(self, region: str, user_pool_id: str, client_id: str, jwks_client: Any = None):
        self.issuer = f"https://cognito-idp.{region}.amazonaws.com/{user_pool_id}"
        self.client_id = client_id
        self.jwks = jwks_client or jwt.PyJWKClient(f"{self.issuer}/.well-known/jwks.json", cache_keys=True)

    def verify(self, token: str) -> dict[str, Any]:
        try:
            key = self.jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self.client_id,
                issuer=self.issuer,
                options={"require": ["exp", "iat", "sub", "token_use"]},
            )
        except jwt.PyJWTError as e:
            raise unauthorized(f"Invalid login token: {e}") from e
        if claims.get("token_use") != "id":
            raise unauthorized("Send the ID token, not the access token.")
        return claims


def hash_device(device_id: str, pepper: str) -> str:
    return hashlib.sha256(f"{pepper}:{device_id}".encode()).hexdigest()


def _staff(conn: psycopg.Connection, row: dict[str, Any] | None) -> Principal:
    if row is None:
        raise ApiError(403, "This login has no staff account. Ask an admin to invite you.")
    if row["status"] == "suspended":
        raise ApiError(403, "This account is suspended.")
    if row["status"] == "invited":
        conn.execute("UPDATE users SET status = 'active' WHERE user_id = %s", (row["user_id"],))
    return Principal(role=row["role"], user_id=row["user_id"], zone_id=row["zone_id"])


def resolve(
    request: Request,
    conn: psycopg.Connection,
    settings: Settings,
    verifier: CognitoVerifier | None,
) -> Principal:
    header = request.headers.get("authorization", "")
    if header:
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise unauthorized("Use 'Authorization: Bearer <token>'.")
        q = "SELECT user_id, role, zone_id, status, cognito_sub FROM users WHERE "

        if settings.auth_mode == "dev":
            if not token.startswith("dev:"):
                raise unauthorized("In dev mode, send 'Bearer dev:<userId>', e.g. 'Bearer dev:U-01'.")
            return _staff(conn, conn.execute(q + "user_id = %s", (token[4:],)).fetchone())

        assert verifier is not None
        claims = verifier.verify(token)
        row = conn.execute(q + "cognito_sub = %s", (claims["sub"],)).fetchone()
        if row is None and claims.get("email") and claims.get("email_verified"):
            # First login: link the Cognito user to the invited staff account.
            row = conn.execute(q + "lower(email) = lower(%s) AND cognito_sub IS NULL", (claims["email"],)).fetchone()
            if row is not None:
                conn.execute("UPDATE users SET cognito_sub = %s WHERE user_id = %s", (claims["sub"], row["user_id"]))
        return _staff(conn, row)

    device = request.headers.get("x-device-id")
    if device:
        if not DEVICE_ID.match(device):
            raise ApiError(400, "X-Device-Id must be 8-128 letters, digits or dashes.")
        return Principal(role="citizen", device_hash=hash_device(device, settings.device_pepper))

    raise unauthorized("Log in, or send X-Device-Id from the citizen app.")
