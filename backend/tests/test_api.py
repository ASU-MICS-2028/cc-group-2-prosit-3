"""End-to-end API tests: real FastAPI app, real PostgreSQL (the test database)."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from sca_backend import workflow as wf
from sca_backend.rules import draft_messages

T0 = datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc)


@pytest.fixture
def api(clean_db, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", clean_db)
    from sca_backend.api.app import create_app
    from sca_backend.db import close_pool

    close_pool()
    app = create_app(publish_commands=False)
    with TestClient(app) as client:
        client.db = clean_db
        client.app_ref = app
        set_time(client, T0)
        yield client
    close_pool()


def set_time(client, t: datetime) -> None:
    with psycopg.connect(client.db, autocommit=True) as conn:
        conn.execute("""INSERT INTO sim_clock (id, ts, speed, updated_at) VALUES (1, %s, 1, now())
                        ON CONFLICT (id) DO UPDATE SET ts = EXCLUDED.ts, speed = 1, updated_at = now()""", (t,))
    client.app_ref.state.rt._clock_checked = 0.0


def login(client, email: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": "demo1234"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def add_reading(db, sensor_id, ts, value):
    with psycopg.connect(db, autocommit=True) as conn:
        conn.execute("INSERT INTO readings (sensor_id, ts, value, battery) VALUES (%s, %s, %s, 80)", (sensor_id, ts, value))
        conn.execute("""INSERT INTO latest_readings (sensor_id, ts, value, received_at) VALUES (%s, %s, %s, %s)
                        ON CONFLICT (sensor_id) DO UPDATE SET ts = EXCLUDED.ts, value = EXCLUDED.value""",
                     (sensor_id, ts, value, ts))
        conn.execute("UPDATE sensors SET last_seen_at = %s, battery = 80 WHERE sensor_id = %s", (ts, sensor_id))


def suggest(db, kind="flood", zone="makola", severity="danger", scope_plan=None, now=T0):
    with psycopg.connect(db) as conn, conn.transaction():
        from psycopg.rows import dict_row
        conn.row_factory = dict_row
        trig = {"sensorId": "DL-MK-02" if kind == "flood" else "BF-MK-01", "value": 89, "limit": 80, "unit": "percent"}
        return wf.create_suggestion(
            conn, kind=kind, zone_id=zone, title=f"{kind} in {zone}", severity=severity, trigger=trig,
            evidence="DL-MK-02 at 89%", confidence=0.8, source="test", now=now,
            draft=draft_messages(kind, severity, zone="Makola Market", value=48, evidence="3 bins full", time="18:00"),
            audience={"label": "Residents and traders", "count": 1240, "isPublic": kind != "waste"},
            plan=scope_plan,
        )


# ------------------------------------------------------------------ logins and access
def test_login_and_me(api):
    h = login(api, "ama1@demo.sca")
    me = api.get("/api/v1/me", headers=h).json()
    assert {k: me[k] for k in ("id", "name", "role", "zoneId")} == {"id": "U-01", "name": "AMA Officer 1", "role": "ama", "zoneId": None}
    assert me["email"] == "ama1@demo.sca" and me["passwordLocked"] is True
    bad = api.post("/api/v1/auth/login", json={"email": "ama1@demo.sca", "password": "nope"})
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "unauthorized"
    assert api.get("/api/v1/sensors").status_code == 401


def test_suspended_account_cannot_log_in(api):
    r = api.post("/api/v1/auth/login", json={"email": "eastlegon2@demo.sca", "password": "demo1234"})
    assert r.status_code == 401


def test_collector_sees_only_own_zone_bins(api):
    h = login(api, "makola1@demo.sca")
    r = api.get("/api/v1/sensors", headers=h)
    assert r.status_code == 200
    assert {s["type"] for s in r.json()} == {"bin"} and {s["zoneId"] for s in r.json()} == {"makola"}
    denied = api.get("/api/v1/sensors?type=drain", headers=h)
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "forbidden"
    assert api.get("/api/v1/sensors?zone=east-legon", headers=h).status_code == 403


def test_nadmo_sees_flood_data_only(api):
    h = login(api, "nadmo1@demo.sca")
    assert {s["type"] for s in api.get("/api/v1/sensors", headers=h).json()} == {"drain", "rain"}
    assert api.get("/api/v1/sensors?type=air", headers=h).status_code == 403


def test_sensor_health_and_status(api):
    add_reading(api.db, "DL-MK-02", T0 - timedelta(minutes=2), 89.0)
    add_reading(api.db, "BF-EL-04", T0 - timedelta(hours=2), 57.0)  # silent for 2 hours
    h = login(api, "ama1@demo.sca")
    sensors = {s["sensorId"]: s for s in api.get("/api/v1/sensors", headers=h).json()}
    assert sensors["DL-MK-02"]["latest"]["status"] == "danger" and sensors["DL-MK-02"]["health"] == "ok"
    assert sensors["BF-EL-04"]["health"] == "offline" and sensors["BF-EL-04"]["latest"]["value"] is None


def test_series_and_rule_based_flood_risk(api):
    for m in range(0, 120, 5):
        add_reading(api.db, "DL-MK-02", T0 - timedelta(minutes=120 - m), 40 + m / 3)
    h = login(api, "ama1@demo.sca")
    s = api.get("/api/v1/readings?sensorId=DL-MK-02&step=1h", headers=h).json()
    assert len(s["points"]) == 2 and s["unit"] == "percent"
    fr = api.get("/api/v1/zones/makola/flood-risk").json()  # public, no login
    assert fr["modelVersion"] == "rule-0" and fr["score"] > 40


# ------------------------------------------------------------------ approval workflow
def test_open_lock_approve_and_send(api):
    sid = suggest(api.db)
    a1, a2 = login(api, "ama1@demo.sca"), login(api, "ama2@demo.sca")
    pending = api.get("/api/v1/suggestions", headers=a1).json()
    assert [p["id"] for p in pending] == [sid] and pending[0]["audience"]["count"] == 1240
    assert api.post(f"/api/v1/suggestions/{sid}/actions", json={"action": "open"}, headers=a1).status_code == 200
    taken = api.post(f"/api/v1/suggestions/{sid}/actions", json={"action": "open"}, headers=a2)
    assert taken.status_code == 409  # another officer is reviewing it
    r = api.post(f"/api/v1/suggestions/{sid}/actions", headers=a1, json={
        "action": "approve", "scope": "zone", "copyNadmo": True,
        "messages": {"en": "AMA FLOOD ALERT: Makola now. Move goods off the ground.", "tw": "", "ga": ""}})
    assert r.status_code == 200 and r.json()["state"] == "sent"
    assert r.json()["delivery"]["total"] == 1240
    detail = api.get(f"/api/v1/suggestions/{sid}", headers=a1).json()
    assert [a["action"] for a in detail["audit"]] == ["suggested", "opened", "edited", "approved", "sent"]
    # citizens in Makola see it; NADMO sees it (copied) and acknowledges
    assert len(api.get("/api/v1/alerts?zone=makola").json()) == 1
    assert api.get("/api/v1/alerts?zone=east-legon").json() == []
    n = login(api, "nadmo1@demo.sca")
    alert = api.get("/api/v1/alerts", headers=n).json()[0]
    assert api.post(f"/api/v1/alerts/{alert['id']}/acknowledge", headers=n).status_code == 200
    assert api.post(f"/api/v1/alerts/{alert['id']}/acknowledge", headers=a1).status_code == 403


def test_city_wide_alert_needs_two_different_officers(api):
    sid = suggest(api.db)
    a1, a2 = login(api, "ama1@demo.sca"), login(api, "ama2@demo.sca")
    body = {"action": "approve", "scope": "all"}
    assert api.post(f"/api/v1/suggestions/{sid}/actions", json=body, headers=a1).json()["state"] == "waiting-second"
    same = api.post(f"/api/v1/suggestions/{sid}/actions", json=body, headers=a1)
    assert same.status_code == 409
    r = api.post(f"/api/v1/suggestions/{sid}/actions", json=body, headers=a2).json()
    assert r["state"] == "sent" and r["delivery"]["total"] == 860 + 1240  # both zones


def test_reject_needs_reason_and_audit_is_append_only(api):
    sid = suggest(api.db)
    a1 = login(api, "ama1@demo.sca")
    assert api.post(f"/api/v1/suggestions/{sid}/actions", json={"action": "reject"}, headers=a1).status_code == 400
    ok = api.post(f"/api/v1/suggestions/{sid}/actions", headers=a1,
                  json={"action": "reject", "reason": "False reading or faulty sensor"})
    assert ok.json()["state"] == "rejected"
    with psycopg.connect(api.db, autocommit=True) as conn, pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE audit_log SET who = 'someone else'")


def test_unreviewed_danger_escalates_to_nadmo_not_public(api):
    sid = suggest(api.db)
    a1 = login(api, "ama1@demo.sca")
    set_time(api, T0 + timedelta(minutes=11))
    assert api.get("/api/v1/suggestions", headers=a1).json() == []  # expired
    detail = api.get(f"/api/v1/suggestions/{sid}", headers=a1).json()
    assert detail["review"]["state"] == "expired"
    nadmo = api.get("/api/v1/alerts", headers=login(api, "nadmo1@demo.sca")).json()
    assert len(nadmo) == 1 and nadmo[0]["escalated"] is True
    assert api.get("/api/v1/alerts?zone=makola").json() == []  # not sent to the public


def test_duplicate_suggestions_are_merged_and_upgraded(api):
    first = suggest(api.db, severity="watch")
    assert suggest(api.db, severity="danger") is None
    h = login(api, "ama1@demo.sca")
    pending = api.get("/api/v1/suggestions", headers=h).json()
    assert len(pending) == 1 and pending[0]["id"] == first and pending[0]["severity"] == "danger"


# ------------------------------------------------------------------ waste tasks and collectors
def test_waste_approval_creates_task_closed_by_emptying(api):
    sid = suggest(api.db, kind="waste", severity="watch", scope_plan={"route": ["BF-MK-03", "BF-MK-01"]})
    a1 = login(api, "ama1@demo.sca")
    r = api.post(f"/api/v1/suggestions/{sid}/actions", json={"action": "approve"}, headers=a1).json()
    assert r["taskId"] and r["delivery"]["total"] == 6  # collectors, not the public
    c = login(api, "makola1@demo.sca")
    route = api.get("/api/v1/collector/route", headers=c).json()
    assert [s["sensorId"] for s in route["stops"][:2]] == ["BF-MK-03", "BF-MK-01"]
    assert len(route["tasks"]) == 1
    assert api.post("/api/v1/bins/BF-EL-01/emptied", headers=c).status_code == 403  # other zone
    api.post("/api/v1/bins/BF-MK-03/emptied", headers=c)
    assert len(api.get("/api/v1/collector/route", headers=c).json()["tasks"]) == 1
    api.post("/api/v1/bins/BF-MK-01/emptied", headers=c)
    assert api.get("/api/v1/collector/route", headers=c).json()["tasks"] == []


# ------------------------------------------------------------------ citizens
def test_citizen_reports_are_anonymous(api):
    dev = {"X-Device-Id": "3f9c-test-device-1234"}
    r = api.post("/api/v1/reports", headers=dev,
                 json={"kind": "drain", "zoneId": "makola", "place": "Kinbu Rd culvert", "note": "Sand and plastic"})
    assert r.status_code == 201 and r.json()["ref"].startswith("R-")
    assert len(api.get("/api/v1/reports/mine", headers=dev).json()) == 1
    assert api.get("/api/v1/reports/mine", headers={"X-Device-Id": "another-phone-5678"}).json() == []
    assert api.post("/api/v1/reports", json={"kind": "bin", "zoneId": "makola", "place": "x y"}).status_code == 400
    staff = api.get("/api/v1/reports", headers=login(api, "ama1@demo.sca")).json()
    assert "deviceHash" not in staff[0] and "device_hash" not in staff[0]
    with psycopg.connect(api.db) as conn:  # only a hash is stored
        assert conn.execute("SELECT device_hash FROM reports").fetchone()[0] != "3f9c-test-device-1234"


def test_admin_suspension_takes_effect_immediately(api):
    c = login(api, "makola1@demo.sca")
    assert api.get("/api/v1/me", headers=c).status_code == 200
    admin = login(api, "admin@demo.sca")
    assert api.patch("/api/v1/users/U-05", json={"status": "suspended"}, headers=admin).status_code == 200
    assert api.get("/api/v1/me", headers=c).status_code == 401
    assert api.get("/api/v1/users", headers=c).status_code == 401


def test_open_data_is_delayed_and_aggregated(api):
    add_reading(api.db, "AQ-MK-01", T0 - timedelta(minutes=30), 60.0)  # too recent to publish
    add_reading(api.db, "AQ-MK-01", T0 - timedelta(hours=2, minutes=10), 40.0)
    rows = api.get("/api/v1/open/hourly?days=1").json()["rows"]
    assert len(rows) == 1 and rows[0]["avg"] == 40.0 and "sensorId" not in rows[0]
    assert api.get("/api/v1/open/hourly?format=csv").text.startswith("hour,zoneId,type")


def test_open_daily_serves_the_batch_layer(api):
    """Rows written by `sca-mr load-db` come back through the open data API, filtered and as CSV."""
    import json as _json
    with psycopg.connect(api.db) as conn:
        for day, pm in (("2026-06-01", 22.5), ("2026-06-02", 12.0)):
            conn.execute("INSERT INTO zone_daily_stats (zone_id, day, stats, pm25_mean) VALUES (%s, %s, %s, %s) "
                         "ON CONFLICT DO NOTHING",
                         ("makola", day, _json.dumps({"pm25_mean": pm, "pm25_over_who24h": pm > 15, "uptime": 0.998}), pm))
    rows = api.get("/api/v1/open/daily?zone=makola&start=2026-06-02").json()["rows"]
    assert [r["day"] for r in rows] == ["2026-06-02"] and rows[0]["pm25_over_who24h"] is False
    assert api.get("/api/v1/open/daily?format=csv").text.startswith("day,zoneId,pm25_mean")
