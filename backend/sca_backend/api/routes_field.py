"""Field work: the collector's route and "mark as emptied"; citizen problem reports."""
from __future__ import annotations

import math
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from .. import workflow as wf
from ..db import connection
from ..rules import health_for, status_for
from .auth import User, device_hash, require
from .common import iso, rt
from .errors import ApiError

router = APIRouter(tags=["field"])


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    dy = (a[0] - b[0]) * 111_000
    dx = (a[1] - b[1]) * 111_000 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)


def nearest_neighbour(depot: tuple[float, float], stops: list[dict]) -> list[dict]:
    """Simple route: always drive to the closest bin not yet visited.
    The optimiser (Stage 5) replaces this when it has planned a route."""
    left, here, order = list(stops), depot, []
    while left:
        nxt = min(left, key=lambda s: _dist(here, (s["lat"], s["lng"])))
        order.append(nxt)
        left.remove(nxt)
        here = (nxt["lat"], nxt["lng"])
    return order


@router.get("/collector/route")
def route(request: Request, user: User = Depends(require("collector"))) -> dict:
    """Bins in the collector's own zone, in driving order, plus open tasks from the AMA."""
    now = rt(request).now()
    with connection() as conn:
        zone = conn.execute("SELECT zone_id, name, depot FROM zones WHERE zone_id = %s", (user.zone_id,)).fetchone()
        bins = conn.execute(
            """SELECT s.sensor_id, s.place, s.lat, s.lng, s.battery, s.last_seen_at, s.in_maintenance, l.ts, l.value,
                      (SELECT max(at) FROM collections c WHERE c.sensor_id = s.sensor_id) AS last_emptied,
                      (SELECT predicted_full_at FROM bin_forecasts f WHERE f.sensor_id = s.sensor_id
                         ORDER BY at DESC LIMIT 1) AS full_at
               FROM sensors s LEFT JOIN latest_readings l USING (sensor_id)
               WHERE s.zone_id = %s AND s.type = 'bin'""",
            (user.zone_id,),
        ).fetchall()
        tasks = conn.execute(
            "SELECT * FROM tasks WHERE zone_id = %s AND status = 'open' ORDER BY created_at DESC", (user.zone_id,)
        ).fetchall()
    stops = []
    for b in bins:
        health = health_for(b["battery"], b["last_seen_at"], b["in_maintenance"], now)
        value = b["value"] if health != "offline" else None
        stops.append({
            "sensorId": b["sensor_id"], "place": b["place"], "lat": b["lat"], "lng": b["lng"],
            "fill": None if value is None else round(value), "status": status_for("bin", value),
            "health": health, "lastEmptiedAt": iso(b["last_emptied"]), "predictedFullAt": iso(b["full_at"]),
        })
    planned = tasks[0]["sensor_ids"] if tasks else None
    if planned:  # follow the AMA-approved plan first, then the rest by distance
        first = [s for sid in planned for s in stops if s["sensorId"] == sid]
        rest = nearest_neighbour(tuple(first[-1][k] for k in ("lat", "lng")) if first else tuple(zone["depot"]),
                                 [s for s in stops if s["sensorId"] not in planned])
        ordered = first + rest
    else:
        ordered = nearest_neighbour(tuple(zone["depot"]), stops)
    return {
        "zoneId": user.zone_id, "zoneName": zone["name"], "depot": zone["depot"],
        "stops": ordered,
        "tasks": [{"id": t["id"], "message": t["message"], "sensorIds": t["sensor_ids"], "dueAt": iso(t["due_at"]),
                   "createdAt": iso(t["created_at"])} for t in tasks],
    }


