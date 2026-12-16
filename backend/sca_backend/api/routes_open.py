"""Public pages: the citizen's simple zone status, and the open data portal (CLARIFY §5).

Open data is zone-level only, delayed by an hour (live alerts must come from
the AMA, not from someone watching raw numbers), and never includes device
IDs, report photos, exact report locations or anything about a person.
"""
from __future__ import annotations

import csv
import io
from datetime import timedelta

from fastapi import APIRouter, Request
from fastapi.responses import Response

from ..db import connection
from ..rules import status_for
from .common import iso, rt
from .errors import ApiError
from .routes_data import latest_flood_risk

router = APIRouter(tags=["public"])
OPEN_DELAY = timedelta(hours=1)
WORDS = {"safe": "Normal", "watch": "Watch", "danger": "Act now", "offline": "No data"}


@router.get("/zones/{zone_id}/status")
def zone_status(zone_id: str, request: Request) -> dict:
    """Plain-words status for the citizen app: flood and air, nothing more."""
    now = rt(request).now()
    with connection() as conn:
        z = conn.execute("SELECT name FROM zones WHERE zone_id = %s", (zone_id,)).fetchone()
        if not z:
            raise ApiError(404, "not_found", "No such zone.")
        flood = latest_flood_risk(conn, zone_id, now)
        air = conn.execute(
            """SELECT avg(l.value) AS v FROM sensors s JOIN latest_readings l USING (sensor_id)
               WHERE s.zone_id = %s AND s.type = 'air' AND l.ts > %s""",
            (zone_id, now - timedelta(minutes=45)),
        ).fetchone()["v"]
    air_status = status_for("air", air)
    return {"zoneId": zone_id, "zoneName": z["name"], "at": iso(now),
            "flood": {"status": flood["status"], "words": WORDS[flood["status"]]},
            "air": {"status": air_status, "words": WORDS[air_status], "pm25": None if air is None else round(air)}}


OPEN_SQL = """
SELECT date_trunc('hour', r.ts) AS hour, s.zone_id, s.type,
       round(avg(r.value)::numeric, 1) AS avg, round(max(r.value)::numeric, 1) AS max, count(*) AS readings
FROM readings r JOIN sensors s USING (sensor_id)
WHERE r.ts >= %(t0)s AND r.ts < %(t1)s AND s.zone_id <> 'stress'
GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
"""


@router.get("/open/hourly")
def open_hourly(request: Request, days: int = 7, format: str = "json"):
    """Hourly zone averages for drains, bins, air and rain (CC BY 4.0). Delayed by one hour."""
    days = max(1, min(days, 90))
    t1 = (rt(request).now() - OPEN_DELAY).replace(minute=0, second=0, microsecond=0)
    t0 = t1 - timedelta(days=days)
    with connection() as conn:
        rows = conn.execute(OPEN_SQL, {"t0": t0, "t1": t1}).fetchall()
    data = [{"hour": iso(r["hour"]), "zoneId": r["zone_id"], "type": r["type"], "avg": float(r["avg"]),
             "max": float(r["max"]), "readings": r["readings"]} for r in rows]
    if format == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=["hour", "zoneId", "type", "avg", "max", "readings"])
        w.writeheader()
        w.writerows(data)
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=smartcity-accra-hourly.csv"})
    return {"licence": "CC BY 4.0", "simulated": True, "delayedBy": "1 hour", "from": iso(t0), "to": iso(t1),
            "rows": data}


@router.get("/open/daily")
def open_daily(request: Request, zone: str | None = None, start: str | None = None, end: str | None = None,
               format: str = "json"):
    """Daily zone indicators over the whole archive, computed by the MapReduce batch layer (CC BY 4.0).

    Filled by ``sca-mr pipeline`` and ``sca-mr load-db`` (see mapreduce/README.md). Empty until the
    batch job has run. ``start`` and ``end`` are YYYY-MM-DD; at most 5 years are returned.
    """
    sql = ["SELECT zone_id, day, stats FROM zone_daily_stats WHERE zone_id <> 'stress'"]
    args: list = []
    if zone:
        sql.append("AND zone_id = %s")
        args.append(zone)
    if start:
        sql.append("AND day >= %s::date")
        args.append(start)
    if end:
        sql.append("AND day <= %s::date")
        args.append(end)
    sql.append("ORDER BY day, zone_id LIMIT 4000")
    try:
        with connection() as conn:
            rows = conn.execute(" ".join(sql), args).fetchall()
    except Exception as e:  # table missing (batch never run) or a bad date
        raise ApiError(400, "bad_request", "Could not read the daily indicators.") from e
    fields = ["pm25_mean", "pm25_over_who24h", "bin_full_share", "flood_drain_hours", "drain_max", "rain_mm",
              "uptime", "sensors", "readings"]
    data = [{"day": r["day"].isoformat(), "zoneId": r["zone_id"], **{f: r["stats"].get(f) for f in fields}} for r in rows]
    if format == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=["day", "zoneId", *fields])
        w.writeheader()
        w.writerows(data)
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=smartcity-accra-daily.csv"})
    return {"licence": "CC BY 4.0", "simulated": True, "source": "MapReduce batch layer (sca-mr)",
            "rows": data}


