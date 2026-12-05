"""Field work: the collector route, emptied bins and citizen reports."""

import json
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from sca_core.access import check_zone, require_role
from sca_core.route import Bin, plan
from sca_core.rules import health_for, status_for
from sca_core.triage import triage

from ..deps import Caller, Conn, Now
from ..errors import ApiError, bad_request, not_found
from ..jsonutil import z

router = APIRouter(tags=["field"])

# Who handles each kind of citizen report (same as frontend stores/field.ts).
TEAMS = {"drain": "Drain crew", "bin": "Waste collectors", "burning": "Environmental health officer"}
# A phone may send this many reports per hour, to limit spam without asking who they are.
REPORTS_PER_HOUR = 10


# ------------------------------------------------------------ collector ----


@router.get("/collector/route")
def collector_route(conn: Conn, who: Caller, now: Now):
    """Bins in the collector's zone in visiting order, plus waste tasks sent today."""
    require_role(who, "collector")
    if who.zone_id is None:
        raise ApiError(403, "Collector accounts must be tied to one zone.")
    rows = conn.execute(
        """
        SELECT s.sensor_id, s.place, s.lat, s.lng, s.in_maintenance, st.last_ts, st.last_value, st.battery,
               (SELECT predicted_full_at FROM bin_forecasts f WHERE f.sensor_id = s.sensor_id
                ORDER BY at DESC LIMIT 1) AS predicted_full_at,
               (SELECT max(emptied_at) FROM bin_collections c WHERE c.sensor_id = s.sensor_id) AS emptied_at
        FROM sensors s JOIN sensor_state st USING (sensor_id)
        WHERE s.zone_id = %s AND s.type = 'bin'
        """,
        (who.zone_id,),
    ).fetchall()

    bins, info = [], {}
    for r in rows:
        health = health_for(
            battery=r["battery"], last_seen_at=r["last_ts"], now=now, in_maintenance=r["in_maintenance"]
        )
        # Emptied after the last reading: treat as empty until the sensor reports again.
        emptied = r["emptied_at"] is not None and (r["last_ts"] is None or r["emptied_at"] >= r["last_ts"])
        fill = 0.0 if emptied else (None if health == "offline" else r["last_value"])
        bins.append(
            Bin(
                r["sensor_id"],
                r["place"],
                r["lat"],
                r["lng"],
                fill,
                None if emptied else r["predicted_full_at"],
                offline=health == "offline" and not emptied,
            )
        )
        info[r["sensor_id"]] = {"health": health, "emptiedAt": r["emptied_at"], "lastReadingAt": r["last_ts"]}

    route, later = plan(bins, now)

    def stop(order, s):
        b = s.bin
        return {
            "order": order,
            "sensorId": b.sensor_id,
            "place": b.place,
            "lat": b.lat,
            "lng": b.lng,
            "fill": b.fill,
            "status": "offline" if b.offline else status_for("bin", b.fill),
            "reason": s.reason,
            "predictedFullAt": b.predicted_full_at,
            **info[b.sensor_id],
        }

    tasks = conn.execute(
        """SELECT id, title, messages, sent_at FROM alerts
           WHERE kind = 'waste' AND (zone_id = %s OR scope = 'all') AND sent_at >= %s
           ORDER BY sent_at DESC""",
        (who.zone_id, now - timedelta(hours=24)),
    ).fetchall()
    return z(
        {
            "zoneId": who.zone_id,
            "generatedAt": now,
            "stops": [stop(i + 1, s) for i, s in enumerate(route)],
            "later": [stop(None, s) for s in later],
            "tasks": [
                {"alertId": t["id"], "title": t["title"], "message": t["messages"]["en"], "sentAt": t["sent_at"]}
                for t in tasks
            ],
        }
    )


@router.post("/bins/{sensor_id}/emptied")
def bin_emptied(sensor_id: str, conn: Conn, who: Caller, now: Now):
    """A collector records that they emptied a bin."""
    require_role(who, "collector")
    s = conn.execute("SELECT type, zone_id FROM sensors WHERE sensor_id = %s", (sensor_id,)).fetchone()
    if s is None or s["type"] != "bin":
        raise not_found(f"No bin {sensor_id}.")
    check_zone(who, s["zone_id"])
    conn.execute(
        "INSERT INTO bin_collections (sensor_id, emptied_at, collector_id) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
        (sensor_id, now, who.user_id),
    )
    conn.execute(
        "INSERT INTO audit (at, subject, who, role, action) VALUES (%s, %s, %s, 'collector', 'emptied')",
        (now, sensor_id, who.user_id),
    )
    return z({"sensorId": sensor_id, "emptiedAt": now, "by": who.user_id})


# -------------------------------------------------------------- reports ----


