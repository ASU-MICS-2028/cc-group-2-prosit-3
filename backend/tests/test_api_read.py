import psycopg
import pytest

from tests.conftest import ADMIN, AMA, CITIZEN, DEMO_NOW, MK_COLLECTOR, NADMO, SUSPENDED, as_user


def error_code(r):
    return r.json()["error"]["code"]


# --------------------------------------------------------------- logins ----


def test_no_login_is_401(api):
    r = api.get("/api/v1/sensors")
    assert r.status_code == 401 and error_code(r) == "unauthorized"


def test_unknown_user_is_403(api):
    assert api.get("/api/v1/sensors", headers=as_user("U-99")).status_code == 403


def test_suspended_user_is_403(api):
    r = api.get("/api/v1/sensors", headers=as_user(SUSPENDED))
    assert r.status_code == 403 and "suspended" in r.json()["error"]["message"]


def test_bad_device_id_is_400(api):
    assert api.get("/api/v1/zones", headers={"X-Device-Id": "x"}).status_code == 400


# ---------------------------------------------------------------- zones ----


def test_zones(api):
    r = api.get("/api/v1/zones", headers=CITIZEN)
    assert r.status_code == 200
    z = {x["id"]: x for x in r.json()}
    assert set(z) == {"east-legon", "makola"}
    assert z["makola"]["outline"][0] == [5.5565, -0.2135]


# -------------------------------------------------------------- sensors ----


def test_sensors_for_ama_match_contract_shape(api):
    r = api.get("/api/v1/sensors", headers=as_user(AMA))
    assert r.status_code == 200
    body = {s["sensorId"]: s for s in r.json()}
    assert len(body) == 22  # rain gauges are left out unless asked for
    bin4 = body["BF-EL-04"]
    assert set(bin4) == {
        "sensorId",
        "type",
        "zoneId",
        "place",
        "lat",
        "lng",
        "battery",
        "lastSeenAt",
        "health",
        "inMaintenance",
        "latest",
        "flags",
    }
    assert bin4["health"] == "offline"
    assert bin4["latest"] == {"ts": bin4["lastSeenAt"], "value": None, "unit": "percent", "status": "offline"}
    assert body["AQ-MK-02"]["health"] == "low-battery"
    # One hour after the storm peak, Makola's main drain is in danger.
    assert body["DL-MK-02"]["latest"]["status"] == "danger"
    assert body["DL-MK-02"]["health"] == "ok"


def test_nadmo_sees_drains_only(api):
    r = api.get("/api/v1/sensors", headers=as_user(NADMO))
    assert {s["type"] for s in r.json()} == {"drain"}
    r = api.get("/api/v1/sensors?type=bin", headers=as_user(NADMO))
    assert r.status_code == 403 and error_code(r) == "forbidden"


def test_collector_sees_own_zone_bins_only(api):
    r = api.get("/api/v1/sensors", headers=as_user(MK_COLLECTOR))
    assert {(s["zoneId"], s["type"]) for s in r.json()} == {("makola", "bin")}
    r = api.get("/api/v1/sensors?zone=east-legon", headers=as_user(MK_COLLECTOR))
    assert r.status_code == 403
    assert r.json() == {"error": {"code": "forbidden", "message": "Collectors can only see their own zone."}}


def test_citizen_cannot_list_sensors(api):
    assert api.get("/api/v1/sensors", headers=CITIZEN).status_code == 403


def test_rain_gauges_listed_when_asked(api):
    r = api.get("/api/v1/sensors?type=rain", headers=as_user(ADMIN))
    assert [s["sensorId"] for s in r.json()] == ["RG-EL-01", "RG-MK-01"]
    assert r.json()[0]["latest"]["status"] is None


def test_maintenance_shows_in_health(api, demo_db_url):
    with psycopg.connect(demo_db_url, autocommit=True) as c:
        c.execute("UPDATE sensors SET in_maintenance = true WHERE sensor_id = 'DL-EL-01'")
    r = api.get("/api/v1/sensors?zone=east-legon&type=drain", headers=as_user(AMA))
    assert r.json()[0]["health"] == "maintenance"


def test_bad_filter_is_400(api):
    r = api.get("/api/v1/sensors?type=water", headers=as_user(AMA))
    assert r.status_code == 400 and error_code(r) == "bad_request"


# -------------------------------------------------------------- latest ----


def test_latest_readings(api):
    r = api.get("/api/v1/readings/latest?zone=makola&type=drain", headers=as_user(AMA))
    rows = r.json()
    assert [x["sensorId"] for x in rows] == ["DL-MK-01", "DL-MK-02", "DL-MK-03", "DL-MK-04"]
    assert all(x["ts"] == "2026-11-24T16:00:00Z" and x["unit"] == "percent" for x in rows)


