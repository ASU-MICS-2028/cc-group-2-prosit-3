"""Flood risk: "will any drain in this zone reach 80% (act now) in the next 2 hours?"

Model: gradient-boosted decision trees (LightGBM). Each 15-minute slot of each
zone is one example. The features describe what an experienced drain officer
would look at:

* how full the drains are now, and how fast they are rising,
* how hard it is raining now, how much has fallen in the last 3 hours, and how
  much the weather forecast says will fall in the next 2 hours,
* how much rubbish has been overflowing nearby in the last day (litter blocks
  drains: our project's waste -> flood link),
* the time of day and season.

The output is a probability, shown as a 0-100 flood risk score. The model
also explains each prediction (which features pushed the score up), so the
officer sees *why*, not just a number.

Two versions are trained to show the value of the waste link:
``flood-1`` without the litter features, ``flood-2`` with them. The better one
goes to production; the other runs alongside it in "shadow" mode.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import average_precision_score, roc_auc_score

from .data import ZONES, SensorMeta, sensors_of

HORIZON_SLOTS = 8  # 2 hours of 15-minute slots
ACT_NOW = 80.0

BASE_FEATURES = [
    "drain_max", "drain_mean", "drain_rise_30m", "drain_rise_60m",
    "rain_now", "rain_trend_30m", "rain_1h_mm", "rain_3h_mm", "rain_fc_2h_mm",
    "hour_sin", "hour_cos", "month_sin", "month_cos", "is_market",
]
LITTER_FEATURES = ["bins_full_now", "overflow_bin_hours_24h", "overflow_bin_hours_7d"]

LABELS = {
    "drain_max": "highest drain {v:.0f}%",
    "drain_mean": "drains average {v:.0f}%",
    "drain_rise_30m": "drains rose {v:+.0f} points in 30 min",
    "drain_rise_60m": "drains rose {v:+.0f} points in 1 h",
    "rain_now": "rain {v:.1f} mm/h now",
    "rain_trend_30m": "rain changed {v:+.1f} mm/h in 30 min",
    "rain_1h_mm": "{v:.0f} mm of rain in the last hour",
    "rain_3h_mm": "{v:.0f} mm of rain in 3 hours",
    "rain_fc_2h_mm": "{v:.0f} mm of rain forecast in the next 2 h",
    "bins_full_now": "{v:.0f} bins nearly full",
    "overflow_bin_hours_24h": "{v:.0f} overflowing bin-hours in 24 h (litter)",
    "overflow_bin_hours_7d": "{v:.0f} overflowing bin-hours this week (litter in drains)",
    "hour_sin": "time of day", "hour_cos": "time of day",
    "month_sin": "season", "month_cos": "season", "is_market": "market zone",
}


def zone_features(grid: pd.DataFrame, reg: dict[str, SensorMeta], zone: str,
                  forecast_2h: pd.Series | None = None) -> pd.DataFrame:
    """One row per 15-minute slot for one zone. ``forecast_2h``: forecast rain (mm) for the
    next 2 hours, indexed by slot (missing = no forecast available, treated as 0)."""
    drains = [c for c in sensors_of(reg, "drain", zone) if c in grid]
    bins = [c for c in sensors_of(reg, "bin", zone) if c in grid]
    rains = [c for c in sensors_of(reg, "rain", zone) if c in grid]
    d = grid[drains]
    rain = grid[rains].mean(axis=1).fillna(0.0) if rains else pd.Series(0.0, index=grid.index)
    f = pd.DataFrame(index=grid.index)
    f["drain_max"] = d.max(axis=1)
    f["drain_mean"] = d.mean(axis=1)
    f["drain_rise_30m"] = f["drain_max"] - f["drain_max"].shift(2)
    f["drain_rise_60m"] = f["drain_max"] - f["drain_max"].shift(4)
    f["rain_now"] = rain
    f["rain_trend_30m"] = rain - rain.shift(2)
    f["rain_1h_mm"] = rain.rolling(4, min_periods=1).sum() * 0.25
    f["rain_3h_mm"] = rain.rolling(12, min_periods=1).sum() * 0.25
    fc = forecast_2h.reindex(grid.index).ffill(limit=8) if forecast_2h is not None else None
    f["rain_fc_2h_mm"] = fc.fillna(0.0) if fc is not None else 0.0
    b = grid[bins] if bins else pd.DataFrame(index=grid.index)
    f["bins_full_now"] = (b >= 90).sum(axis=1)
    overflowing = (b >= 99.5).sum(axis=1)
    f["overflow_bin_hours_24h"] = overflowing.rolling(96, min_periods=1).sum() * 0.25
    f["overflow_bin_hours_7d"] = overflowing.rolling(96 * 7, min_periods=1).sum() * 0.25
    hour = grid.index.hour + grid.index.minute / 60
    month = grid.index.month
    f["hour_sin"], f["hour_cos"] = np.sin(2 * np.pi * hour / 24), np.cos(2 * np.pi * hour / 24)
    f["month_sin"], f["month_cos"] = np.sin(2 * np.pi * month / 12), np.cos(2 * np.pi * month / 12)
    f["is_market"] = 1.0 if zone == "makola" else 0.0
    f["zone"] = zone
    return f


def add_target(f: pd.DataFrame) -> pd.DataFrame:
    """1 if the zone's highest drain reaches ACT_NOW at any point in the next 2 hours."""
    future_max = f["drain_max"][::-1].rolling(HORIZON_SLOTS, min_periods=1).max()[::-1].shift(-1)
    f = f.copy()
    f["target"] = (future_max >= ACT_NOW).astype(float)
    f.loc[future_max.isna(), "target"] = np.nan
    return f