SDG_SQL = """
WITH h AS (
  SELECT date_trunc('hour', r.ts) AS hour, s.zone_id, s.type, s.sensor_id, max(r.value) AS v
  FROM readings r JOIN sensors s USING (sensor_id)
  WHERE r.ts >= %(t0)s AND r.ts < %(t1)s AND s.zone_id <> 'stress'
  GROUP BY 1, 2, 3, 4
)
SELECT z.zone_id,
  (SELECT avg(v) FROM h WHERE h.zone_id = z.zone_id AND type = 'air') AS pm25_mean,
  (SELECT count(*) FILTER (WHERE v >= 90)::float / nullif(count(*), 0) FROM h WHERE h.zone_id = z.zone_id AND type = 'bin') AS bin_full_share,
  (SELECT count(*) FROM h WHERE h.zone_id = z.zone_id AND type = 'bin') AS bin_hours,
  (SELECT count(DISTINCT hour) FROM h WHERE h.zone_id = z.zone_id AND type = 'drain' AND v >= 80) AS flood_hours,
  (SELECT count(*) FROM (SELECT date_trunc('day', hour) FROM h WHERE h.zone_id = z.zone_id AND type = 'air'
     GROUP BY 1 HAVING avg(v) >= 15) d) AS air_days_over,
  (SELECT count(DISTINCT date_trunc('day', hour)) FROM h WHERE h.zone_id = z.zone_id AND type = 'air') AS air_days,
  (SELECT coalesce(sum(delivered), 0) FROM alerts a WHERE z.zone_id = ANY(a.zone_ids) AND a.is_public
     AND a.sent_at >= %(t0)s AND a.sent_at < %(t1)s) AS people_warned,
  (SELECT count(*) FROM collections c JOIN sensors s USING (sensor_id)
     WHERE s.zone_id = z.zone_id AND c.at >= %(t0)s AND c.at < %(t1)s) AS bins_emptied
FROM zones z WHERE z.zone_id <> 'stress' ORDER BY z.zone_id
"""


@router.get("/open/sdg")
def open_sdg(request: Request, days: int = 30) -> dict:
    """SDG 11 indicators per zone, worked out from the platform's (simulated) data.

    These are local stand-ins for the official indicators, which are national and yearly:
      11.6.2  mean PM2.5 (WHO guideline: 5 annual, 15 over 24 h)
      11.6.1  share of bin-hours with the bin over 90% (waste not under control)
      11.5    hours with a drain at flood level, and people warned by SMS before it
    """
    days = max(1, min(days, 365))
    t1 = rt(request).now() - OPEN_DELAY
    t0 = t1 - timedelta(days=days)
    with connection() as conn:
        rows = conn.execute(SDG_SQL, {"t0": t0, "t1": t1}).fetchall()
    zones = []
    for r in rows:
        zones.append({
            "zoneId": r["zone_id"],
            "pm25Mean": None if r["pm25_mean"] is None else round(r["pm25_mean"], 1),
            "airDaysOverWho24h": r["air_days_over"], "airDays": r["air_days"],
            "binFullShare": None if r["bin_full_share"] is None else round(r["bin_full_share"], 3),
            "binHours": r["bin_hours"], "binsEmptied": r["bins_emptied"],
            "floodHours": r["flood_hours"], "peopleWarned": r["people_warned"],
        })
    return {"period": {"from": iso(t0), "to": iso(t1), "days": days}, "simulated": True,
            "guidelines": {"pm25Annual": 5, "pm25Daily": 15},
            "indicators": {
                "11.6.2": "Annual mean PM2.5 in cities (here: mean over the period, per zone)",
                "11.6.1": "Municipal solid waste collected and managed (here: share of bin-hours over 90% full, lower is better)",
                "11.5": "Deaths and people affected by disasters (here: flood-level drain hours and people warned in time)",
            },
            "zones": zones}


@router.get("/open/summary")
def open_summary(request: Request) -> dict:
    """Headline numbers for the open data portal."""
    t1 = rt(request).now() - OPEN_DELAY
    t0 = t1 - timedelta(days=30)
    with connection() as conn:
        r = conn.execute(
            """SELECT
                 (SELECT count(*) FROM alerts WHERE sent_at BETWEEN %(t0)s AND %(t1)s AND is_public) AS alerts_sent,
                 (SELECT count(*) FROM reports WHERE created_at BETWEEN %(t0)s AND %(t1)s) AS reports,
                 (SELECT count(*) FROM reports WHERE created_at BETWEEN %(t0)s AND %(t1)s AND status = 'fixed') AS reports_fixed,
                 (SELECT count(*) FROM collections WHERE at BETWEEN %(t0)s AND %(t1)s) AS bins_emptied""",
            {"t0": t0, "t1": t1},
        ).fetchone()
    return {"period": {"from": iso(t0), "to": iso(t1)}, "alertsSent": r["alerts_sent"], "reports": r["reports"],
            "reportsFixed": r["reports_fixed"], "binsEmptied": r["bins_emptied"], "simulated": True}
