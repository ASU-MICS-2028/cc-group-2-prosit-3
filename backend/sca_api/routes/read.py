"""Read-only endpoints: zones, sensors, readings, rain, flood risk, air forecast."""

from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Query

from sca_core.access import check_zone, require_role, sensor_scope
from sca_core.messages import SENSOR_TYPES
from sca_core.rules import THRESHOLDS, health_for, status_for

from ..deps import Caller, Conn, Now
from ..errors import bad_request, not_found
from ..models import AirForecast, FloodRisk, Latest, LatestReading, Point, Sensor, Series, Zone

router = APIRouter()

ZoneParam = Literal["east-legon", "makola"]
TypeParam = Literal["drain", "bin", "air", "rain"]
STEPS = {"1m": "1 minute", "5m": "5 minutes", "15m": "15 minutes", "1h": "1 hour", "1d": "1 day"}
StepParam = Literal["1m", "5m", "15m", "1h", "1d"]
MAX_POINTS = 2000


def unit_of(sensor_type: str) -> str:
    return SENSOR_TYPES[sensor_type][1]


def _status(sensor_type: str, value: float | None, health: str):
    if health == "offline":
        return "offline"
    if sensor_type not in THRESHOLDS:
        return None
    return status_for(sensor_type, value)


@router.get("/zones", response_model=list[Zone], tags=["read"])
def zones(conn: Conn, who: Caller):
    rows = conn.execute("SELECT zone_id AS id, name, kind, outline FROM zones ORDER BY zone_id").fetchall()
    return rows


SENSOR_SQL = """
SELECT s.sensor_id, s.type, s.zone_id, s.place, s.lat, s.lng, s.in_maintenance,
       st.battery, st.last_ts, st.last_value, st.flags
FROM sensors s JOIN sensor_state st USING (sensor_id)
WHERE (%(zones)s::text[] IS NULL OR s.zone_id = ANY(%(zones)s))
  AND s.type = ANY(%(types)s)
ORDER BY s.zone_id, s.type, s.sensor_id
"""


def _sensor_rows(conn, who, zone, type, now):
    zones_, types = sensor_scope(who, zone=zone, type=type)
    # Rain gauges are only listed when asked for: they have their own endpoint.
    if type is None:
        types = [t for t in types if t != "rain"]
    for r in conn.execute(SENSOR_SQL, {"zones": zones_, "types": types}).fetchall():
        # "Last seen" is the newest measurement time, so a sensor whose gateway
        # is buffering shows as offline until fresh data arrives.
        health = health_for(
            battery=r["battery"], last_seen_at=r["last_ts"], now=now, in_maintenance=r["in_maintenance"]
        )
        value = None if health == "offline" else r["last_value"]
        yield r, health, value


@router.get("/sensors", response_model=list[Sensor], tags=["read"])
def sensors(conn: Conn, who: Caller, now: Now, zone: ZoneParam | None = None, type: TypeParam | None = None):
    """Sensor registry with health (contract §6.3)."""
    out = []
    for r, health, value in _sensor_rows(conn, who, zone, type, now):
        out.append(
            Sensor(
                sensor_id=r["sensor_id"],
                type=r["type"],
                zone_id=r["zone_id"],
                place=r["place"],
                lat=r["lat"],
                lng=r["lng"],
                battery=r["battery"],
                last_seen_at=r["last_ts"],
                health=health,
                in_maintenance=r["in_maintenance"],
                latest=Latest(
                    ts=r["last_ts"], value=value, unit=unit_of(r["type"]), status=_status(r["type"], value, health)
                ),
                flags=r["flags"],
            )
        )
    return out


@router.get("/readings/latest", response_model=list[LatestReading], tags=["read"])
def latest(conn: Conn, who: Caller, now: Now, zone: ZoneParam | None = None, type: TypeParam | None = None):
    """Newest reading per sensor. Offline sensors have value null."""
    return [
        LatestReading(
            sensor_id=r["sensor_id"],
            type=r["type"],
            zone_id=r["zone_id"],
            ts=r["last_ts"],
            value=value,
            unit=unit_of(r["type"]),
            status=_status(r["type"], value, health),
        )
        for r, health, value in _sensor_rows(conn, who, zone, type, now)
    ]


