"""Air quality forecast: PM2.5 for each of the next 48 hours, per zone.

Model: one LightGBM regression model for all horizons. Each training example
is "the situation at hour t" plus "how many hours ahead" (1-48), and the
answer is the zone's PM2.5 at that future hour. What it can use:

* recent PM2.5 (now, 1-24 hours ago, the 24-hour average),
* recent rain (rain washes dust out of the air),
* the hour and weekday being predicted (traffic rush hours),
* the day of the year (Harmattan dust from December to February).

Two extra models predict the 10th and 90th percentiles, giving a "likely
range" band around the forecast instead of pretending to be exact.

Baselines: "same as now" (persistence) and "same as this hour yesterday".
"""
from __future__ import annotations

from dataclasses import dataclass

import lightgbm as lgb
import numpy as np
import pandas as pd

from .data import ZONES, SensorMeta, sensors_of

HORIZONS = list(range(1, 49))
LAGS = [0, 1, 2, 3, 6, 12, 24]
FEATURES = [f"pm_lag{lag}" for lag in LAGS] + [
    "pm_mean24", "rain_now", "rain_3h", "horizon", "target_hour_sin", "target_hour_cos",
    "target_weekend", "doy_sin", "doy_cos", "is_market",
]
LIMIT_WATCH, LIMIT_DANGER = 15.0, 35.0


def hourly_zone_series(grid: pd.DataFrame, reg: dict[str, SensorMeta], zone: str) -> pd.DataFrame:
    airs = [c for c in sensors_of(reg, "air", zone) if c in grid]
    rains = [c for c in sensors_of(reg, "rain", zone) if c in grid]
    pm = grid[airs].mean(axis=1).resample("1h").mean()
    rain = (grid[rains].mean(axis=1) if rains else pd.Series(0.0, index=grid.index)).resample("1h").mean()
    return pd.DataFrame({"pm": pm, "rain": rain.fillna(0.0)})


def features_at(h: pd.DataFrame, zone: str) -> pd.DataFrame:
    """Features that describe each hour t (without the horizon part)."""
    f = pd.DataFrame(index=h.index)
    for lag in LAGS:
        f[f"pm_lag{lag}"] = h["pm"].shift(lag)
    f["pm_mean24"] = h["pm"].rolling(24, min_periods=6).mean()
    f["rain_now"] = h["rain"]
    f["rain_3h"] = h["rain"].rolling(3, min_periods=1).mean()
    f["is_market"] = 1.0 if zone == "makola" else 0.0
    return f


def expand(f: pd.DataFrame, horizons: list[int]) -> pd.DataFrame:
    rows = []
    for k in horizons:
        g = f.copy()
        target_time = g.index + pd.Timedelta(hours=k)
        hour = target_time.hour
        doy = target_time.dayofyear
        g["horizon"] = k
        g["target_hour_sin"] = np.sin(2 * np.pi * hour / 24)
        g["target_hour_cos"] = np.cos(2 * np.pi * hour / 24)
        g["target_weekend"] = (target_time.dayofweek >= 5).astype(float)
        g["doy_sin"] = np.sin(2 * np.pi * doy / 365.25)
        g["doy_cos"] = np.cos(2 * np.pi * doy / 365.25)
        g["target_time"] = target_time
        rows.append(g)
    return pd.concat(rows)


def build_dataset(grid: pd.DataFrame, reg: dict[str, SensorMeta], every_hours: int = 3) -> pd.DataFrame:
    parts = []
    for zone in ZONES:
        h = hourly_zone_series(grid, reg, zone)
        f = features_at(h, zone).iloc[::every_hours]  # issue a forecast every 3 hours (keeps training fast)
        x = expand(f, HORIZONS)
        x["zone"] = zone
        x["target"] = h["pm"].reindex(x["target_time"]).to_numpy()
        x["same_hour_yesterday"] = h["pm"].reindex(x["target_time"] - pd.Timedelta(hours=24)).to_numpy()
        parts.append(x)
    return pd.concat(parts).dropna(subset=["target", "pm_lag0", "pm_lag24"])


@dataclass
class AirModel:
    version: str
    mid: lgb.Booster
    low: lgb.Booster
    high: lgb.Booster

    def predict(self, X: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame(index=X.index)
        out["pm25"] = self.mid.predict(X[FEATURES])
        out["low"] = np.minimum(self.low.predict(X[FEATURES]), out["pm25"])
        out["high"] = np.maximum(self.high.predict(X[FEATURES]), out["pm25"])
        return out.clip(lower=0)


def train(df: pd.DataFrame, version: str, end: pd.Timestamp) -> AirModel:
    tr = df[df.index < end]
    base = {"learning_rate": 0.05, "num_leaves": 31, "min_data_in_leaf": 50, "feature_fraction": 0.9,
            "bagging_fraction": 0.8, "bagging_freq": 1, "verbose": -1, "seed": 7}
    ds = lgb.Dataset(tr[FEATURES], tr["target"])
    mid = lgb.train(base | {"objective": "l1"}, ds, 400)
    low = lgb.train(base | {"objective": "quantile", "alpha": 0.1}, ds, 300)
    high = lgb.train(base | {"objective": "quantile", "alpha": 0.9}, ds, 300)
    return AirModel(version, mid, low, high)


def band(v: np.ndarray) -> np.ndarray:
    return np.where(v >= LIMIT_DANGER, 2, np.where(v >= LIMIT_WATCH, 1, 0))


def evaluate(model: AirModel, df: pd.DataFrame, start: pd.Timestamp) -> dict:
    te = df[df.index >= start]
    pred = model.predict(te)
    y = te["target"].to_numpy()
    p = pred["pm25"].to_numpy()
    persist = te["pm_lag0"].to_numpy()
    yday = te["same_hour_yesterday"].to_numpy()
    out = {}
    for name, lo, hi in (("1-6h", 1, 6), ("7-24h", 7, 24), ("25-48h", 25, 48)):
        m = (te["horizon"] >= lo).to_numpy() & (te["horizon"] <= hi).to_numpy()
        out[name] = {
            "mae": round(float(np.mean(np.abs(p[m] - y[m]))), 1),
            "mae_persistence": round(float(np.mean(np.abs(persist[m] - y[m]))), 1),
            "mae_same_hour_yesterday": round(float(np.nanmean(np.abs(yday[m] - y[m]))), 1),
            "band_accuracy": round(float(np.mean(band(p[m]) == band(y[m]))), 3),
        }
    inside = (y >= pred["low"].to_numpy()) & (y <= pred["high"].to_numpy())
    out["range_coverage"] = round(float(np.mean(inside)), 3)  # should be near 0.8
    return out


def forecast_now(model: AirModel, grid: pd.DataFrame, reg: dict[str, SensorMeta], zone: str) -> list[dict]:
    """48 hourly values from the latest complete hour, for the API."""
    h = hourly_zone_series(grid, reg, zone)
    f = features_at(h, zone).dropna(subset=["pm_lag0"]).tail(1)
    if f.empty:
        return []
    x = expand(f, HORIZONS)
    pred = model.predict(x)
    return [
        {"ts": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "pm25": round(float(r.pm25)), "low": round(float(r.low)),
         "high": round(float(r.high))}
        for t, r in zip(x["target_time"], pred.itertuples())
    ]
