import pytest

from tests.conftest import ADMIN, AMA, as_user


class FakeIdentity:
    def __init__(self):
        self.calls = []

    def invite(self, email, name, role, zone_id):
        self.calls.append(("invite", email, role, zone_id))

    def set_enabled(self, email, enabled):
        self.calls.append(("enabled", email, enabled))


@pytest.fixture
def idp(api):
    fake = FakeIdentity()
    api.app.state.identity = fake
    return fake


H = as_user(ADMIN)


def test_list_users(api):
    users = api.get("/api/v1/users", headers=H).json()
    assert len(users) == 9 and users[0] == {
        "id": "U-01",
        "name": "AMA Officer 1",
        "email": "ama1@example.org",
        "role": "ama",
        "zone": "all",
        "status": "active",
        "createdAt": users[0]["createdAt"],
    }
    assert api.get("/api/v1/users", headers=as_user(AMA)).status_code == 403


def test_invite(api, idp):
    r = api.post(
        "/api/v1/users",
        json={"name": "Team Makola 3", "email": "c10@example.org", "role": "collector", "zone": "makola"},
        headers=H,
    )
    assert r.status_code == 201
    assert r.json()["id"] == "U-10" and r.json()["status"] == "invited"
    assert idp.calls == [("invite", "c10@example.org", "collector", "makola")]


def test_invite_rules(api, idp):
    body = {"name": "X Y", "email": "x@example.org", "role": "collector", "zone": "all"}
    assert api.post("/api/v1/users", json=body, headers=H).status_code == 400
    body = {"name": "X Y", "email": "AMA1@example.org", "role": "ama"}
    assert api.post("/api/v1/users", json=body, headers=H).status_code == 409
    body = {"name": "X Y", "email": "not-an-email", "role": "ama"}
    assert api.post("/api/v1/users", json=body, headers=H).status_code == 400
    assert idp.calls == []


def test_suspend_takes_effect_at_once(api, idp):
    r = api.patch("/api/v1/users/U-05", json={"status": "suspended"}, headers=H)
    assert r.json()["status"] == "suspended"
    assert idp.calls == [("enabled", "collector5@example.org", False)]
    # The collector's next request is refused, even with a still-valid token.
    assert api.get("/api/v1/collector/route", headers=as_user("U-05")).status_code == 403
    r = api.patch("/api/v1/users/U-05", json={"status": "active"}, headers=H)
    assert r.json()["status"] == "active"
    audit = api.get("/api/v1/audit?subject=U-05", headers=H).json()
    assert [a["action"] for a in audit] == ["reactivate", "suspend"]


def test_admin_cannot_suspend_self(api, idp):
    assert api.patch(f"/api/v1/users/{ADMIN}", json={"status": "suspended"}, headers=H).status_code == 403


def test_invited_cannot_be_forced_active(api, idp):
    assert api.patch("/api/v1/users/U-04", json={"status": "active"}, headers=H).status_code == 400


def test_maintenance(api):
    r = api.patch("/api/v1/sensors/DL-EL-03", json={"inMaintenance": True}, headers=H)
    assert r.json() == {"sensorId": "DL-EL-03", "inMaintenance": True}
    s = api.get("/api/v1/sensors?zone=east-legon&type=drain", headers=as_user(AMA)).json()
    assert {x["sensorId"]: x["health"] for x in s}["DL-EL-03"] == "maintenance"
    assert api.patch("/api/v1/sensors/DL-EL-03", json={"inMaintenance": True}, headers=as_user(AMA)).status_code == 403
    assert api.patch("/api/v1/sensors/XX-EL-03", json={"inMaintenance": True}, headers=H).status_code == 404


class BrokenIdentity(FakeIdentity):
    def invite(self, email, name, role, zone_id):
        raise RuntimeError("Cognito is down")


def test_failed_cognito_invite_leaves_no_account(api):
    from fastapi.testclient import TestClient

    api.app.state.identity = BrokenIdentity()
    r = TestClient(api.app, raise_server_exceptions=False).post(
        "/api/v1/users", json={"name": "New Officer", "email": "new@example.org", "role": "ama"}, headers=H
    )
    assert r.status_code == 500 and r.json()["error"]["code"] == "server_error"
    assert all(u["email"] != "new@example.org" for u in api.get("/api/v1/users", headers=H).json())
