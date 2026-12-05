"""Read-only data: zones, sensors, readings, rain, flood risk, air forecast."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, Query, Request

from ..db import connection
from ..rules import THRESHOLDS, status_for
from .auth import User, require
from .common import STEPS, iso, parse_time, rt, scope, sensor_json
from .errors import ApiError

router = APIRouter(tags=["data"])
STAFF = ("ama", "nadmo", "collector", "admin")

SENSOR_SQL = """
SELECT s.sensor_id, s.type, s.zone_id, s.place, s.lat, s.lng, s.battery, s.last_seen_at, s.in_maintenance,
       l.ts, l.value
FROM sensors s LEFT JOIN latest_readings l USING (sensor_id)
WHERE s.type = ANY(%(types)s) AND (%(zones)s::text[] IS NULL OR s.zone_id = ANY(%(zones)s)) AND s.zone_id <> 'stress'
ORDER BY s.zone_id, s.type, s.sensor_id
"""


@router.get("/zones")
def zones() -> list[dict]:
    """Pilot zones with their outlines. Public."""
    with connection() as conn:
        rows = conn.execute(
            "SELECT zone_id, code, name, kind, outline, depot, subscribers, collectors FROM zones "
            "WHERE zone_id <> 'stress' ORDER BY zone_id").fetchall()
    return [{"id": r["zone_id"], "code": r["code"], "name": r["name"], "kind": r["kind"], "outline": r["outline"],
             "depot": r["depot"], "subscribers": r["subscribers"], "collectors": r["collectors"]} for r in rows]


@router.get("/sensors")
def sensors(request: Request, zone: str | None = None, type: str | None = None,
            user: User = Depends(require(*STAFF))) -> list[dict]:
    """Sensor registry with health and latest reading, filtered by the caller's role and zone."""
    zones_, types = scope(user, zone, type)
    now = rt(request).now()
    with connection() as conn:
        rows = conn.execute(SENSOR_SQL, {"types": types, "zones": zones_}).fetchall()
    return [sensor_json(r, now) for r in rows]


@router.get("/readings/latest")
def latest(request: Request, zone: str | None = None, type: str | None = None,
           user: User = Depends(require("ama", "nadmo", "collector"))) -> list[dict]:
    zones_, types = scope(user, zone, type)
    now = rt(request).now()
    with connection() as conn:
        rows = conn.execute(SENSOR_SQL, {"types": types, "zones": zones_}).fetchall()
    return [{"sensorId": r["sensorId"], **(r["latest"] or {"ts": None, "value": None, "status": "offline",
                                                             "unit": THRESHOLDS[r["type"]]["unit"]})}
            for r in (sensor_json(x, now) for x in rows)]


@router.get("/readings")
def series(request: Request, sensorId: str, from_: str | None = Query(None, alias="from"),
           to: str | None = None, step: str = "1h",
           user: User = Depends(require("ama", "nadmo", "admin"))) -> dict:
    """Time series for charts: average and maximum per step (1m, 5m, 15m, 1h, 1d)."""
    if step not in STEPS:
        raise ApiError(400, "bad_request", f"step must be one of {', '.join(STEPS)}")
    now = rt(request).now()
    t1 = parse_time(to, now)
    t0 = parse_time(from_, t1 - timedelta(hours=24))
    if t1 - t0 > timedelta(days=400):
        raise ApiError(400, "bad_request", "At most 400 days at a time.")
    with connection() as conn:
        s = conn.execute("SELECT type, zone_id FROM sensors WHERE sensor_id = %s", (sensorId,)).fetchone()
        if not s:
            raise ApiError(404, "not_found", "No such sensor.")
        scope(user, s["zone_id"], s["type"])
        rows = conn.execute(
            """SELECT date_bin(%s::interval, ts, '2000-01-01') AS bucket, avg(value) AS avg, max(value) AS max,
                      count(*) AS n
               FROM readings WHERE sensor_id = %s AND ts >= %s AND ts < %s
               GROUP BY 1 ORDER BY 1""",
            (STEPS[step], sensorId, t0, t1),
        ).fetchall()
    return {"sensorId": sensorId, "type": s["type"], "unit": THRESHOLDS[s["type"]]["unit"], "step": step,
            "points": [{"ts": iso(r["bucket"]), "value": None if r["avg"] is None else round(r["avg"], 1),
                        "max": None if r["max"] is None else round(r["max"], 1), "n": r["n"]} for r in rows]}


