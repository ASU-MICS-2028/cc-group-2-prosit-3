import json
from datetime import timedelta

import psycopg
import pytest
from psycopg.rows import dict_row

from sca_core.sms import LogSender, SmsConfig, dispatch_pending, mask, parse_recipients, text_for
from sca_jobs.handler import emf, health_metrics, tick
from tests.conftest import AMA, DEMO_NOW, as_user
from tests.test_api_workflow import act, make

NUMBERS = "+233200000001, +233200000002:tw"


def test_parse_recipients():
    a, b = parse_recipients(NUMBERS)
    assert (a.number, a.lang, b.number, b.lang) == ("+233200000001", "en", "+233200000002", "tw")
    assert parse_recipients("") == []
    with pytest.raises(ValueError, match=r"\+233"):
        parse_recipients("0200000001")
    with pytest.raises(ValueError, match="language"):
        parse_recipients("+233200000001:fr")


def test_text_falls_back_to_english_and_mask_hides_number():
    assert text_for({"en": "Flood", "tw": "  ", "ga": ""}, "tw") == "Flood"
    assert text_for({"en": "Flood", "tw": "Nsuyiri"}, "tw") == "Nsuyiri"
    assert mask("+233200000001") == "+233…001"


@pytest.fixture
def sms_api(demo_db_url):
    from fastapi.testclient import TestClient

    from sca_api.app import create_app
    from sca_api.settings import Settings

    sender = LogSender()
    settings = Settings(
        database_url=demo_db_url,
        auth_mode="dev",
        clock=lambda: DEMO_NOW,
        sms=SmsConfig(sender, parse_recipients(NUMBERS)),
    )
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, sender
    app.state.pool.close()


def _alert(db_url, sid):
    with psycopg.connect(db_url, row_factory=dict_row) as c:
        return c.execute("SELECT * FROM alerts WHERE suggestion_id = %s", (sid,)).fetchone()


def test_approve_sends_sms_to_test_numbers(sms_api, demo_db_url):
    api, sender = sms_api
    sid, _ = make(demo_db_url)
    act(api, sid, AMA, action="open")
    act(api, sid, AMA, action="edit", messages={"en": "Makola: move goods up now.", "tw": "Makola: Nsuyiri."})
    r = act(api, sid, AMA, action="approve")
    assert r.status_code == 200

    assert sender.sent == [("+233200000001", "Makola: move goods up now."), ("+233200000002", "Makola: Nsuyiri.")]
    a = _alert(demo_db_url, sid)
    assert a["sms_state"] == "done"
    assert a["delivery"] == {"total": 1240, "delivered": 2, "failed": 0, "smsMode": "test"}

    detail = api.get(f"/api/v1/suggestions/{sid}", headers=as_user(AMA)).json()
    assert detail["alert"]["delivery"]["delivered"] == 2
    assert [e["action"] for e in detail["log"]][-2:] == ["send", "sms"]
    assert detail["log"][-1]["who"] == "system"
    assert "+233" not in json.dumps(detail)  # numbers never reach the API or the audit


def test_no_sms_when_channel_off(sms_api, demo_db_url):
    api, sender = sms_api
    sid, _ = make(demo_db_url)
    act(api, sid, AMA, action="open")
    act(api, sid, AMA, action="approve", channels={"sms": False, "app": True})
    assert sender.sent == []
    assert _alert(demo_db_url, sid)["sms_state"] == "none"


class Flaky(LogSender):
    def send(self, number, text):
        if number.endswith("2"):
            raise RuntimeError("provider refused")
        super().send(number, text)


def _pending_alert(conn, alert_id="alt_x", state="pending", claimed=None):
    conn.execute(
        """INSERT INTO alerts (id, kind, zone_id, scope, severity, title, messages, channels, is_public,
                               copy_nadmo, sent_at, sent_by, delivery, sms_state, sms_claimed_at)
           VALUES (%s, 'flood', 'makola', 'zone', 'danger', 'Flood', '{"en": "Flood"}', '{"sms": true, "app": true}',
                   true, true, %s, %s, '{"total": 1240, "delivered": 0, "failed": 0}', %s, %s)""",
        (alert_id, DEMO_NOW, AMA, state, claimed),
    )
    conn.commit()


def test_dispatch_counts_failures_and_reclaims_stale_claims(db_url):
    sms = SmsConfig(Flaky(), parse_recipients(NUMBERS))
    with psycopg.connect(db_url) as conn:
        _pending_alert(conn, "alt_new")
        _pending_alert(conn, "alt_stuck", "sending", DEMO_NOW - timedelta(minutes=20))
        _pending_alert(conn, "alt_busy", "sending", DEMO_NOW - timedelta(minutes=2))
        assert dispatch_pending(conn, sms, DEMO_NOW) == ["alt_new", "alt_stuck"]  # same sent_at: by id
        rows = dict(conn.execute("SELECT id, delivery FROM alerts").fetchall())
        assert rows["alt_new"]["delivered"] == 1 and rows["alt_new"]["failed"] == 1
        assert rows["alt_busy"]["delivered"] == 0  # another sender is still on it
        conn.commit()
        assert dispatch_pending(conn, sms, DEMO_NOW) == []  # each alert once


def test_dispatch_refuses_to_run_inside_a_transaction(db_url):
    with psycopg.connect(db_url) as conn:
        conn.execute("SELECT 1")
        with pytest.raises(RuntimeError, match="outside a transaction"):
            dispatch_pending(conn, SmsConfig(), DEMO_NOW)


def test_tick_sends_leftover_sms_and_reports_health(demo_db_url):
    sender = LogSender()
    with psycopg.connect(demo_db_url) as conn:
        _pending_alert(conn, "alt_left")
        out = tick(conn, DEMO_NOW, SmsConfig(sender, parse_recipients("+233200000001")))
        assert out["sms"] == ["alt_left"] and len(sender.sent) == 1

        _pending_alert(conn, "alt_waiting")
        m = health_metrics(conn, DEMO_NOW + timedelta(minutes=11))
    assert m["AlertSmsWaiting"] == (1, "Count")
    assert 0 < m["SensorUptimePercent"][0] <= 100

    line = json.loads(emf(DEMO_NOW, m))
    spec = line["_aws"]["CloudWatchMetrics"][0]
    assert spec["Namespace"] == "SmartCityAccra"
    assert {x["Name"] for x in spec["Metrics"]} == {"SensorUptimePercent", "AlertSmsWaiting"}
    assert line["AlertSmsWaiting"] == 1
