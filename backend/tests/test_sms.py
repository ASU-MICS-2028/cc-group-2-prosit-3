"""SMS: provider choice, test-number checks, masking, and the delivery counts.

No real SMS is sent: the network call is replaced in each test.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from sca_backend import sms
from sca_backend.uptime import sensor_uptime


def test_mask_hides_the_middle():
    assert sms.mask("+233201234567") == "+233…567"


def test_parse_numbers_accepts_international_form():
    assert sms.parse_numbers(" +233201234567, +233249876543 ,") == ["+233201234567", "+233249876543"]


@pytest.mark.parametrize("bad", ["0201234567", "+0201234567", "233201234567", "+233-20-123"])
def test_parse_numbers_rejects_local_or_malformed(bad):
    with pytest.raises(ValueError, match=r"\+233"):
        sms.parse_numbers(bad)


def test_default_is_simulated(monkeypatch):
    for k in ("SMS_PROVIDER", "ARKESEL_API_KEY", "SMS_TEST_NUMBERS"):
        monkeypatch.delenv(k, raising=False)
    assert isinstance(sms.sender_from_env(), sms.SimulatedSms)


def test_old_arkesel_setting_still_works(monkeypatch):
    monkeypatch.delenv("SMS_PROVIDER", raising=False)
    monkeypatch.setenv("ARKESEL_API_KEY", "test-key")
    monkeypatch.setenv("SMS_TEST_NUMBERS", "+233201234567")
    s = sms.sender_from_env()
    assert isinstance(s, sms.ArkeselSms) and s.sandbox is True


def test_real_provider_needs_test_numbers(monkeypatch):
    monkeypatch.setenv("SMS_PROVIDER", "arkesel")
    monkeypatch.setenv("ARKESEL_API_KEY", "test-key")
    monkeypatch.delenv("SMS_TEST_NUMBERS", raising=False)
    with pytest.raises(ValueError, match="SMS_TEST_NUMBERS"):
        sms.sender_from_env()


def test_unknown_provider_is_refused(monkeypatch):
    monkeypatch.setenv("SMS_PROVIDER", "carrier-pigeon")
    with pytest.raises(ValueError, match="SMS_PROVIDER"):
        sms.sender_from_env()


class _Reply:
    def __init__(self, body: dict):
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.body


def test_arkesel_counts_test_phones_and_simulates_the_rest(monkeypatch):
    sent = []

    def fake_urlopen(req, timeout):
        sent.append(json.loads(req.data))
        return _Reply({"status": "success"})

    monkeypatch.setattr(sms.urllib.request, "urlopen", fake_urlopen)
    s = sms.ArkeselSms("k", "AMA-Alert", ["+233201234567", "+233249876543"], sandbox=True)
    d = s.send("AL-1", "Flood warning: Makola", recipients=1000)
    assert [m["recipients"] for m in sent] == [["233201234567"], ["233249876543"]]
    assert all(m["sandbox"] is True for m in sent)
    assert d.recipients == 1000 and d.delivered + d.failed == 1000
    assert d.delivered >= 2


def test_one_refused_number_does_not_stop_the_rest(monkeypatch, caplog):
    calls = iter([OSError("network down"), _Reply({"status": "success"})])

    def fake_urlopen(req, timeout):
        r = next(calls)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(sms.urllib.request, "urlopen", fake_urlopen)
    s = sms.ArkeselSms("k", "AMA-Alert", ["+233201234567", "+233249876543"])
    d = s.send("AL-2", "test", recipients=2)
    assert (d.delivered, d.failed) == (1, 1)
    assert "+233201234567" not in caplog.text  # only masked numbers in logs


def test_sensor_uptime_counts_slots(clean_db):
    start = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    end = start + timedelta(hours=1)
    with psycopg.connect(clean_db, autocommit=True) as conn:
        drains = [r[0] for r in conn.execute(
            "SELECT sensor_id FROM sensors WHERE type = 'drain' AND zone_id <> 'stress' ORDER BY sensor_id")]
        # first drain reports every 5 minutes for the hour; the others are silent
        for i in range(12):
            conn.execute("INSERT INTO readings (sensor_id, ts, value) VALUES (%s, %s, 10)",
                         (drains[0], start + timedelta(minutes=5 * i)))
        up = sensor_uptime(conn, start, end)
    assert up.by_type["drain"] == round(100 / len(drains), 1)
    assert up.by_type["bin"] == 0.0
