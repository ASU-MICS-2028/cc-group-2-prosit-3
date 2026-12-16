"""Job 2, zone_daily: SDG 11 and operations indicators per zone per day.

Input:  the output of ``sensor_day`` (jobs are chained, as in a Hadoop workflow).
Output: key ``ZONE|YYYY-MM-DD``, value with:

* ``pm25_mean``          time-weighted daily mean PM2.5 (SDG 11.6.2), and
  ``pm25_over_who24h``   whether it is above the WHO 24-hour guideline (15 ug/m3)
* ``bin_full_share``     share of bin-time with a bin over 90% (local SDG 11.6.1 stand-in, lower is better)
* ``flood_drain_hours``  drain-hours at flood level (>= 80%), summed over the zone's drains
* ``rain_mm``            rain that day (mean of the zone's gauges)
* ``uptime``             share of sensor-time with a fresh reading (target: 99.5%)

The combiner adds up partial sums inside each map task, so only one small record
per zone-day leaves a map task instead of one per sensor.
"""
from __future__ import annotations

from typing import Iterable

from ..engine import Job, Key, Pair, decode

SUM_FIELDS = ("air_w", "air_t", "bin_full", "bin_t", "drain_flood", "rain_mm", "rain_n", "covered", "sensors", "readings")


def mapper(line: str) -> Iterable[Pair]:
    (sid, day), v = decode(line)
    p = dict.fromkeys(SUM_FIELDS, 0.0)
    p["covered"], p["sensors"], p["readings"] = v["covered_min"], 1, v["readings"]
    p["drain_max"] = 0.0
    if v["type"] == "air" and v["mean"] is not None:
        p["air_w"], p["air_t"] = v["mean"] * v["covered_min"], v["covered_min"]
    elif v["type"] == "bin":
        p["bin_full"], p["bin_t"] = v["danger_min"], v["covered_min"]
    elif v["type"] == "drain":
        p["drain_flood"], p["drain_max"] = v["danger_min"], v["max"]
    elif v["type"] == "rain":
        p["rain_mm"], p["rain_n"] = v.get("rain_mm", 0.0), 1
    yield (v["zone"], day), p


def combiner(key: Key, values: Iterable[dict]) -> Iterable[Pair]:
    total = dict.fromkeys(SUM_FIELDS, 0.0)
    total["drain_max"] = 0.0
    for p in values:
        for f in SUM_FIELDS:
            total[f] += p[f]
        total["drain_max"] = max(total["drain_max"], p["drain_max"])
    yield key, total


def reducer(key: Key, values: Iterable[dict]) -> Iterable[Pair]:
    (_, t), = combiner(key, values)  # same sums, then the final figures
    pm = t["air_w"] / t["air_t"] if t["air_t"] else None
    yield key, {
        "pm25_mean": None if pm is None else round(pm, 1),
        "pm25_over_who24h": None if pm is None else pm > 15.0,
        "bin_full_share": round(t["bin_full"] / t["bin_t"], 4) if t["bin_t"] else None,
        "flood_drain_hours": round(t["drain_flood"] / 60, 2),
        "drain_max": round(t["drain_max"], 1),
        "rain_mm": round(t["rain_mm"] / t["rain_n"], 1) if t["rain_n"] else None,
        "uptime": round(t["covered"] / (t["sensors"] * 1440), 4) if t["sensors"] else None,
        "sensors": int(t["sensors"]),
        "readings": int(t["readings"]),
    }


JOB = Job(name="zone_daily", mapper=mapper, combiner=combiner, reducer=reducer,
          description="Per zone and day: PM2.5 mean, bin-full share, flood drain-hours, rain, uptime")