class NewReport(BaseModel):
    """Contract §6.6. No name or phone number is collected."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["drain", "bin", "burning"]
    zoneId: Literal["east-legon", "makola"]
    place: str = Field(min_length=2, max_length=120)
    note: str = Field("", max_length=500)
    photo: None = None  # photo upload comes later (S3 upload link)


def _report(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "ref": r["ref"],
        "kind": r["kind"],
        "zoneId": r["zone_id"],
        "place": r["place"],
        "note": r["note"],
        "hasPhoto": r["photo"] is not None,
        "category": r["category"],
        "urgent": r["urgent"],
        "status": r["status"],
        "assignedTo": r["assigned_to"],
        "createdAt": r["created_at"],
        "updatedAt": r["updated_at"],
    }


@router.post("/reports", status_code=201)
def new_report(report: NewReport, conn: Conn, who: Caller, now: Now):
    """A citizen reports a problem. Identified only by a hash of their device ID."""
    require_role(who, "citizen")
    recent = conn.execute(
        "SELECT count(*) AS n FROM reports WHERE device_hash = %s AND created_at > %s",
        (who.device_hash, now - timedelta(hours=1)),
    ).fetchone()["n"]
    if recent >= REPORTS_PER_HOUR:
        raise ApiError(429, "Too many reports from this phone. Please try again later.", code="rate_limited")
    r = conn.execute(
        """INSERT INTO reports (device_hash, kind, zone_id, place, note, category, urgent, created_at, updated_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING ref, status, created_at""",
        (
            who.device_hash,
            report.kind,
            report.zoneId,
            report.place.strip(),
            report.note.strip(),
            *triage(report.kind, report.note),
            now,
            now,
        ),
    ).fetchone()
    return z({"ref": r["ref"], "status": r["status"], "createdAt": r["created_at"]})


@router.get("/reports/mine")
def my_reports(conn: Conn, who: Caller):
    """The reports sent from this phone."""
    require_role(who, "citizen")
    rows = conn.execute(
        "SELECT * FROM reports WHERE device_hash = %s"
        " ORDER BY created_at DESC, substring(ref from 3)::int DESC LIMIT 50",
        (who.device_hash,),
    ).fetchall()
    return z([_report(r) for r in rows])


@router.get("/reports")
def all_reports(
    conn: Conn,
    who: Caller,
    zone: Literal["east-legon", "makola"] | None = None,
    status: Literal["received", "assigned", "fixed"] | None = None,
    limit: int = Query(100, ge=1, le=500),
):
    """All citizen reports for AMA, urgent open ones first. Device IDs are never shown."""
    require_role(who, "ama")
    if zone:
        check_zone(who, zone)
    zones = [zone] if zone else ([who.zone_id] if who.zone_id else None)
    rows = conn.execute(
        """SELECT * FROM reports WHERE (%(z)s::text[] IS NULL OR zone_id = ANY(%(z)s))
             AND (%(s)s::text IS NULL OR status = %(s)s)
           ORDER BY (urgent AND status <> 'fixed') DESC, created_at DESC,
                    substring(ref from 3)::int DESC LIMIT %(l)s""",
        {"z": zones, "s": status, "l": limit},
    ).fetchall()
    return z([_report(r) for r in rows])


class ReportUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["received", "assigned", "fixed"] | None = None
    assignedTo: str | None = Field(None, max_length=80)


@router.patch("/reports/{ref}")
def update_report(ref: str, change: ReportUpdate, conn: Conn, who: Caller, now: Now):
    """AMA assigns a report to a team or marks it fixed. Assigning without a team uses the usual team."""
    require_role(who, "ama")
    r = conn.execute("SELECT * FROM reports WHERE ref = %s FOR UPDATE", (ref,)).fetchone()
    if r is None:
        raise not_found(f"No report {ref}.")
    check_zone(who, r["zone_id"])
    if change.status is None and change.assignedTo is None:
        raise bad_request("Send status and/or assignedTo.")
    status = change.status or r["status"]
    team = change.assignedTo or r["assigned_to"] or (TEAMS[r["kind"]] if status != "received" else None)
    conn.execute(
        "UPDATE reports SET status = %s, assigned_to = %s, updated_at = %s WHERE ref = %s", (status, team, now, ref)
    )
    conn.execute(
        "INSERT INTO audit (at, subject, who, role, action, detail) VALUES (%s, %s, %s, 'ama', 'update-report', %s)",
        (
            now,
            ref,
            who.user_id,
            json.dumps(
                {
                    "before": {"status": r["status"], "assignedTo": r["assigned_to"]},
                    "after": {"status": status, "assignedTo": team},
                }
            ),
        ),
    )
    return z(_report(conn.execute("SELECT * FROM reports WHERE ref = %s", (ref,)).fetchone()))
