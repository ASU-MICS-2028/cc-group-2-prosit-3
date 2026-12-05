"""The production login path, with a locally made key standing in for Cognito's."""

import time
from types import SimpleNamespace

import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from sca_api.app import create_app
from sca_api.auth import CognitoVerifier
from sca_api.settings import Settings
from tests.conftest import DEMO_NOW

REGION, POOL, CLIENT = "eu-west-1", "eu-west-1_TEST", "client123"
ISSUER = f"https://cognito-idp.{REGION}.amazonaws.com/{POOL}"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeJwks:
    def get_signing_key_from_jwt(self, token):
        return SimpleNamespace(key=KEY.public_key())


def token(key=KEY, **overrides):
    now = int(time.time())
    claims = {
        "sub": "sub-ama-1",
        "iss": ISSUER,
        "aud": CLIENT,
        "token_use": "id",
        "iat": now,
        "exp": now + 3600,
        "email": "ama1@example.org",
        "email_verified": True,
        "cognito:groups": ["ama"],
    }
    claims.update(overrides)
    return jwt.encode(claims, key, algorithm="RS256")


@pytest.fixture
def client(demo_db_url):
    app = create_app(
        Settings(
            database_url=demo_db_url,
            auth_mode="cognito",
            clock=lambda: DEMO_NOW,
            cognito_region=REGION,
            cognito_user_pool_id=POOL,
            cognito_client_id=CLIENT,
            device_pepper="test-pepper-0123456789abcdef0123456789",
        )
    )
    app.state.verifier = CognitoVerifier(REGION, POOL, CLIENT, jwks_client=FakeJwks())
    with TestClient(app) as c:
        yield c
    app.state.pool.close()


def get(client, tok):
    return client.get("/api/v1/sensors", headers={"Authorization": f"Bearer {tok}"})


def test_first_login_links_account_by_email(client, demo_db_url):
    assert get(client, token()).status_code == 200
    with psycopg.connect(demo_db_url) as c:
        assert c.execute("SELECT cognito_sub FROM users WHERE user_id = 'U-01'").fetchone()[0] == "sub-ama-1"
    # Later logins match by sub, even if the email changes.
    assert get(client, token(email="new@example.org")).status_code == 200


def test_invited_user_becomes_active_on_first_login(client, demo_db_url):
    r = get(client, token(sub="sub-nadmo-2", email="nadmo2@example.org"))
    assert r.status_code == 200
    with psycopg.connect(demo_db_url) as c:
        assert c.execute("SELECT status FROM users WHERE user_id = 'U-04'").fetchone()[0] == "active"


@pytest.mark.parametrize(
    "bad",
    [
        {"exp": int(time.time()) - 10},
        {"aud": "another-app"},
        {"iss": "https://evil.example.com"},
        {"token_use": "access"},
    ],
)
def test_bad_tokens_are_401(client, bad):
    assert get(client, token(**bad)).status_code == 401


def test_wrong_signature_is_401(client):
    assert get(client, token(key=OTHER_KEY)).status_code == 401


def test_unverified_email_does_not_link(client):
    assert get(client, token(email_verified=False)).status_code == 403


def test_unknown_person_is_403(client):
    assert get(client, token(sub="sub-x", email="stranger@example.org")).status_code == 403


def test_dev_tokens_refused_in_cognito_mode(client):
    assert get(client, "dev:U-01").status_code == 401


def test_dev_mode_refuses_to_run_in_lambda(monkeypatch):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "sca-api")
    with pytest.raises(RuntimeError):
        Settings(database_url="postgresql://x", auth_mode="dev")


def test_dev_mode_allows_the_default_pepper():
    assert Settings(database_url="postgresql://x", auth_mode="dev").device_pepper


def test_cognito_mode_refuses_the_default_pepper():
    with pytest.raises(RuntimeError, match="DEVICE_ID_PEPPER"):
        Settings(database_url="postgresql://x", auth_mode="cognito")
