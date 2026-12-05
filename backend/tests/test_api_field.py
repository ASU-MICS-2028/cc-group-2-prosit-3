from datetime import timedelta

import psycopg

from tests.conftest import AMA, CITIZEN, DEMO_NOW, EL_COLLECTOR, MK_COLLECTOR, NADMO, as_user

OTHER_PHONE = {"X-Device-Id": "another-phone-0002"}
REPORT = {
    "kind": "drain",
    "zoneId": "makola",
    "place": "Kinbu Rd culvert",
    "note": "Sand and plastic in the drain",
    "photo": None,
}


# ------------------------------------------------------------ collector ----


def test_makola_route_at_16h(api):
    r = api.get("/api/v1/collector/route", headers=as_user(MK_COLLECTOR))
    assert r.status_code == 200
    body = r.json()
    assert body["zoneId"] == "makola"
    # Ten hours after the 06:00 collection, most Makola bins need a visit;
    # BF-MK-04 fills slowly (about 62%) and can wait.
    assert len(body["stops"]) == 5
    assert [s["sensorId"] for s in body["later"]] == ["BF-MK-04"]
    first = body["stops"][0]
    assert first["order"] == 1 and first["reason"] == "full" and first["status"] == "danger"


def test_east_legon_route_includes_offline_bin(api):
    body = api.get("/api/v1/collector/route", headers=as_user(EL_COLLECTOR)).json()
    reasons = {s["sensorId"]: s["reason"] for s in body["stops"] + body["later"]}
    assert reasons["BF-EL-04"] == "offline: check"


def test_only_collectors_get_routes(api):
    assert api.get("/api/v1/collector/route", headers=as_user(AMA)).status_code == 403


def test_emptied_bin_leaves_the_route(api, demo_db_url):
    r = api.post("/api/v1/bins/BF-MK-01/emptied", headers=as_user(MK_COLLECTOR))
    assert r.status_code == 200 and r.json() == {
        "sensorId": "BF-MK-01",
        "emptiedAt": "2026-11-24T16:00:00Z",
        "by": MK_COLLECTOR,
    }
    body = api.get("/api/v1/collector/route", headers=as_user(MK_COLLECTOR)).json()
    assert "BF-MK-01" not in [s["sensorId"] for s in body["stops"]]
    later = {s["sensorId"]: s for s in body["later"]}
    assert later["BF-MK-01"]["fill"] == 0 and later["BF-MK-01"]["emptiedAt"] == "2026-11-24T16:00:00Z"


def test_cannot_empty_other_zone_or_non_bin(api):
    assert api.post("/api/v1/bins/BF-EL-01/emptied", headers=as_user(MK_COLLECTOR)).status_code == 403
    assert api.post("/api/v1/bins/DL-MK-01/emptied", headers=as_user(MK_COLLECTOR)).status_code == 404
    assert api.post("/api/v1/bins/BF-MK-01/emptied", headers=as_user(NADMO)).status_code == 403


def test_waste_task_reaches_collector(api, demo_db_url):
    with psycopg.connect(demo_db_url) as c:
        c.execute(
            """INSERT INTO alerts (id, kind, zone_id, scope, severity, title, messages, channels, is_public,
                                   copy_nadmo, sent_at, sent_by)
               VALUES ('alt_1', 'waste', 'makola', 'zone', 'watch', 'Send truck early', '{"en": "AMA TASK: go"}',
                       '{"sms": true, "app": true}', false, false, %s, 'U-01')""",
            (DEMO_NOW - timedelta(hours=1),),
        )
    tasks = api.get("/api/v1/collector/route", headers=as_user(MK_COLLECTOR)).json()["tasks"]
    assert tasks == [
        {"alertId": "alt_1", "title": "Send truck early", "message": "AMA TASK: go", "sentAt": "2026-11-24T15:00:00Z"}
    ]
    assert api.get("/api/v1/collector/route", headers=as_user(EL_COLLECTOR)).json()["tasks"] == []


# -------------------------------------------------------------- reports ----


def test_citizen_reports_flow(api, demo_db_url):
    r = api.post("/api/v1/reports", json=REPORT, headers=CITIZEN)
    assert r.status_code == 201
    assert r.json() == {"ref": "R-1001", "status": "received", "createdAt": "2026-11-24T16:00:00Z"}

    mine = api.get("/api/v1/reports/mine", headers=CITIZEN).json()
    assert [x["ref"] for x in mine] == ["R-1001"]
    assert api.get("/api/v1/reports/mine", headers=OTHER_PHONE).json() == []

    # AMA sees it, without any device information.
    [ama_view] = api.get("/api/v1/reports?zone=makola", headers=as_user(AMA)).json()
    assert "device" not in str(ama_view).lower()

    r = api.patch("/api/v1/reports/R-1001", json={"status": "assigned"}, headers=as_user(AMA))
    assert r.json()["status"] == "assigned" and r.json()["assignedTo"] == "Drain crew"
    assert api.get("/api/v1/reports/mine", headers=CITIZEN).json()[0]["assignedTo"] == "Drain crew"

    # The raw device ID is never stored.
    with psycopg.connect(demo_db_url) as c:
        stored = c.execute("SELECT device_hash FROM reports").fetchone()[0]
    assert CITIZEN["X-Device-Id"] not in stored and len(stored) == 64


def test_report_validation(api):
    assert api.post("/api/v1/reports", json={**REPORT, "kind": "noise"}, headers=CITIZEN).status_code == 400
    assert api.post("/api/v1/reports", json={**REPORT, "phone": "0240000000"}, headers=CITIZEN).status_code == 400
    assert api.post("/api/v1/reports", json={**REPORT, "photo": "x.jpg"}, headers=CITIZEN).status_code == 400
    assert api.post("/api/v1/reports", json=REPORT, headers=as_user(AMA)).status_code == 403


def test_report_rate_limit(api):
    for _ in range(10):
        assert api.post("/api/v1/reports", json=REPORT, headers=CITIZEN).status_code == 201
    r = api.post("/api/v1/reports", json=REPORT, headers=CITIZEN)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert api.post("/api/v1/reports", json=REPORT, headers=OTHER_PHONE).status_code == 201


def test_only_ama_manages_reports(api):
    api.post("/api/v1/reports", json=REPORT, headers=CITIZEN)
    assert api.get("/api/v1/reports", headers=as_user(MK_COLLECTOR)).status_code == 403
    assert api.patch("/api/v1/reports/R-1001", json={"status": "fixed"}, headers=CITIZEN).status_code == 403
    assert api.patch("/api/v1/reports/R-9999", json={"status": "fixed"}, headers=as_user(AMA)).status_code == 404


def test_reports_are_sorted_with_urgent_first(api):
    api.post("/api/v1/reports", json={**REPORT, "note": "Gutter choked with borla"}, headers=CITIZEN)
    api.post("/api/v1/reports", json={**REPORT, "note": "Water in houses, rising fast"}, headers=CITIZEN)
    api.post("/api/v1/reports", json={**REPORT, "note": "Some sand"}, headers=CITIZEN)
    rows = api.get("/api/v1/reports", headers=as_user(AMA)).json()
    assert [(r["category"], r["urgent"]) for r in rows] == [
        ("flooding now", True),
        ("blocked by sand or silt", False),
        ("blocked by rubbish", False),
    ]
