"""Open data, citizen feedback and impact metrics (brief, week 4).

Open data is aggregated per zone and hour: no sensor IDs, no device data, no
people. Anyone may read it without logging in.
"""

import csv
import io
from datetime import datetime, timedelta
from typing import Any, Literal

import psycopg
from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from sca_core.access import require_role

from ..deps import Caller, Conn, Now
from ..errors import bad_request, conflict, not_found
from ..jsonutil import iso, z

router = APIRouter(tags=["open data and impact"])

# Normal reporting interval per type (contract §3.3), for the uptime measure.
EXPECTED_EVERY = {"drain": 5, "bin": 15, "air": 10, "rain": 5}
LICENCE = "Draft: open licence to be confirmed (proposed CC BY 4.0)"
MAX_OPEN_DAYS = 31


# ------------------------------------------------------------ open data ----


def _range(start: datetime | None, end: datetime | None, now: datetime, max_days: int) -> tuple[datetime, datetime]:
    end = min(end or now, now)
    start = start or end - timedelta(days=1)
    if start >= end:
        raise bad_request("'from' must be before 'to'.")
    if end - start > timedelta(days=max_days):
        raise bad_request(f"Ask for at most {max_days} days at a time.")
    return start, end


@router.get("/open/hourly")
def open_hourly(
    conn: Conn,
    now: Now,
    zone: Literal["east-legon", "makola"],
    type: Literal["drain", "bin", "air", "rain"],
    from_: datetime | None = Query(None, alias="from"),
    to: datetime | None = None,
    format: Literal["json", "csv"] = "json",
):
    """Hourly zone averages. Public: no login. `format=csv` downloads a spreadsheet file."""
    start, end = _range(from_, to, now, MAX_OPEN_DAYS)
    rows = conn.execute(
        """SELECT date_bin('1 hour', r.ts, TIMESTAMPTZ '2000-01-01Z') AS hour,
                  round(avg(r.value)::numeric, 1)::float AS mean, min(r.value) AS min, max(r.value) AS max,
                  count(DISTINCT r.sensor_id) AS sensors
           FROM readings r JOIN sensors s USING (sensor_id)
           WHERE s.zone_id = %s AND s.type = %s AND r.ts >= %s AND r.ts < %s AND r.value IS NOT NULL
           GROUP BY 1 ORDER BY 1""",
        (zone, type, start, end),
    ).fetchall()
    unit = {"drain": "percent", "bin": "percent", "air": "ug/m3", "rain": "mm/h"}[type]
    if format == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["hour_utc", "zone", "measure", "unit", "mean", "min", "max", "sensors"])
        for r in rows:
            w.writerow([iso(r["hour"]), zone, type, unit, r["mean"], r["min"], r["max"], r["sensors"]])
        name = f"smartcity-accra_{zone}_{type}_{start:%Y%m%d}.csv"
        return Response(
            buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'}
        )
    return z(
        {
            "zoneId": zone,
            "measure": type,
            "unit": unit,
            "from": start,
            "to": end,
            "simulated": True,
            "licence": LICENCE,
            "hours": [
                {"hour": r["hour"], "mean": r["mean"], "min": r["min"], "max": r["max"], "sensors": r["sensors"]}
                for r in rows
            ],
        }
    )


# ------------------------------------------------------- alert feedback ----


class Feedback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    useful: bool
    comment: str = Field("", max_length=280)


@router.post("/alerts/{alert_id}/feedback", status_code=201)
def alert_feedback(alert_id: str, body: Feedback, conn: Conn, who: Caller, now: Now):
    """A citizen says whether a public alert was useful. One answer per phone."""
    require_role(who, "citizen")
    a = conn.execute("SELECT is_public FROM alerts WHERE id = %s", (alert_id,)).fetchone()
    if a is None or not a["is_public"]:
        raise not_found(f"No public alert {alert_id}.")
    added = conn.execute(
        """INSERT INTO alert_feedback (alert_id, device_hash, useful, comment, at) VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT DO NOTHING""",
        (alert_id, who.device_hash, body.useful, body.comment.strip(), now),
    ).rowcount
    if not added:
        raise conflict("You already gave feedback on this alert.")
    return {"alertId": alert_id, "useful": body.useful}


# ------------------------------------------------------- impact metrics ----


def _median_minutes(conn: psycopg.Connection, sql: str, args: dict[str, Any]) -> float | None:
    v = conn.execute(f"SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY m) AS v FROM ({sql}) t", args).fetchone()["v"]
    return None if v is None else round(v, 1)


