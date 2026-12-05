from datetime import UTC, datetime, timedelta

import pytest

from sca_core.rules import health_for, status_for

NOW = datetime(2026, 11, 24, 16, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "kind, value, expected",
    [
        ("drain", 59.9, "safe"),
        ("drain", 60, "watch"),
        ("drain", 80, "danger"),
        ("bin", 69, "safe"),
        ("bin", 70, "watch"),
        ("bin", 90, "danger"),
        ("air", 14, "safe"),
        ("air", 15, "watch"),
        ("air", 35, "danger"),
        ("flood", 39, "safe"),
        ("flood", 40, "watch"),
        ("flood", 70, "danger"),
        ("drain", None, "offline"),
    ],
)
def test_status_for_matches_contract_thresholds(kind, value, expected):
    assert status_for(kind, value) == expected


def test_status_for_unknown_kind_raises():
    with pytest.raises(KeyError):
        status_for("rain", 10)


def test_health_ok():
    assert health_for(battery=80, last_seen_at=NOW - timedelta(minutes=5), now=NOW) == "ok"


def test_health_offline_after_30_minutes():
    assert health_for(battery=80, last_seen_at=NOW - timedelta(minutes=30), now=NOW) == "offline"
    assert health_for(battery=80, last_seen_at=NOW - timedelta(minutes=29), now=NOW) == "ok"


def test_health_offline_when_never_seen():
    assert health_for(battery=None, last_seen_at=None, now=NOW) == "offline"


def test_health_low_battery_below_20():
    assert health_for(battery=19, last_seen_at=NOW, now=NOW) == "low-battery"
    assert health_for(battery=20, last_seen_at=NOW, now=NOW) == "ok"


def test_health_priority_maintenance_then_offline_then_battery():
    old = NOW - timedelta(hours=1)
    assert health_for(battery=4, last_seen_at=old, now=NOW, in_maintenance=True) == "maintenance"
    assert health_for(battery=4, last_seen_at=old, now=NOW) == "offline"
