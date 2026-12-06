"""Train every model, test it on data it never saw, and save it to the registry.

Time-ordered split (never shuffle time series: a model must not learn from the future):

    |---------------- training ----------------|--- calibration ---|---- test ----|
    oldest                                                          last 9 months

Run with ``sca-ml train --data data`` (after ``sca-sim backfill``).
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pandas as pd

from . import air, anomaly, bins, flood, registry, reports_nlp
from .data import load_history_csv, load_registry, to_grid

log = logging.getLogger(__name__)


def _card(title: str, purpose: str, how: str, metrics: dict, limits: str) -> str:
    return (f"# {title}\n\n**Purpose:** {purpose}\n\n**How it works:** {how}\n\n"
            f"**Test results (data it never saw):**\n\n```json\n{json.dumps(metrics, indent=2, default=str)}\n```\n\n"
            f"**Limits:** {limits}\n\n_Trained on simulated data. Retrain on real readings before use._\n")


def run(data_dir: Path, root: Path = registry.ROOT) -> dict:
    t0 = time.time()
    reg = load_registry()
    hist = load_history_csv(data_dir / "history.csv.gz")
    grid = to_grid(hist)
    end = grid.index.max()
    test_start = end - pd.Timedelta(days=270)
    calib_start = test_start - pd.Timedelta(days=180)
    summary: dict = {"data": {"from": str(grid.index.min()), "to": str(end), "readings": len(hist)},
                     "split": {"train_until": str(calib_start), "calibrate_until": str(test_start), "test_from": str(test_start)}}
    log.info("loaded %d readings in %.0fs", len(hist), time.time() - t0)

    # ---- flood: two versions, the better one goes to production, the other to shadow
    fc = flood.forecasts_from_truth(str(data_dir / "truth.csv.gz"))
    df = flood.build_dataset(grid, reg, fc)
    test = df[df.index >= test_start]
    rule = flood.evaluate(None, test, 0.4)
    results = {}
    for version, feats, what in (
        ("flood-1", flood.BASE_FEATURES, "drains, rain, rain forecast, time and season"),
        ("flood-2", flood.BASE_FEATURES + flood.LITTER_FEATURES, "the same plus overflowing-bin (litter) features"),
    ):
        m = flood.train(df, feats, version, calib_start, test_start)
        met = flood.evaluate(m, test, 0.4) | {"features": feats, "threshold": 0.4, "rule_of_thumb": rule}
        results[version] = (m, met)
        registry.save("flood", version, m, met, _card(
            f"Flood risk model {version}",
            "Probability that any drain in a zone reaches 80% (act now) within the next 2 hours. Shown as a 0-100 score.",
            f"LightGBM gradient-boosted trees on 15-minute zone features ({what}), calibrated with isotonic regression. "
            "Each prediction comes with its top reasons (SHAP contributions).",
            met, "Few real flood events per year, so the test set has about 20 events; recall will vary. "
                 "Needs a real rainfall forecast feed (GMet or a weather API)."), root)
    best = max(results, key=lambda v: (results[v][1].get("pr_auc", 0) + results[v][1]["recall"]))
    other = next(v for v in results if v != best)
    registry.set_roles("flood", best, other, root)
    summary["flood"] = {v: met for v, (_, met) in results.items()} | {"production": best, "shadow": other}
    log.info("flood done (%s in production) %.0fs", best, time.time() - t0)

    # ---- bins
    bm = bins.fit(grid, reg, "bins-1", test_start)
    bmet = bins.evaluate(bm, grid, reg, test_start)
    registry.save("bins", "bins-1", bm, bmet, _card(
        "Bin full-time model bins-1", "Predicts when each bin will reach 100%, so collections can be planned before overflow.",
        "Hour-of-week fill-rate profile per bin, scaled by today's pace over the last 3 hours, integrated forward from the current level.",
        bmet, "Assumes this week looks like past weeks; holidays and festivals will be off."), root)
    registry.set_roles("bins", "bins-1", None, root)
    summary["bins"] = bmet
    log.info("bins done %.0fs", time.time() - t0)

    # ---- air
    adf = air.build_dataset(grid, reg)
    am = air.train(adf, "air-1", test_start)
    amet = air.evaluate(am, adf, test_start)
    registry.save("air", "air-1", am, amet, _card(
        "Air quality forecast air-1", "Hourly PM2.5 for the next 48 hours per zone, with a likely range (10th-90th percentile).",
        "One LightGBM model for all horizons (horizon is a feature), plus two quantile models for the range.",
        amet, "Cannot foresee burning events; Harmattan intensity varies by year."), root)
    registry.set_roles("air", "air-1", None, root)
    summary["air"] = amet
    log.info("air done %.0fs", time.time() - t0)

    # ---- anomaly detectors (statistical rules: nothing to fit, but we measure them)
    faults = pd.read_csv(data_dir / "faults.csv")
    recent = hist[hist["ts"] >= test_start - pd.Timedelta(days=20)]
    dets = anomaly.detect_all(recent, reg)
    anmet = anomaly.evaluate(dets, faults, test_start, end)
    registry.save("anomaly", "anomaly-1", {"version": "anomaly-1"}, anmet, _card(
        "Sensor fault detector anomaly-1", "Flags sensors that are stuck, spiking, drifting or silent, so nobody acts on bad data.",
        "Four statistical rules per sensor (see sca_ml/anomaly.py), scored against the simulator's fault log.",
        anmet, "Drift is only checked for drains."), root)
    registry.set_roles("anomaly", "anomaly-1", None, root)
    summary["anomaly"] = anmet

    # ---- citizen report classifier
    rm, rmet = reports_nlp.train_and_evaluate("reports-1")
    registry.save("reports", "reports-1", rm, rmet, _card(
        "Citizen report classifier reports-1", "Sorts citizen notes into drain / bin / burning / other, and flags urgent ones.",
        "TF-IDF on words and character pieces + logistic regression.", rmet,
        "Trained on template-generated notes (English, Pidgin, some Twi/Ga words); test uses unseen templates. "
        "Must be retrained on real reports."), root)
    registry.set_roles("reports", "reports-1", None, root)
    summary["reports"] = rmet

    summary["seconds"] = round(time.time() - t0)
    (root / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    return summary
