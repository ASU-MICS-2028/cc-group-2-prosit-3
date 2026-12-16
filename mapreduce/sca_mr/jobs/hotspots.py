"""Job 3, hotspots: which drains and bins spend the most time in danger, per year.

Input:  the output of ``sensor_day``.
Output: key ``YEAR|SENSOR``, value with hours at watch and danger level, the
        number of days that reached danger, the worst reading and coverage.

This is the evidence for planning: a drain that sits at flood level for many
hours every rainy season needs desilting or a bigger culvert, and a bin that is
full most afternoons needs a bigger skip or a second daily pick-up. ``sca-mr
report`` ranks the result (a top-N over a small output, done on the driver).
"""
from __future__ import annotations

from typing import Iterable

from ..engine import Job, Key, Pair, decode
from ..registry import sensors


def mapper(line: str) -> Iterable[Pair]:
    (sid, day), v = decode(line)
    if v["type"] not in ("drain", "bin", "air"):
        return
    yield (day[:4], sid), [v["watch_min"], v["danger_min"], 1, 1 if v["danger_min"] > 0 else 0, v["max"], v["covered_min"]]


def combiner(key: Key, values: Iterable[list]) -> Iterable[Pair]:
    w = d = days = ddays = cov = 0.0
    mx = 0.0
    for a in values:
        w, d, days, ddays, cov = w + a[0], d + a[1], days + a[2], ddays + a[3], cov + a[5]
        mx = max(mx, a[4])
    yield key, [w, d, days, ddays, mx, cov]


def reducer(key: Key, values: Iterable[list]) -> Iterable[Pair]:
    (_, (w, d, days, ddays, mx, cov)), = combiner(key, values)
    meta = sensors()[key[1]]
    yield key, {
        "zone": meta["zone"], "type": meta["type"], "place": meta["place"],
        "watch_hours": round(w / 60, 1), "danger_hours": round(d / 60, 1),
        "days": int(days), "danger_days": int(ddays), "max": mx,
        "coverage": round(cov / (days * 1440), 4) if days else None,
    }


JOB = Job(name="hotspots", mapper=mapper, combiner=combiner, reducer=reducer,
          description="Per sensor and year: hours at watch/danger level and danger days")