def metrics(conn: psycopg.Connection, start: datetime, end: datetime) -> dict[str, Any]:
    # Events count if they happen up to and including `to`; reading slots
    # (uptime) use a half-open window so each slot is counted once.
    args = {"from": start, "to": end}

    # Sensor uptime: share of expected reporting slots that had at least one reading.
    uptime = conn.execute(
        """SELECT s.type,
                  -- FILTER: a sensor with no readings gives one all-NULL row, which
                  -- count(DISTINCT (a, b)) would otherwise count as a slot.
                  count(DISTINCT (r.sensor_id, date_bin(make_interval(mins => e.every), r.ts,
                                                         TIMESTAMPTZ '2000-01-01Z')))
                    FILTER (WHERE r.sensor_id IS NOT NULL) AS got,
                  e.every
           FROM sensors s
           JOIN unnest(%(types)s::text[], %(every)s::int[]) AS e(type, every) ON e.type = s.type
           LEFT JOIN readings r ON r.sensor_id = s.sensor_id AND r.ts >= %(from)s AND r.ts < %(to)s
           GROUP BY s.type, e.every""",
        {**args, "types": list(EXPECTED_EVERY), "every": list(EXPECTED_EVERY.values())},
    ).fetchall()
    n_sensors = {r["type"]: r["n"] for r in conn.execute("SELECT type, count(*) AS n FROM sensors GROUP BY type")}
    minutes = (end - start).total_seconds() / 60
    by_type = {}
    got_all = expected_all = 0
    for u in uptime:
        expected = n_sensors[u["type"]] * int(minutes // u["every"])
        got_all += u["got"]
        expected_all += expected
        by_type[u["type"]] = round(100 * u["got"] / expected, 1) if expected else None

    sug = conn.execute(
        """SELECT count(*) AS total,
                  count(*) FILTER (WHERE state = 'sent') AS sent,
                  count(*) FILTER (WHERE state = 'rejected') AS rejected,
                  count(*) FILTER (WHERE escalated) AS escalated
           FROM suggestions WHERE created_at >= %(from)s AND created_at <= %(to)s""",
        args,
    ).fetchone()
    review_min = _median_minutes(
        conn,
        """SELECT extract(epoch FROM a.sent_at - s.created_at) / 60 AS m
           FROM alerts a JOIN suggestions s ON s.id = a.suggestion_id
           WHERE a.sent_at >= %(from)s AND a.sent_at <= %(to)s""",
        args,
    )
    ack_min = _median_minutes(
        conn,
        """SELECT extract(epoch FROM min(k.at) - a.sent_at) / 60 AS m
           FROM alerts a JOIN alert_acks k ON k.alert_id = a.id
           WHERE a.sent_at >= %(from)s AND a.sent_at <= %(to)s GROUP BY a.id, a.sent_at""",
        args,
    )
    alerts = conn.execute(
        """SELECT count(*) AS n, coalesce(sum((delivery->>'total')::int), 0) AS reached
           FROM alerts WHERE sent_at >= %(from)s AND sent_at <= %(to)s""",
        args,
    ).fetchone()
    fb = conn.execute(
        """SELECT count(*) AS n, count(*) FILTER (WHERE useful) AS useful
           FROM alert_feedback WHERE at >= %(from)s AND at <= %(to)s""",
        args,
    ).fetchone()
    rep = conn.execute(
        """SELECT count(*) AS n, count(*) FILTER (WHERE status = 'fixed') AS fixed
           FROM reports WHERE created_at >= %(from)s AND created_at <= %(to)s""",
        args,
    ).fetchone()
    fix_hours = _median_minutes(
        conn,
        """SELECT extract(epoch FROM updated_at - created_at) / 60 AS m FROM reports
           WHERE status = 'fixed' AND created_at >= %(from)s AND created_at <= %(to)s""",
        args,
    )
    emptied = conn.execute(
        "SELECT count(*) AS n FROM bin_collections WHERE emptied_at >= %(from)s AND emptied_at <= %(to)s", args
    ).fetchone()["n"]

    pct = lambda a, b: None if not b else round(100 * a / b, 1)  # noqa: E731
    return {
        "from": start,
        "to": end,
        "simulated": True,
        "sensors": {"uptimePercent": pct(got_all, expected_all), "uptimeTargetPercent": 99.5, "uptimeByType": by_type},
        "alerts": {
            "suggestions": sug["total"],
            "sent": sug["sent"],
            "rejected": sug["rejected"],
            "escalated": sug["escalated"],
            "rejectedPercent": pct(sug["rejected"], sug["sent"] + sug["rejected"]),
            "medianMinutesToSend": review_min,
            "medianMinutesToNadmoAck": ack_min,
            "peopleReached": alerts["reached"],
        },
        "community": {
            "feedbackAnswers": fb["n"],
            "foundUsefulPercent": pct(fb["useful"], fb["n"]),
            "reports": rep["n"],
            "reportsFixed": rep["fixed"],
            "medianHoursToFix": None if fix_hours is None else round(fix_hours / 60, 1),
        },
        "waste": {"binsEmptied": emptied},
    }


@router.get("/metrics")
def impact_metrics(
    conn: Conn, who: Caller, now: Now, from_: datetime | None = Query(None, alias="from"), to: datetime | None = None
):
    """Impact and service measures for AMA and admins (SDG 11 dashboard)."""
    require_role(who, "ama", "admin")
    start, end = _range(from_, to, now, 366)
    return z(metrics(conn, start, end))


@router.get("/open/metrics")
def open_metrics(conn: Conn, now: Now, from_: datetime | None = Query(None, alias="from"), to: datetime | None = None):
    """The same measures, public. They are counts and rates only."""
    start, end = _range(from_, to, now, 366)
    return z({**metrics(conn, start, end), "licence": LICENCE})
