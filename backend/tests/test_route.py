from datetime import UTC, datetime, timedelta

from sca_core.route import Bin, distance_km, plan

NOW = datetime(2026, 11, 24, 16, 0, tzinfo=UTC)


def b(sid, lat, lng, fill, **kw):
    return Bin(sid, sid, lat, lng, fill, **kw)


def test_distance():
    # About 1.1 km per 0.01 degree of latitude.
    assert 1.0 < distance_km(b("a", 5.55, -0.2, 0), b("b", 5.56, -0.2, 0)) < 1.2


def test_route_starts_at_fullest_then_goes_nearest():
    bins = [
        b("far", 5.560, -0.200, 75),
        b("full", 5.550, -0.200, 95),
        b("near", 5.551, -0.200, 72),
        b("empty", 5.552, -0.200, 10),
    ]
    route, later = plan(bins, NOW)
    assert [s.bin.sensor_id for s in route] == ["full", "near", "far"]
    assert [s.reason for s in route] == ["full", "filling", "filling"]
    assert [s.bin.sensor_id for s in later] == ["empty"]


def test_prediction_brings_bin_into_route():
    soon = b("soon", 5.55, -0.2, 40, predicted_full_at=NOW + timedelta(hours=2))
    not_soon = b("ok", 5.55, -0.2, 40, predicted_full_at=NOW + timedelta(hours=9))
    route, later = plan([soon, not_soon], NOW)
    assert [s.bin.sensor_id for s in route] == ["soon"] and route[0].reason == "full soon"
    assert [s.bin.sensor_id for s in later] == ["ok"]


def test_offline_bins_are_checked():
    route, _ = plan([b("dead", 5.55, -0.2, None, offline=True)], NOW)
    assert route[0].reason == "offline: check"


def test_nothing_due():
    route, later = plan([b("a", 5.55, -0.2, 5)], NOW)
    assert route == [] and len(later) == 1
