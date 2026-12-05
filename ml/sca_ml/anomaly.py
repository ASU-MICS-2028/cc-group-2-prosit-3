"""Is this sensor telling the truth? Detects the four ways sensors usually fail.

Each detector is a small statistical rule, so an officer can understand why a
sensor was flagged. They run on each sensor's own readings (and, for
"silent", on its neighbours'):

* stuck   - the same value again and again for 90+ minutes (real readings
            always wobble a little);
* spike   - one reading far from both the one before and the one after;
* drift   - a drain's dry-weather level creeping up day after day (the sensor
            slowly losing calibration; real water would drain away);
* silent  - no readings for 45+ minutes while other sensors in the same zone
            are reporting (a dead battery or a broken radio, not a network cut).

Because the simulator logs every fault it injects (``data/faults.csv``), we
can measure how many real faults each detector catches and how many alarms
are false.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .data import SensorMeta

STUCK_MIN_READINGS = 6
STUCK_MIN_MINUTES = 90
SPIKE_JUMP = {"drain": 25.0, "bin": 30.0, "air": 60.0}
DRIFT_POINTS = 6.0
SILENT_MINUTES = 45


@dataclass
class Detection:
    sensor_id: str
    kind: str
    at: pd.Timestamp
    detail: str
    score: float


def detect_sensor(s: pd.Series, sensor_id: str, sensor_type: str) -> list[Detection]:
    """Run stuck/spike/drift on one sensor's readings (a time-indexed Series)."""
    out: list[Detection] = []
    s = s.dropna().sort_index()
    if len(s) < 3 or sensor_type == "rain":
        return out
    v = s.round(1)

    # stuck: identical consecutive values (ignore readings pinned at 0 or 100: a full bin really reads 100)
    run_id = (v != v.shift()).cumsum()
    for _, run in v.groupby(run_id):
        if len(run) >= STUCK_MIN_READINGS and 0.5 < run.iloc[0] < 99.5:
            span = (run.index[-1] - run.index[0]).total_seconds() / 60
            if span >= STUCK_MIN_MINUTES:
                at = run.index[STUCK_MIN_READINGS - 1]
                out.append(Detection(sensor_id, "stuck", at, f"{run.iloc[0]} repeated {len(run)} times", float(len(run))))

    # spike: far from both neighbours, which agree with each other
    jump = SPIKE_JUMP.get(sensor_type)
    if jump:
        prev, nxt = v.shift(1), v.shift(-1)
        is_spike = ((v - prev).abs() > jump) & ((v - nxt).abs() > jump) & ((prev - nxt).abs() < jump / 2)
        for t in v.index[is_spike.fillna(False)]:
            out.append(Detection(sensor_id, "spike", t, f"{v[t]} between {prev[t]} and {nxt[t]}", float(abs(v[t] - prev[t]))))

    # drift (drains): the dry-weather floor rising compared with the previous two weeks
    if sensor_type == "drain":
        daily_floor = s.resample("1D").quantile(0.1).dropna()
        baseline = daily_floor.shift(1).rolling(14, min_periods=5).median()
        excess = daily_floor - baseline
        flagged = (excess > DRIFT_POINTS) & (excess.shift(1) > DRIFT_POINTS)
        last_flag = None
        for day in excess.index[flagged.fillna(False)]:
            if last_flag is None or day - last_flag > pd.Timedelta(days=3):
                out.append(Detection(sensor_id, "drift", day + pd.Timedelta(days=1),
                                     f"dry-weather level {excess[day]:+.0f} points above its 2-week normal", float(excess[day])))
            last_flag = day
    return out


def detect_silent(readings: pd.DataFrame, reg: dict[str, SensorMeta]) -> list[Detection]:
    """Gaps of 45+ minutes in one sensor while its zone's gateway kept delivering others."""
    out: list[Detection] = []
    zone_last = readings.assign(zone=readings["sensor_id"].map(lambda x: reg[x].zone_id if x in reg else None))
    for sid, g in readings.groupby("sensor_id"):
        if sid not in reg:
            continue
        ts = g["ts"].sort_values()
        gaps = ts.diff()
        for i in np.where(gaps > pd.Timedelta(minutes=SILENT_MINUTES))[0]:
            start, end = ts.iloc[i - 1], ts.iloc[i]
            zone = reg[sid].zone_id
            # Only this sensor's fault if the rest of its zone kept reporting during the whole
            # gap (if the zone went quiet too, it is the gateway or the network, not this sensor).
            others = zone_last[(zone_last["zone"] == zone) & (zone_last["sensor_id"] != sid)
                               & (zone_last["ts"] > start) & (zone_last["ts"] < end)]["ts"].sort_values()
            marks = pd.concat([pd.Series([start]), others, pd.Series([end])], ignore_index=True)
            if marks.diff().max() <= pd.Timedelta(minutes=SILENT_MINUTES):
                out.append(Detection(sid, "silent", start + pd.Timedelta(minutes=SILENT_MINUTES),
                                     f"no readings for {(end - start).total_seconds() / 60:.0f} min", float((end - start).total_seconds() / 60)))
    return out


def detect_all(readings: pd.DataFrame, reg: dict[str, SensorMeta]) -> list[Detection]:
    out: list[Detection] = []
    for sid, g in readings.groupby("sensor_id"):
        if sid in reg:
            out += detect_sensor(g.set_index("ts")["value"], sid, reg[sid].type)
    return out + detect_silent(readings, reg)


MATCH = {"stuck": {"stuck"}, "spike": {"spike"}, "drift": {"drift"}, "dropout": {"silent"}, "dead": {"silent"}}


def evaluate(dets: list[Detection], faults: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> dict:
    """Recall per fault kind and overall precision, against the simulator's fault log."""
    f = faults.copy()
    f["start"] = pd.to_datetime(f["start"], utc=True)
    f["end"] = pd.to_datetime(f["end"], utc=True).fillna(end)
    f = f[(f["start"] >= start) & (f["start"] < end)]
    d = pd.DataFrame([x.__dict__ for x in dets]) if dets else pd.DataFrame(columns=["sensor_id", "kind", "at"])
    if not d.empty:
        d = d[(d["at"] >= start) & (d["at"] < end + pd.Timedelta(days=1))]
    out = {}
    for kind, wanted in MATCH.items():
        fk = f[f["kind"] == kind]
        if fk.empty:
            continue
        hit = 0
        for row in fk.itertuples():
            dd = d[(d["sensor_id"] == row.sensor_id) & d["kind"].isin(wanted)
                   & (d["at"] >= row.start - pd.Timedelta(minutes=15))
                   & (d["at"] <= row.end + pd.Timedelta(hours=2))]
            hit += int(not dd.empty)
        out[kind] = {"faults": len(fk), "caught": hit, "recall": round(hit / len(fk), 3)}
    # precision: a detection is right if it overlaps any fault of that sensor
    true = 0
    for row in d.itertuples():
        ff = f[(f["sensor_id"] == row.sensor_id) & (f["start"] - pd.Timedelta(minutes=15) <= row.at)
               & (f["end"] + pd.Timedelta(hours=2) >= row.at)]
        true += int(not ff.empty)
    out["detections"] = len(d)
    out["precision"] = round(true / max(len(d), 1), 3)
    return out