def _series(
    conn, sensor_id: str, sensor_type: str, start: datetime | None, end: datetime | None, step: str, now: datetime
) -> Series:
    end = end or now
    start = start or end - timedelta(hours=24)
    if start >= end:
        raise bad_request("'from' must be before 'to'.")
    bucket = timedelta(
        **{"1m": {"minutes": 1}, "5m": {"minutes": 5}, "15m": {"minutes": 15}, "1h": {"hours": 1}, "1d": {"days": 1}}[
            step
        ]
    )
    if (end - start) / bucket > MAX_POINTS:
        raise bad_request(f"Too many points: use a larger step or a shorter range (max {MAX_POINTS}).")
    rows = conn.execute(
        """
        SELECT date_bin(%(step)s::interval, ts, %(origin)s) AS ts,
               avg(value) AS value, min(value) AS min, max(value) AS max, count(*) AS count
        FROM readings
        WHERE sensor_id = %(sid)s AND ts >= %(from)s AND ts < %(to)s
        GROUP BY 1 ORDER BY 1
        """,
        {
            "step": STEPS[step],
            "origin": datetime(2000, 1, 1, tzinfo=start.tzinfo),
            "sid": sensor_id,
            "from": start,
            "to": end,
        },
    ).fetchall()
    points = [
        Point(
            ts=r["ts"],
            value=None if r["value"] is None else round(r["value"], 2),
            min=r["min"],
            max=r["max"],
            count=r["count"],
        )
        for r in rows
    ]
    return Series(sensor_id=sensor_id, unit=unit_of(sensor_type), step=step, from_=start, to=end, points=points)


@router.get("/readings", response_model=Series, tags=["read"])
def readings(
    conn: Conn,
    who: Caller,
    now: Now,
    sensor_id: str = Query(alias="sensorId"),
    from_: datetime | None = Query(None, alias="from"),
    to: datetime | None = None,
    step: StepParam = "1h",
):
    """Time series for charts, averaged per step. Default: the last 24 hours."""
    require_role(who, "ama", "nadmo", "admin")
    s = conn.execute("SELECT type, zone_id FROM sensors WHERE sensor_id = %s", (sensor_id,)).fetchone()
    if s is None:
        raise not_found(f"No sensor {sensor_id}.")
    sensor_scope(who, zone=s["zone_id"], type=s["type"])
    return _series(conn, sensor_id, s["type"], from_, to, step, now)


@router.get("/rain", response_model=Series, tags=["read"])
def rain(
    conn: Conn,
    who: Caller,
    now: Now,
    zone: ZoneParam,
    from_: datetime | None = Query(None, alias="from"),
    to: datetime | None = None,
    step: StepParam = "1h",
):
    """Rainfall for a zone, from its rain gauge."""
    require_role(who, "ama", "nadmo")
    sensor_scope(who, zone=zone, type="rain")
    g = conn.execute(
        "SELECT sensor_id FROM sensors WHERE zone_id = %s AND type = 'rain' ORDER BY sensor_id LIMIT 1", (zone,)
    ).fetchone()
    if g is None:
        raise not_found(f"No rain gauge in {zone}.")
    return _series(conn, g["sensor_id"], "rain", from_, to, step, now)


@router.get("/zones/{zone_id}/flood-risk", response_model=FloodRisk, tags=["read"])
def flood_risk(zone_id: ZoneParam, conn: Conn, who: Caller):
    """Latest flood risk for a zone (contract §5.1)."""
    require_role(who, "ama", "nadmo", "citizen")
    if who.is_staff:
        check_zone(who, zone_id)
    r = conn.execute("SELECT * FROM flood_risk WHERE zone_id = %s ORDER BY at DESC LIMIT 1", (zone_id,)).fetchone()
    if r is None:
        raise not_found(f"No flood risk yet for {zone_id}.")
    return FloodRisk(**r, status=status_for("flood", r["score"]))


@router.get("/zones/{zone_id}/air-forecast", response_model=AirForecast, tags=["read"])
def air_forecast(zone_id: ZoneParam, conn: Conn, who: Caller):
    """Latest 48-hour PM2.5 forecast for a zone (contract §5.3)."""
    require_role(who, "ama", "citizen")
    r = conn.execute(
        "SELECT * FROM air_forecasts WHERE zone_id = %s ORDER BY issued_at DESC LIMIT 1", (zone_id,)
    ).fetchone()
    if r is None:
        raise not_found(f"No air forecast yet for {zone_id}.")
    return r