@router.get("/rain")
def rain(request: Request, zone: str, from_: str | None = Query(None, alias="from"), to: str | None = None,
         step: str = "1h", user: User = Depends(require("ama", "nadmo"))) -> dict:
    if step not in STEPS:
        raise ApiError(400, "bad_request", f"step must be one of {', '.join(STEPS)}")
    scope(user, zone, "rain")
    now = rt(request).now()
    t1 = parse_time(to, now)
    t0 = parse_time(from_, t1 - timedelta(hours=24))
    with connection() as conn:
        rows = conn.execute(
            """SELECT date_bin(%s::interval, r.ts, '2000-01-01') AS bucket, avg(r.value) AS mm
               FROM readings r JOIN sensors s USING (sensor_id)
               WHERE s.zone_id = %s AND s.type = 'rain' AND r.ts >= %s AND r.ts < %s
               GROUP BY 1 ORDER BY 1""",
            (STEPS[step], zone, t0, t1),
        ).fetchall()
    return {"zoneId": zone, "unit": "mm/h", "step": step,
            "points": [{"ts": iso(r["bucket"]), "value": round(r["mm"], 1)} for r in rows]}


def latest_flood_risk(conn, zone: str, now) -> dict:
    """The newest model output; if the ML worker has not run yet, a simple rule (clearly labelled)."""
    # the production model's latest output (shadow models are recorded but never shown)
    row = conn.execute(
        """SELECT f.* FROM flood_risk f
           WHERE f.zone_id = %s AND f.at <= %s AND f.at > %s
             AND (f.model_version IN (SELECT version FROM models WHERE name = 'flood' AND role = 'production')
                  OR NOT EXISTS (SELECT 1 FROM models WHERE name = 'flood' AND role = 'production'))
           ORDER BY f.at DESC LIMIT 1""",
        (zone, now, now - timedelta(minutes=45)),
    ).fetchone()
    if row:
        return {"zoneId": zone, "at": iso(row["at"]), "score": round(row["score"]), "horizonHours": row["horizon_hours"],
                "confidence": round(row["confidence"], 2), "topFactors": row["top_factors"],
                "status": status_for("flood", row["score"]), "modelVersion": row["model_version"]}
    d = conn.execute(
        """SELECT s.sensor_id, l.value FROM sensors s JOIN latest_readings l USING (sensor_id)
           WHERE s.zone_id = %s AND s.type = 'drain' AND l.ts > %s ORDER BY l.value DESC NULLS LAST LIMIT 1""",
        (zone, now - timedelta(minutes=45)),
    ).fetchone()
    r = conn.execute(
        """SELECT l.value FROM sensors s JOIN latest_readings l USING (sensor_id)
           WHERE s.zone_id = %s AND s.type = 'rain' AND l.ts > %s""",
        (zone, now - timedelta(minutes=45)),
    ).fetchone()
    drain = d["value"] if d and d["value"] is not None else 0.0
    rain_now = r["value"] if r and r["value"] is not None else 0.0
    score = max(0.0, min(100.0, 0.75 * drain + 0.6 * rain_now))
    factors = [f"{d['sensor_id']} at {drain:.0f}%"] if d else []
    if rain_now:
        factors.append(f"rain {rain_now:.1f} mm/h")
    return {"zoneId": zone, "at": iso(now), "score": round(score), "horizonHours": 1, "confidence": 0.5,
            "topFactors": factors, "status": status_for("flood", score), "modelVersion": "rule-0"}


@router.get("/zones/{zone_id}/flood-risk")
def flood_risk(zone_id: str, request: Request) -> dict:
    """Latest flood risk for a zone. Public (citizens see it in their app)."""
    with connection() as conn:
        if not conn.execute("SELECT 1 FROM zones WHERE zone_id = %s", (zone_id,)).fetchone():
            raise ApiError(404, "not_found", "No such zone.")
        return latest_flood_risk(conn, zone_id, rt(request).now())


@router.get("/zones/{zone_id}/air-forecast")
def air_forecast(zone_id: str, request: Request) -> dict:
    """Hourly PM2.5 forecast for the next 48 hours. Public."""
    now = rt(request).now()
    with connection() as conn:
        row = conn.execute(
            """SELECT * FROM air_forecasts WHERE zone_id = %s AND issued_at <= %s AND issued_at > %s
               ORDER BY issued_at DESC LIMIT 1""",
            (zone_id, now, now - timedelta(hours=3)),
        ).fetchone()
        if row:
            return {"zoneId": zone_id, "issuedAt": iso(row["issued_at"]), "hourly": row["hourly"],
                    "modelVersion": row["model_version"]}
        # No model output yet: "persistence" forecast (tomorrow looks like the last 3 hours), labelled as such.
        avg = conn.execute(
            """SELECT avg(r.value) AS v FROM readings r JOIN sensors s USING (sensor_id)
               WHERE s.zone_id = %s AND s.type = 'air' AND r.ts > %s AND r.ts <= %s""",
            (zone_id, now - timedelta(hours=3), now),
        ).fetchone()["v"]
    if avg is None:
        raise ApiError(404, "not_found", "No recent air data for this zone.")
    start = now.replace(minute=0, second=0, microsecond=0)
    hourly = [{"ts": iso(start + timedelta(hours=h)), "pm25": round(avg), "low": round(avg * 0.7),
               "high": round(avg * 1.3)} for h in range(1, 49)]
    return {"zoneId": zone_id, "issuedAt": iso(now), "hourly": hourly, "modelVersion": "persistence-0"}


