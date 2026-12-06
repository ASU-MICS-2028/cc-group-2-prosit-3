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


@router.get("/open/summary")
def open_summary(request: Request) -> dict:
    """Headline numbers for the open data portal and the SDG 11 panel (filled in Stage 6)."""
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