def forecasts_from_truth(truth_csv: str, seed: int = 7) -> dict[str, pd.Series]:
    """Training forecasts: the true rain of the next 2 hours, with forecast error added
    (the same error function the simulator uses for live forecasts)."""
    from sca_sim.forecast import forecast_error

    t = pd.read_csv(truth_csv, usecols=["ts", "sensor_id", "rain_mm_h"])
    t = t[t["sensor_id"].str.startswith("DL-")]
    t["ts"] = pd.to_datetime(t["ts"], utc=True)
    t["zone"] = np.where(t["sensor_id"].str.contains("-MK-"), "makola", "east-legon")
    out = {}
    for zone, z in t.groupby("zone"):
        rain = z.groupby("ts")["rain_mm_h"].first().sort_index()
        rain = rain.reindex(pd.date_range(rain.index.min(), rain.index.max(), freq="15min", tz="UTC")).fillna(0.0)
        future = rain[::-1].rolling(HORIZON_SLOTS, min_periods=1).sum()[::-1].shift(-1).fillna(0.0) * 0.25
        blocks = future.index.floor("3h")
        err = {b: forecast_error(zone, b.to_pydatetime(), seed) for b in blocks.unique()}
        out[zone] = (future * np.array([err[b] for b in blocks])).round(1)
    return out


def build_dataset(grid: pd.DataFrame, reg: dict[str, SensorMeta],
                  forecasts: dict[str, pd.Series] | None = None) -> pd.DataFrame:
    forecasts = forecasts or {}
    parts = [add_target(zone_features(grid, reg, z, forecasts.get(z))) for z in ZONES]
    df = pd.concat(parts).dropna(subset=["target", "drain_max"])
    return df