@router.get("/zones/{zone_id}/rain-forecast")
def rain_forecast(zone_id: str, request: Request) -> dict:
    """The latest rainfall forecast for the zone (simulated Met agency forecast). Public."""
    now = rt(request).now()
    with connection() as conn:
        row = conn.execute(
            """SELECT * FROM weather_forecasts WHERE zone_id = %s AND issued_at <= %s
               ORDER BY issued_at DESC LIMIT 1""", (zone_id, now)).fetchone()
    if not row:
        raise ApiError(404, "not_found", "No forecast for this zone yet.")
    return {"zoneId": zone_id, "issuedAt": iso(row["issued_at"]), "rain2hMm": row["rain_2h_mm"],
            "rain6hMm": row["rain_6h_mm"], "source": row["source"]}


@router.get("/models")
def models(user: User = Depends(require("ama", "admin"))) -> list[dict]:
    """Model versions, which is in production or shadow, and how each scored on unseen data."""
    with connection() as conn:
        rows = conn.execute("SELECT * FROM models ORDER BY name, role, version").fetchall()
    return [{"name": r["name"], "version": r["version"], "role": r["role"], "trainedAt": iso(r["trained_at"]),
             "metrics": r["metrics"]} for r in rows]


@router.get("/anomalies")
def anomalies(request: Request, hours: int = 48, user: User = Depends(require("ama", "admin"))) -> list[dict]:
    """Sensors the fault detector flagged recently (stuck, spike, drift, silent)."""
    now = rt(request).now()
    with connection() as conn:
        rows = conn.execute(
            """SELECT a.*, s.zone_id, s.place FROM anomalies a JOIN sensors s USING (sensor_id)
               WHERE a.detected_at > %s AND a.detected_at <= %s ORDER BY a.detected_at DESC LIMIT 200""",
            (now - timedelta(hours=max(1, min(hours, 24 * 30))), now)).fetchall()
    return [{"sensorId": r["sensor_id"], "zoneId": r["zone_id"], "place": r["place"], "kind": r["kind"],
             "detectedAt": iso(r["detected_at"]), "detail": r["detail"], "modelVersion": r["model_version"]} for r in rows]


@router.get("/dashboard/day")
def dashboard_day(request: Request, date: str | None = None,
                  user: User = Depends(require("ama", "nadmo", "admin", "collector"))) -> dict:
    """Everything the dashboard's map, panels and timeline need for one day, in one request:
    each sensor's hourly values (last reading in the hour), rain and flood risk per zone per hour."""
    from datetime import datetime as _dt
    from datetime import timezone as _tz

    now = rt(request).now()
    day = _dt.fromisoformat(date).replace(tzinfo=_tz.utc) if date else now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = day + timedelta(days=1)
    zones_, types = scope(user, None, None)
    with connection() as conn:
        sensors_ = conn.execute(SENSOR_SQL, {"types": types, "zones": zones_}).fetchall()
        rows = conn.execute(
            """SELECT DISTINCT ON (sensor_id, date_trunc('hour', ts)) sensor_id, extract(hour from ts)::int AS h, value
               FROM readings WHERE ts >= %s AND ts < %s AND ts <= %s AND sensor_id = ANY(%s)
               ORDER BY sensor_id, date_trunc('hour', ts), ts DESC""",
            (day, end, now, [s["sensor_id"] for s in sensors_]),
        ).fetchall()
        flood_rows = conn.execute(
            """SELECT zone_id, extract(hour from at)::int AS h, max(score) AS score FROM flood_risk
               WHERE at >= %s AND at < %s AND at <= %s
                 AND model_version IN (SELECT version FROM models WHERE name = 'flood' AND role = 'production')
               GROUP BY 1, 2""",
            (day, end, now),
        ).fetchall()
        risk_now = {z: latest_flood_risk(conn, z, now) for z in ("east-legon", "makola")}
    hourly: dict[str, list] = {s["sensor_id"]: [None] * 24 for s in sensors_}
    for r in rows:
        hourly[r["sensor_id"]][r["h"]] = None if r["value"] is None else round(r["value"], 1)
    flood_h: dict[str, list] = {"east-legon": [None] * 24, "makola": [None] * 24}
    for r in flood_rows:
        flood_h.setdefault(r["zone_id"], [None] * 24)[r["h"]] = round(r["score"])
    out_sensors = []
    rain: dict[str, list] = {}
    for s in sensors_:
        j = sensor_json(s, now)
        j["hourly"] = hourly[s["sensor_id"]]
        out_sensors.append(j)
        if s["type"] == "rain":
            rain[s["zone_id"]] = hourly[s["sensor_id"]]
    return {"now": iso(now), "simulated": rt(request).clock.simulated(), "date": day.date().isoformat(),
            "sensors": out_sensors, "rain": rain, "flood": flood_h, "floodNow": risk_now}
