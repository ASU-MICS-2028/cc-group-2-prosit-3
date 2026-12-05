from datetime import timedelta

import psycopg
import pytest

from sca_core.suggest import create_suggestion
from tests.conftest import ADMIN, AMA, CITIZEN, DEMO_NOW, MK_COLLECTOR, NADMO, as_user

AMA2 = "U-02"


def make(db_url, kind="flood", zone="makola", severity="danger", now=DEMO_NOW, **kw):
    with psycopg.connect(db_url) as c:
        sid, created = create_suggestion(
            c,
            kind=kind,
            zone_id=zone,
            title=f"{kind} in {zone}",
            severity=severity,
            trigger={"sensorId": "DL-MK-02", "value": 89, "limit": 80, "unit": "percent"},
            evidence="DL-MK-02 at 89% (limit 80%) · rain 31.1 mm/h",
            source="flood-0.1",
            confidence=0.8,
            top_factors=["DL-MK-02 at 89%"],
            now=now,
            **kw,
        )
    return sid, created


@pytest.fixture
def sid(demo_db_url):
    return make(demo_db_url)[0]


def act(api, sid, user, **body):
    return api.post(f"/api/v1/suggestions/{sid}/actions", json=body, headers=as_user(user))


def test_pending_list_has_contract_shape(api, sid):
    r = api.get("/api/v1/suggestions?status=pending", headers=as_user(AMA))
    assert r.status_code == 200
    [s] = r.json()
    assert s["id"] == sid and s["kind"] == "flood" and s["zoneId"] == "makola"
    assert s["draft"]["en"].startswith("AMA FLOOD ALERT: High flood risk in Makola Market")
    assert s["audience"] == {"label": "Residents and traders", "count": 1240, "isPublic": True}
    assert s["review"]["state"] == "suggested" and s["review"]["copyNadmo"] is True
    assert s["expiresAt"] == "2026-11-24T16:10:00Z"


def test_only_ama_reviews(api, sid):
    for user in (MK_COLLECTOR, ADMIN):
        assert api.get("/api/v1/suggestions", headers=as_user(user)).status_code == 403
    assert act(api, sid, NADMO, action="open").status_code == 403
    assert api.get("/api/v1/suggestions", headers=CITIZEN).status_code == 403


def test_full_flow_edit_approve_send(api, sid):
    assert act(api, sid, AMA, action="open").json()["review"]["state"] == "in-review"
    # Another officer sees the lock.
    r = act(api, sid, AMA2, action="open")
    assert r.status_code == 409 and r.json()["error"]["message"] == "Being reviewed by U-01."

    r = act(api, sid, AMA, action="edit", messages={"en": "AMA FLOOD ALERT: Makola. Move goods up now."})
    assert r.json()["review"]["state"] == "edited"

    r = act(api, sid, AMA, action="approve")
    body = r.json()
    assert r.status_code == 200 and body["review"]["state"] == "sent"
    assert body["alert"]["delivery"] == {"total": 1240, "delivered": 0, "failed": 0}
    assert [e["action"] for e in body["log"]] == ["suggest", "open", "edit", "approve", "send"]
    edit = body["log"][2]
    assert edit["detail"]["messages"]["before"]["en"].startswith("AMA FLOOD ALERT: High flood risk")

    # The alert is visible to NADMO (flood, copied) and citizens of the zone.
    nadmo = api.get("/api/v1/alerts", headers=as_user(NADMO)).json()
    assert len(nadmo) == 1 and nadmo[0]["messages"]["en"] == "AMA FLOOD ALERT: Makola. Move goods up now."
    public = api.get("/api/v1/alerts?zone=makola", headers=CITIZEN).json()
    assert len(public) == 1 and "delivery" not in public[0] and "sentBy" not in public[0]
    assert api.get("/api/v1/alerts?zone=east-legon", headers=CITIZEN).json() == []

    # Cannot act again.
    assert act(api, sid, AMA, action="reject", reason="x").status_code == 409


