import numpy as np
import pandas as pd
import pytest

from sca_ml import anomaly, bins, flood, routing
from sca_ml.data import load_registry, to_grid

REG = load_registry()
T0 = pd.Timestamp("2026-06-01", tz="UTC")


def grid_with(values: dict[str, list[float]], start=T0) -> pd.DataFrame:
    n = len(next(iter(values.values())))
    idx = pd.date_range(start, periods=n, freq="15min", tz="UTC")
    return pd.DataFrame(values, index=idx)


# ------------------------------------------------------------------ data
def test_grid_carries_values_forward_for_45_minutes_only():
    r = pd.DataFrame({"sensor_id": ["DL-MK-02"] * 2, "ts": [T0, T0 + pd.Timedelta(hours=2)], "value": [50.0, 60.0]})
    g = to_grid(r)
    s = g["DL-MK-02"]
    assert s.iloc[3] == 50.0  # 45 min later: still the last value
    assert np.isnan(s.iloc[4])  # 60 min later: treated as no data
    assert s.iloc[-1] == 60.0


# ------------------------------------------------------------------ flood
def test_flood_target_looks_two_hours_ahead():
    levels = [30] * 10 + [85] + [30] * 10
    g = grid_with({"DL-MK-01": levels, "RG-MK-01": [0.0] * len(levels)})
    f = flood.add_target(flood.zone_features(g, REG, "makola"))
    assert f["target"].iloc[2] == 1  # the 85 is 8 slots (2 h) ahead
    assert f["target"].iloc[1] == 0  # 9 slots ahead: outside the horizon
    assert f["target"].iloc[12] == 0


def test_flood_features_include_forecast_and_litter():
    g = grid_with({"DL-MK-01": [40.0] * 8, "BF-MK-01": [100.0] * 8, "RG-MK-01": [12.0] * 8})
    fc = pd.Series([20.0] * 8, index=g.index)
    f = flood.zone_features(g, REG, "makola", fc)
    assert f["rain_fc_2h_mm"].iloc[-1] == 20.0
    assert f["overflow_bin_hours_24h"].iloc[-1] == 2.0  # 8 slots x 15 min
    assert f["rain_3h_mm"].iloc[-1] == 24.0  # 12 mm/h for 2 h


# ------------------------------------------------------------------ bins
def test_bin_time_to_full_uses_the_hour_of_week_profile():
    m = bins.BinModel("t", rate={"BF-MK-01": np.full(168, 10.0)})
    assert m.hours_to_full("BF-MK-01", "makola", pd.Timestamp("2026-06-01 10:00", tz="UTC"), 49.0) == pytest.approx(5.0)
    assert m.hours_to_full("BF-MK-01", "makola", pd.Timestamp("2026-06-01 10:00", tz="UTC"), 99.5) == 0.0
    slow = bins.BinModel("t", rate={"BF-MK-01": np.full(168, 0.1)})
    assert slow.hours_to_full("BF-MK-01", "makola", pd.Timestamp("2026-06-01", tz="UTC"), 10.0) is None


# ------------------------------------------------------------------ anomalies
def series(values, minutes=10):
    return pd.Series(values, index=pd.date_range(T0, periods=len(values), freq=f"{minutes}min", tz="UTC"))


def test_stuck_and_spike_are_detected_but_normal_noise_is_not():
    rng = np.random.default_rng(1)
    normal = series(list(40 + rng.normal(0, 1, 50)))
    assert anomaly.detect_sensor(normal, "AQ-MK-01", "air") == []
    stuck = series([40.0 + i for i in range(5)] + [47.3] * 12 + [41.0, 42.0])
    assert [d.kind for d in anomaly.detect_sensor(stuck, "AQ-MK-01", "air")] == ["stuck"]
    spike = series([40, 41, 40, 190, 41, 40, 42], minutes=10)
    assert [d.kind for d in anomaly.detect_sensor(spike, "AQ-MK-01", "air")] == ["spike"]


def test_full_bins_reading_100_are_not_called_stuck():
    full = series([100.0] * 20, minutes=30)
    assert anomaly.detect_sensor(full, "BF-MK-01", "bin") == []


# ------------------------------------------------------------------ routing
def test_rain_moves_bins_next_to_drains_to_the_front():
    a = routing.Stop("BF-MK-01", 5.553, -0.208, 70, 6.0, near_drain=True)
    b = routing.Stop("BF-MK-02", 5.551, -0.208, 75, 5.0, near_drain=False)
    dry = routing.prioritise([routing.Stop(**{**a.__dict__, "reasons": []}), routing.Stop(**{**b.__dict__, "reasons": []})], False)
    wet = routing.prioritise([a, b], True)
    assert dry[0].sensor_id == "BF-MK-02"
    assert wet[0].sensor_id == "BF-MK-01" and "rain expected" in wet[0].reasons[-1]


def test_route_visits_urgent_bins_and_returns_distance():
    stops = [routing.Stop(s.id, s.lat, s.lng, 95, 0.5) for s in REG.values() if s.type == "bin" and s.zone_id == "makola"]
    r = routing.plan((5.556, -0.212), routing.prioritise(stops, False), shift_minutes=180)
    assert len(r.stops) == len(stops) and r.km > 0 and r.eta_min == sorted(r.eta_min)


def test_short_shift_drops_the_least_urgent_bins():
    s = [routing.Stop(m.id, m.lat, m.lng, f, h) for m, f, h in zip(
        [m for m in REG.values() if m.type == "bin" and m.zone_id == "makola"], [99, 95, 60, 50, 99, 40], [0, 0.5, 8, 12, 0, 20])]
    r = routing.plan((5.556, -0.212), routing.prioritise(s, False), shift_minutes=20)
    kept = {x.sensor_id for x in r.stops}
    assert {s[0].sensor_id, s[4].sensor_id} <= kept and len(r.dropped) >= 1


def test_routing_distance_is_symmetric_and_road_adjusted():
    d = routing.distance_m((5.55, -0.21), (5.56, -0.21))
    assert d == pytest.approx(routing.distance_m((5.56, -0.21), (5.55, -0.21)))
    assert 1500 < d < 1600  # ~1.11 km straight line x 1.4

