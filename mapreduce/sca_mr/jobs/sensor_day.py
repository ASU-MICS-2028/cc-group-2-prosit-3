"""Job 1, sensor_day: one row per sensor per day, from raw readings.

Input:  the ``readings`` export (``sensor_id,ts,value,...`` CSV, as written by
        ``sca-sim backfill`` or ``COPY readings TO ... CSV``).
Output: key ``SENSOR|YYYY-MM-DD``, value with the day's time-weighted figures.

Why a reducer and not a simple average: gateways report *by exception* (only when
a value changes, plus a heartbeat), and readings buffered during an internet
outage arrive late and out of order. So the reducer sorts each sensor-day by
time (a *secondary sort*) and lets every reading count until the next one, for
at most 45 minutes. That gives true minutes-above-threshold, the time-weighted
mean, rain in mm, and how much of the day the sensor was covered (uptime).

A reading in the last 45 minutes of a day still counts into the next day, so the
mapper also sends it to the next day's key with a negative time (a carry-in).
This is the usual MapReduce trick for windows that cross a key boundary.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable

from ..engine import Job, Key, Pair
from ..registry import DAY, STALE_SECONDS, THRESHOLDS, sensors


def mapper(line: str) -> Iterable[Pair]:
    if line.startswith("sensor_id") or not line.strip():
        return
    parts = line.split(",", 3)
    if len(parts) < 3 or parts[2] == "":
        return  # a missing value (sensor fault) is not a reading
    sid, ts, raw = parts[0], parts[1], parts[2]
    if sid not in sensors():
        return  # load-test sensors and unknown devices are ignored
    try:
        value = float(raw)
        day = ts[:10]
        sec = int(ts[11:13]) * 3600 + int(ts[14:16]) * 60 + int(ts[17:19])
    except (ValueError, IndexError):
        return
    yield (sid, day), [sec, value]
    if sec >= DAY - STALE_SECONDS:  # carry-in for the next day
        nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
        yield (sid, nxt), [sec - DAY, value]


def reducer(key: Key, values: Iterable[list]) -> Iterable[Pair]:
    sid, day = key
    meta = sensors()[sid]
    kind = meta["type"]
    pts = sorted({int(s): v for s, v in values}.items())  # secondary sort by time, drop duplicates
    own = [(s, v) for s, v in pts if s >= 0]
    if not own:
        return  # only a carry-in: the sensor said nothing that day
    watch, danger = THRESHOLDS.get(kind, (None, None))
    covered = weighted = over_watch = over_danger = rain_mm = 0.0
    for i, (s, v) in enumerate(pts):
        end = pts[i + 1][0] if i + 1 < len(pts) else DAY
        start, stop = max(s, 0), min(end, s + STALE_SECONDS, DAY)
        dt = stop - start
        if dt <= 0:
            continue
        covered += dt
        weighted += v * dt
        if watch is not None and v >= watch:
            over_watch += dt
        if danger is not None and v >= danger:
            over_danger += dt
        if kind == "rain":
            rain_mm += v * dt / 3600  # mm/h held for dt seconds
    gaps = [b[0] - a[0] for a, b in zip(own, own[1:])]
    out = {
        "zone": meta["zone"], "type": kind,
        "readings": len(own),
        "covered_min": round(covered / 60, 1),
        "coverage": round(covered / DAY, 4),
        "mean": round(weighted / covered, 2) if covered else None,
        "min": min(v for _, v in own),
        "max": max(v for _, v in own),
        "watch_min": round(over_watch / 60, 1),
        "danger_min": round(over_danger / 60, 1),
        "longest_gap_min": round(max(gaps) / 60, 1) if gaps else None,
    }
    if kind == "rain":
        out["rain_mm"] = round(rain_mm, 2)
    yield (sid, day), out


JOB = Job(name="sensor_day", mapper=mapper, reducer=reducer,
          description="Per sensor and day: time-weighted mean, minutes above watch/danger, rain mm, coverage")