def test_city_wide_needs_two_officers(api, sid):
    act(api, sid, AMA, action="open")
    r = act(api, sid, AMA, action="approve", scope="all")
    assert r.json()["review"]["state"] == "waiting-second"
    assert r.json()["audience"]["count"] == 1240 + 860
    assert r.json()["alert"] is None

    r = act(api, sid, AMA, action="approve")
    assert r.status_code == 403
    r = act(api, sid, AMA2, action="approve")
    assert r.json()["review"]["state"] == "sent"
    # A city-wide alert shows in every zone.
    assert len(api.get("/api/v1/alerts?zone=east-legon", headers=CITIZEN).json()) == 1


def test_reject_needs_reason_and_is_audited(api, sid):
    act(api, sid, AMA, action="open")
    r = act(api, sid, AMA, action="reject")
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_request"
    r = act(api, sid, AMA, action="reject", reason="False reading or faulty sensor")
    assert r.json()["review"]["state"] == "rejected"
    audit = api.get(f"/api/v1/audit?subject={sid}", headers=as_user(ADMIN)).json()
    assert audit[0]["action"] == "reject" and audit[0]["detail"]["reason"] == "False reading or faulty sensor"


def test_unopened_act_now_escalates_to_nadmo(api, demo_db_url):
    sid, _ = make(demo_db_url, now=DEMO_NOW - timedelta(minutes=11))
    r = api.get("/api/v1/suggestions", headers=as_user(AMA))
    s = r.json()[0]
    assert s["review"]["state"] == "expired" and s["review"]["escalated"]
    nadmo = api.get("/api/v1/suggestions", headers=as_user(NADMO)).json()
    assert [x["id"] for x in nadmo] == [sid]
    # Still possible to handle it.
    assert act(api, sid, AMA2, action="open").json()["review"]["state"] == "in-review"


def test_watch_does_not_escalate(api, demo_db_url):
    make(demo_db_url, severity="watch", now=DEMO_NOW - timedelta(hours=1))
    assert api.get("/api/v1/suggestions", headers=as_user(AMA)).json()[0]["review"]["state"] == "suggested"


def test_one_open_suggestion_per_zone_and_kind(demo_db_url):
    first, created = make(demo_db_url, severity="watch")
    again, created_again = make(demo_db_url, severity="danger")
    assert created and not created_again and first == again
    with psycopg.connect(demo_db_url) as c:
        assert c.execute("SELECT severity FROM suggestions WHERE id = %s", (first,)).fetchone()[0] == "danger"


def test_waste_alert_goes_to_collectors_not_public(api, demo_db_url):
    sid, _ = make(demo_db_url, kind="waste", severity="watch")
    act(api, sid, AMA, action="open")
    r = act(api, sid, AMA, action="approve")
    # Two active Makola collectors in the seed data.
    assert r.json()["audience"] == {"label": "Waste collectors", "count": 2, "isPublic": False}
    assert api.get("/api/v1/alerts?zone=makola", headers=CITIZEN).json() == []
    assert api.get("/api/v1/alerts", headers=as_user(NADMO)).json() == []


def test_nadmo_acknowledges(api, sid):
    act(api, sid, AMA, action="open")
    act(api, sid, AMA, action="approve")
    alert_id = api.get("/api/v1/alerts", headers=as_user(NADMO)).json()[0]["id"]
    r = api.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=as_user(NADMO))
    assert r.status_code == 200 and r.json()["at"] == "2026-11-24T16:00:00Z"
    # Twice is harmless.
    assert api.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=as_user(NADMO)).status_code == 200
    acks = api.get("/api/v1/alerts", headers=as_user(AMA)).json()[0]["acknowledgements"]
    assert acks == [{"userId": NADMO, "at": "2026-11-24T16:00:00Z"}]
    assert api.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=as_user(AMA)).status_code == 403
    assert api.post("/api/v1/alerts/alt_nope/acknowledge", headers=as_user(NADMO)).status_code == 404


def test_citizen_must_pick_zone(api):
    assert api.get("/api/v1/alerts", headers=CITIZEN).status_code == 400


def test_bad_action_body(api, sid):
    assert act(api, sid, AMA).status_code == 400
    assert act(api, sid, AMA, action="delete").status_code == 400
    assert (
        api.post("/api/v1/suggestions/sug_nope/actions", json={"action": "open"}, headers=as_user(AMA)).status_code
        == 404
    )


def test_audit_log_cannot_be_reached_by_collectors(api):
    assert api.get("/api/v1/audit", headers=as_user(MK_COLLECTOR)).status_code == 403