# -------------------------------------------------------------- series ----


def test_series_hourly_for_last_24h(api):
    r = api.get("/api/v1/readings?sensorId=DL-MK-02", headers=as_user(AMA))
    assert r.status_code == 200
    s = r.json()
    assert s["sensorId"] == "DL-MK-02" and s["step"] == "1h" and s["unit"] == "percent"
    assert s["to"] == "2026-11-24T16:00:00Z"
    hours = {p["ts"][11:13]: p for p in s["points"]}
    assert len(hours) == 16  # 00:00 to 15:00
    assert hours["15"]["count"] == 60  # every minute during the storm
    assert hours["08"]["count"] == 12  # every 5 minutes otherwise
    assert hours["15"]["value"] > hours["08"]["value"]


def test_series_custom_range_and_step(api):
    r = api.get(
        "/api/v1/readings",
        params={"sensorId": "AQ-MK-01", "from": "2026-11-24T08:00:00Z", "to": "2026-11-24T09:00:00Z", "step": "15m"},
        headers=as_user(AMA),
    )
    assert [p["ts"][11:16] for p in r.json()["points"]] == ["08:00", "08:15", "08:30", "08:45"]


def test_series_rules(api):
    h = as_user(AMA)
    assert api.get("/api/v1/readings?sensorId=XX-MK-01", headers=h).status_code == 404
    assert api.get("/api/v1/readings?sensorId=AQ-MK-01", headers=as_user(NADMO)).status_code == 403
    assert api.get("/api/v1/readings?sensorId=BF-MK-01", headers=as_user(MK_COLLECTOR)).status_code == 403
    too_many = {"sensorId": "DL-MK-02", "from": "2026-01-01T00:00:00Z", "step": "1m"}
    assert api.get("/api/v1/readings", params=too_many, headers=h).status_code == 400
    backwards = {"sensorId": "DL-MK-02", "from": "2026-11-24T10:00:00Z", "to": "2026-11-24T09:00:00Z"}
    assert api.get("/api/v1/readings", params=backwards, headers=h).status_code == 400


def test_rain(api):
    r = api.get("/api/v1/rain?zone=makola", headers=as_user(NADMO))
    assert r.status_code == 200 and r.json()["unit"] == "mm/h"
    peak = max(r.json()["points"], key=lambda p: p["value"])
    assert peak["ts"].startswith("2026-11-24T15")
    assert api.get("/api/v1/rain?zone=makola", headers=as_user(MK_COLLECTOR)).status_code == 403


# ------------------------------------------------- flood risk and air ----


@pytest.fixture
def predictions(demo_db_url):
    with psycopg.connect(demo_db_url, autocommit=True) as c:
        c.execute(
            "INSERT INTO flood_risk VALUES ('makola', %s, 74, 6, 0.8, %s, 'flood-0.1')",
            (DEMO_NOW, ["DL-MK-02 at 89%", "rain 31 mm/h"]),
        )
        c.execute(
            "INSERT INTO air_forecasts VALUES ('makola', %s, %s, 'air-0.1')",
            (DEMO_NOW, '[{"ts": "2026-11-24T17:00:00Z", "pm25": 34, "low": 28, "high": 41}]'),
        )


def test_flood_risk(api, predictions):
    r = api.get("/api/v1/zones/makola/flood-risk", headers=CITIZEN)
    assert r.status_code == 200
    assert r.json() == {
        "zoneId": "makola",
        "at": "2026-11-24T16:00:00Z",
        "score": 74.0,
        "status": "danger",
        "horizonHours": 6,
        "confidence": 0.8,
        "topFactors": ["DL-MK-02 at 89%", "rain 31 mm/h"],
        "modelVersion": "flood-0.1",
    }
    assert api.get("/api/v1/zones/east-legon/flood-risk", headers=CITIZEN).status_code == 404
    assert api.get("/api/v1/zones/makola/flood-risk", headers=as_user(MK_COLLECTOR)).status_code == 403


def test_air_forecast(api, predictions):
    r = api.get("/api/v1/zones/makola/air-forecast", headers=as_user(AMA))
    assert r.json()["hourly"] == [{"ts": "2026-11-24T17:00:00Z", "pm25": 34.0, "low": 28.0, "high": 41.0}]
    assert api.get("/api/v1/zones/makola/air-forecast", headers=as_user(NADMO)).status_code == 403