@router.post("/bins/{sensor_id}/emptied")
def emptied(sensor_id: str, request: Request, user: User = Depends(require("collector"))) -> dict:
    r = rt(request)
    now = r.now()
    with connection() as conn, conn.transaction():
        s = conn.execute("SELECT zone_id, type FROM sensors WHERE sensor_id = %s", (sensor_id,)).fetchone()
        if not s or s["type"] != "bin":
            raise ApiError(404, "not_found", "No such bin.")
        if s["zone_id"] != user.zone_id:
            raise ApiError(403, "forbidden", "Collectors can only empty bins in their own zone.")
        recent = conn.execute("SELECT 1 FROM collections WHERE sensor_id = %s AND at > %s",
                              (sensor_id, now - timedelta(minutes=10))).fetchone()
        if recent:  # double tap: don't record twice
            return {"sensorId": sensor_id, "emptiedAt": iso(now), "duplicate": True}
        conn.execute("INSERT INTO collections (sensor_id, at, user_id) VALUES (%s, %s, %s)",
                     (sensor_id, now, user.user_id))
        # close tasks whose bins have now all been emptied since the task was created
        for t in conn.execute("SELECT * FROM tasks WHERE zone_id = %s AND status = 'open' AND %s = ANY(sensor_ids)",
                              (user.zone_id, sensor_id)).fetchall():
            done = conn.execute(
                """SELECT count(DISTINCT sensor_id) AS n FROM collections
                   WHERE sensor_id = ANY(%s) AND at >= %s""", (t["sensor_ids"], t["created_at"])).fetchone()["n"]
            if done >= len(t["sensor_ids"]):
                conn.execute("UPDATE tasks SET status = 'done', done_at = %s WHERE id = %s", (now, t["id"]))
                wf.audit(conn, now, t["id"], user.user_id, user.role, "task done")
        wf.audit(conn, now, sensor_id, user.user_id, user.role, "bin emptied")
        conn.execute("UPDATE users SET last_active_at = %s WHERE user_id = %s", (now, user.user_id))
    if r.publisher:
        r.publisher.bin_emptied(sensor_id)  # the simulator empties its bin too
    return {"sensorId": sensor_id, "emptiedAt": iso(now), "duplicate": False}


# ------------------------------------------------------------------ citizen reports
class NewReport(BaseModel):
    kind: Literal["drain", "bin", "burning"]
    zoneId: str
    place: str = Field(min_length=2, max_length=120)
    note: str = Field(default="", max_length=500)
    photo: None = None  # photo upload is off until blurring exists (ethics.md §2.4)


def report_json(r: dict, staff: bool = False) -> dict:
    out = {"ref": r["ref"], "kind": r["kind"], "zoneId": r["zone_id"], "place": r["place"], "note": r["note"],
           "status": r["status"], "createdAt": iso(r["created_at"]), "updatedAt": iso(r["updated_at"])}
    if staff:
        out |= {"category": r["category"], "urgency": r["urgency"]}
    return out


@router.post("/reports", status_code=201)
def new_report(body: NewReport, request: Request, device: str = Depends(device_hash)) -> dict:
    now = rt(request).now()
    with connection() as conn, conn.transaction():
        if not conn.execute("SELECT 1 FROM zones WHERE zone_id = %s", (body.zoneId,)).fetchone():
            raise ApiError(400, "bad_request", "Unknown zone.")
        recent = conn.execute("SELECT count(*) AS n FROM reports WHERE device_hash = %s AND created_at > %s",
                              (device, now - timedelta(hours=1))).fetchone()["n"]
        if recent >= 10:
            raise ApiError(409, "conflict", "Too many reports from this phone in the last hour.")
        ref = f"R-{conn.execute('SELECT nextval(%s) AS n', ('report_ref_seq',)).fetchone()['n']}"
        conn.execute(
            """INSERT INTO reports (ref, device_hash, kind, zone_id, place, note, created_at, updated_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (ref, device, body.kind, body.zoneId, body.place.strip(), body.note.strip(), now, now),
        )
    return {"ref": ref, "status": "received", "createdAt": iso(now)}


@router.get("/reports/mine")
def my_reports(device: str = Depends(device_hash)) -> list[dict]:
    with connection() as conn:
        rows = conn.execute("SELECT * FROM reports WHERE device_hash = %s ORDER BY created_at DESC LIMIT 50",
                            (device,)).fetchall()
    return [report_json(r) for r in rows]


@router.get("/reports")
def reports(zone: str | None = None, status: str | None = None,
            user: User = Depends(require("ama"))) -> list[dict]:
    """All reports for officers. Device IDs are never returned."""
    with connection() as conn:
        rows = conn.execute(
            """SELECT * FROM reports WHERE (%(z)s::text IS NULL OR zone_id = %(z)s)
                 AND (%(s)s::text IS NULL OR status = %(s)s) ORDER BY created_at DESC LIMIT 200""",
            {"z": zone, "s": status},
        ).fetchall()
    return [report_json(r, staff=True) for r in rows]


class ReportUpdate(BaseModel):
    status: Literal["assigned", "fixed"]


@router.patch("/reports/{ref}")
def update_report(ref: str, body: ReportUpdate, request: Request, user: User = Depends(require("ama"))) -> dict:
    now = rt(request).now()
    with connection() as conn, conn.transaction():
        row = conn.execute("UPDATE reports SET status = %s, updated_at = %s WHERE ref = %s RETURNING *",
                           (body.status, now, ref)).fetchone()
        if not row:
            raise ApiError(404, "not_found", "No such report.")
        wf.audit(conn, now, ref, user.user_id, user.role, f"report {body.status}")
    return report_json(row, staff=True)