@dataclass
class FloodModel:
    version: str
    features: list[str]
    booster: lgb.Booster
    calibrator: IsotonicRegression

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        raw = self.booster.predict(X[self.features])
        return self.calibrator.predict(raw)

    def explain(self, X: pd.DataFrame, top: int = 3) -> list[list[str]]:
        """Top reasons pushing each prediction up (SHAP values from the trees)."""
        contrib = self.booster.predict(X[self.features], pred_contrib=True)[:, :-1]
        out = []
        for row, values in zip(contrib, X[self.features].to_numpy()):
            order = np.argsort(-row)
            reasons, seen = [], set()
            for i in order:
                if row[i] <= 0 or len(reasons) >= top:
                    break
                name = self.features[i]
                text = LABELS[name].format(v=values[i]) if "{v" in LABELS[name] else LABELS[name]
                if text in seen:
                    continue
                seen.add(text)
                reasons.append(text)
            out.append(reasons)
        return out


def train(df: pd.DataFrame, features: list[str], version: str, train_end: pd.Timestamp,
          calib_end: pd.Timestamp) -> FloodModel:
    """Time-ordered split: learn on the oldest data, calibrate on the next slice, test on the newest."""
    tr = df[df.index < train_end]
    ca = df[(df.index >= train_end) & (df.index < calib_end)]
    pos = tr["target"].mean()
    params = {
        "objective": "binary", "learning_rate": 0.05, "num_leaves": 15, "min_data_in_leaf": 40,
        "feature_fraction": 0.9, "bagging_fraction": 0.8, "bagging_freq": 1, "lambda_l2": 1.0,
        "scale_pos_weight": min(20.0, (1 - pos) / max(pos, 1e-6)), "verbose": -1, "seed": 7,
    }
    booster = lgb.train(params, lgb.Dataset(tr[features], tr["target"]), num_boost_round=300)
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
    iso.fit(booster.predict(ca[features]), ca["target"])
    return FloodModel(version, features, booster, iso)


def evaluate(model: FloodModel | None, test: pd.DataFrame, threshold: float = 0.5) -> dict:
    """How good is the warning? AUC, precision/recall at the threshold, and warning lead time.

    ``model=None`` evaluates the simple rule officers use today: warn when any drain
    is already at "watch" (60%).
    """
    if model is None:
        score = (test["drain_max"] >= 60).astype(float).to_numpy()
    else:
        score = model.predict_proba(test)
    y = test["target"].to_numpy()
    warn = score >= threshold
    tp = int((warn & (y == 1)).sum())
    fp = int((warn & (y == 0)).sum())
    fn = int((~warn & (y == 1)).sum())
    out = {
        "precision": round(tp / max(tp + fp, 1), 3),
        "recall": round(tp / max(tp + fn, 1), 3),
        "false_alarm_hours": round(fp * 0.25, 1),
        "positives": int(y.sum()),
        "rows": len(y),
    }
    if model is not None and 0 < y.sum() < len(y):
        out["roc_auc"] = round(float(roc_auc_score(y, score)), 3)
        out["pr_auc"] = round(float(average_precision_score(y, score)), 3)
    out |= lead_times(test, warn)
    return out


def lead_times(test: pd.DataFrame, warn: np.ndarray) -> dict:
    """For each flood event (a drain crossing 80%), how many minutes earlier did we warn?"""
    leads, missed = [], 0
    t = test.assign(warn=warn)
    for _, z in t.groupby("zone"):
        z = z.sort_index()
        crossed = (z["drain_max"] >= ACT_NOW) & (z["drain_max"].shift(1) < ACT_NOW)
        for when in z.index[crossed]:
            window = z.loc[when - pd.Timedelta(hours=3): when]
            before = window[window.index < when]
            # continuous warning run just before the crossing
            run = 0
            for w in before["warn"][::-1]:
                if not w:
                    break
                run += 1
            if run == 0:
                missed += 1
            else:
                leads.append(run * 15)
    events = len(leads) + missed
    return {
        "events": events,
        "events_warned": len(leads),
        "median_lead_minutes": float(np.median(leads)) if leads else 0.0,
    }


def score_to_level(score: float) -> str:
    return "danger" if score >= 70 else "watch" if score >= 40 else "safe"


def safe_float(x: float) -> float:
    return 0.0 if x is None or (isinstance(x, float) and math.isnan(x)) else float(x)
