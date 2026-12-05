import psycopg

from tests.conftest import ADMIN, AMA, CITIZEN, DEMO_NOW, MK_COLLECTOR, as_user

OTHER_PHONE = {"X-Device-Id": "another-phone-0002"}


def send_alert(api, demo_db_url, kind="flood"):
    from sca_core.suggest import create_suggestion

    with psycopg.connect(demo_db_url) as c:
        sid, _ = create_suggestion(
            c,
            kind=kind,
            zone_id="makola",
            title="t",
            severity="danger",
            trigger={"value": 89},
            evidence="e",
            source="s",
            now=DEMO_NOW,
        )
    api.post(f"/api/v1/suggestions/{sid}/actions", json={"action": "open"}, headers=as_user(AMA))
    api.post(f"/api/v1/suggestions/{sid}/actions", json={"action": "approve"}, headers=as_user(AMA))
    return api.get("/api/v1/alerts", headers=as_user(AMA)).json()[0]["id"]


def test_open_hourly_needs_no_login(api):
    r = api.get("/api/v1/open/hourly?zone=makola&type=rain")
    assert r.status_code == 200
    body = r.json()
    assert body["simulated"] is True and body["unit"] == "mm/h" and "licence" in body
    peak = max(body["hours"], key=lambda h: h["mean"])
    assert peak["hour"] == "2026-11-24T15:00:00Z" and peak["sensors"] == 1
    assert "sensorId" not in str(body)


def test_open_hourly_csv(api):
    r = api.get("/api/v1/open/hourly?zone=makola&type=drain&format=csv")
    assert r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert lines[0] == "hour_utc,zone,measure,unit,mean,min,max,sensors"
    assert lines[1].startswith("2026-11-24T00:00:00Z,makola,drain,percent,")
    assert len(lines) == 17


def test_open_hourly_limits(api):
    assert api.get("/api/v1/open/hourly?zone=makola&type=drain&from=2026-01-01T00:00:00Z").status_code == 400
    assert api.get("/api/v1/open/hourly?zone=accra&type=drain").status_code == 400


def test_feedback(api, demo_db_url):
    alert = send_alert(api, demo_db_url)
    url = f"/api/v1/alerts/{alert}/feedback"
    assert api.post(url, json={"useful": True}, headers=CITIZEN).status_code == 201
    assert api.post(url, json={"useful": False}, headers=CITIZEN).status_code == 409
    assert api.post(url, json={"useful": False, "comment": "Too late"}, headers=OTHER_PHONE).status_code == 201
    assert api.post(url, json={"useful": True}, headers=as_user(AMA)).status_code == 403
    m = api.get("/api/v1/metrics", headers=as_user(ADMIN)).json()
    assert m["community"] == {
        "feedbackAnswers": 2,
        "foundUsefulPercent": 50.0,
        "reports": 0,
        "reportsFixed": 0,
        "medianHoursToFix": None,
    }


def test_feedback_only_on_public_alerts(api, demo_db_url):
    task = send_alert(api, demo_db_url, kind="waste")
    assert api.post(f"/api/v1/alerts/{task}/feedback", json={"useful": True}, headers=CITIZEN).status_code == 404


def test_metrics(api, demo_db_url):
    send_alert(api, demo_db_url)
    m = api.get("/api/v1/metrics", headers=as_user(AMA)).json()
    # One bin (BF-EL-04) went silent for the last 52 minutes of the 24-hour window,
    # and the window starts at 16:00 the day before, when there was no data.
    assert 0 < m["sensors"]["uptimePercent"] < 100
    assert m["sensors"]["uptimeTargetPercent"] == 99.5
    assert m["alerts"]["sent"] == 1 and m["alerts"]["peopleReached"] == 1240
    assert m["alerts"]["medianMinutesToSend"] == 0.0
    assert api.get("/api/v1/metrics", headers=as_user(MK_COLLECTOR)).status_code == 403


def test_uptime_for_demo_day_window(api):
    m = api.get("/api/v1/open/metrics?from=2026-11-24T00:00:00Z&to=2026-11-24T16:00:00Z").json()
    by_type = m["sensors"]["uptimeByType"]
    assert by_type["drain"] == 100.0 and by_type["air"] == 100.0
    assert by_type["bin"] < 100.0  # BF-EL-04 went offline
    assert "licence" in m


def test_uptime_is_zero_when_nothing_reported(api):
    # A window before any data: every sensor missed every slot.
    m = api.get("/api/v1/open/metrics?from=2026-11-20T00:00:00Z&to=2026-11-20T06:00:00Z").json()
    assert m["sensors"]["uptimePercent"] == 0.0
    assert set(m["sensors"]["uptimeByType"].values()) == {0.0}
