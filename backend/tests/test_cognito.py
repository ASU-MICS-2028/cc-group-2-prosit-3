"""Cognito login (AWS): ID tokens signed by a key we make here, checked like Cognito's would be."""
from __future__ import annotations

import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from sca_backend.api import auth
from test_api import api, login  # noqa: F401  (fixture and helper)

POOL, CLIENT, REGION = "eu-west-1_TEST", "client-123", "eu-west-1"
ISSUER = f"https://cognito-idp.{REGION}.amazonaws.com/{POOL}"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeJwks:
    def get_signing_key_from_jwt(self, token):
        return SimpleNamespace(key=KEY.public_key())


def id_token(email="ama1@demo.sca", verified=True, use="id", aud=CLIENT, key=KEY, exp_in=600):
    now = int(time.time())
    claims = {"sub": "cog-1", "email": email, "email_verified": verified, "token_use": use,
              "aud": aud, "iss": ISSUER, "iat": now, "exp": now + exp_in}
    return jwt.encode(claims, key, algorithm="RS256")


@pytest.fixture
def cognito(monkeypatch):
    v = auth.CognitoVerifier(REGION, POOL, CLIENT, jwks_client=FakeJwks())
    monkeypatch.setattr(auth, "cognito_verifier", lambda: v)


def me(api, token):
    return api.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})


def test_cognito_token_maps_to_staff_account(api, cognito):
    r = me(api, id_token())
    assert r.status_code == 200, r.text
    assert r.json()["id"] == "U-01"


def test_local_login_still_works_with_cognito_on(api, cognito):
    assert api.get("/api/v1/me", headers=login(api, "ama1@demo.sca")).status_code == 200


@pytest.mark.parametrize("token_kwargs,status", [
    ({"use": "access"}, 401),
    ({"aud": "someone-else"}, 401),
    ({"exp_in": -10}, 401),
    ({"verified": False}, 401),
    ({"email": "stranger@example.org"}, 403),
    ({"email": "eastlegon2@demo.sca"}, 401),  # suspended
])
def test_bad_cognito_tokens_are_refused(api, cognito, token_kwargs, status):
    assert me(api, id_token(**token_kwargs)).status_code == status


def test_token_signed_by_another_key_is_refused(api, cognito):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert me(api, id_token(key=other)).status_code == 401
