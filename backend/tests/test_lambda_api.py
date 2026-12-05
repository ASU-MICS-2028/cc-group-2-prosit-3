"""The API through its Lambda entry point, with an API Gateway HTTP API (v2) event."""

import json

import pytest

from sca_api import app as app_module


def event(path, headers=None, query=""):
    return {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": path,
        "rawQueryString": query,
        "headers": {"host": "api.example.org", **(headers or {})},
        "requestContext": {
            "http": {"method": "GET", "path": path, "protocol": "HTTP/1.1", "sourceIp": "1.2.3.4",
                     "userAgent": "test"},
            "requestId": "r1", "stage": "$default", "routeKey": "$default", "accountId": "1", "apiId": "a",
            "domainName": "api.example.org", "domainPrefix": "api", "time": "x", "timeEpoch": 0,
        },
        "isBase64Encoded": False,
    }  # fmt: skip


class Context:
    aws_request_id = "r1"
    function_name = "sca-api"
    memory_limit_in_mb = 512
    invoked_function_arn = "arn:aws:lambda:eu-west-1:1:function:sca-api"


@pytest.fixture
def lambda_env(demo_db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", demo_db_url)
    monkeypatch.setenv("AUTH_MODE", "dev")
    monkeypatch.setattr(app_module, "_lambda_handler", None)
    yield
    if app_module._lambda_handler is not None:
        app_module._lambda_handler.app.state.pool.close()


def test_lambda_handler_serves_the_api(lambda_env):
    r = app_module.handler(event("/api/v1/sensors", {"authorization": "Bearer dev:U-05"}), Context())
    assert r["statusCode"] == 200
    assert {s["type"] for s in json.loads(r["body"])} == {"bin"}

    r = app_module.handler(event("/api/v1/sensors", query="zone=east-legon",
                                 headers={"authorization": "Bearer dev:U-05"}), Context())  # fmt: skip
    assert r["statusCode"] == 403 and json.loads(r["body"])["error"]["code"] == "forbidden"

    # The same container reuses the app (and its database pool).
    first = app_module._lambda_handler
    app_module.handler(event("/api/v1/health"), Context())
    assert app_module._lambda_handler is first
