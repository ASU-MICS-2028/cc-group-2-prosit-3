"""Sensor fault checks and battery forecasts (brief week 2: anomaly detection,
predictive maintenance). Simple rules an officer can understand; Clifford's
models can replace any of them later.

Flags, each {"code", "message"}:
  stuck         the same value for 2+ hours while the sensor kept reporting
  spike         one reading far from the ones before and after it
  disagrees     an act-now drain level while every other drain in the zone is
                normal and it is not raining: probably the sensor, not a flood
  battery-soon  at the current drain rate, the battery falls below 20% within 7 days
"""

import json
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .rules import LOW_BATTERY_BELOW, THRESHOLDS, status_for

WINDOW = timedelta(hours=6)
STUCK_FOR = timedelta(hours=2)
SPIKE_JUMP = {"drain": 35, "bin": 40, "air": 150}  # change in one step that then reverses
BATTERY_LOOKBACK = timedelta(days=7)
BATTERY_WARN_DAYS = 7
DRY = 2.0  # mm/h: below this it is not really raining


def stuck(points: list[tuple[datetime, float | None]]) -> bool:
    """Readings over the last STUCK_FOR all have the same value."""
    if len(points) < 4:
        return False
    end = points[-1][0]
    recent = [v for t, v in points if t >= end - STUCK_FOR]
    span_ok = points[0][0] <= end - STUCK_FOR
    return span_ok and len(recent) >= 4 and None not in recent and len(set(recent)) == 1


def spike(values: list[float | None], sensor_type: str) -> int | None:
    """Index of a lone outlier among the last readings, if any."""
    jump = SPIKE_JUMP.get(sensor_type)
    if jump is None:
        return None
    for i in range(len(values) - 2, 0, -1):
        a, b, c = values[i - 1], values[i], values[i + 1]
        if None in (a, b, c):
            continue
        if abs(b - a) >= jump and abs(b - c) >= jump and abs(a - c) < jump / 2:
            return i
    return None


def days_until_low(points: list[tuple[datetime, float]]) -> float | None:
    """Least-squares line through battery readings; days until it crosses LOW_BATTERY_BELOW."""
    if len(points) < 2:
        return None
    t0 = points[0][0]
    xs = [(t - t0).total_seconds() / 86400 for t, _ in points]
    ys = [b for _, b in points]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    var = sum((x - mx) ** 2 for x in xs)
    if var == 0:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / var  # % per day
    if slope >= 0:
        return None
    current = my + slope * (xs[-1] - mx)
    if current <= LOW_BATTERY_BELOW:
        return 0.0
    return (current - LOW_BATTERY_BELOW) / -slope


def check_all(conn: psycopg.Connection, now: datetime) -> dict[str, list[dict[str, str]]]:
    """Work out flags for every sensor and store them in sensor_state.flags."""
    cur = conn.cursor(row_factory=dict_row)
    sensors = cur.execute(
        "SELECT s.sensor_id, s.type, s.zone_id, st.last_value, st.last_ts FROM sensors s JOIN sensor_state st"
        " USING (sensor_id)"
    ).fetchall()
    series: dict[str, list[tuple[datetime, float | None]]] = defaultdict(list)
    for r in cur.execute(
        "SELECT sensor_id, ts, value FROM readings WHERE ts > %s AND ts <= %s ORDER BY sensor_id, ts",
        (now - WINDOW, now),
    ):
        series[r["sensor_id"]].append((r["ts"], r["value"]))
    battery: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
    for r in cur.execute(
        """SELECT sensor_id, date_bin('1 hour', ts, TIMESTAMPTZ '2000-01-01Z') AS h, avg(battery) AS b
           FROM readings WHERE ts > %s AND ts <= %s AND battery IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2""",
        (now - BATTERY_LOOKBACK, now),
    ):
        battery[r["sensor_id"]].append((r["h"], float(r["b"])))

    rain = {
        s["zone_id"]: s["last_value"]
        for s in sensors
        if s["type"] == "rain" and s["last_ts"] and now - s["last_ts"] < timedelta(minutes=30)
    }
    drains_by_zone: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in sensors:
        if s["type"] == "drain" and s["last_value"] is not None:
            drains_by_zone[s["zone_id"]].append(s)

    flags: dict[str, list[dict[str, str]]] = {}
    for s in sensors:
        sid, out = s["sensor_id"], []
        pts = series.get(sid, [])
        if s["type"] != "rain" and stuck(pts):
            out.append({"code": "stuck", "message": f"Same value ({pts[-1][1]:g}) for over 2 hours. Check the sensor."})
        i = spike([v for _, v in pts[-12:]], s["type"])
        if i is not None:
            t, v = pts[-12:][i]
            out.append({"code": "spike", "message": f"One reading of {v:g} at {t:%H:%M} UTC looks wrong."})
        if s["type"] == "drain" and s["last_value"] is not None and status_for("drain", s["last_value"]) == "danger":
            others = [d for d in drains_by_zone[s["zone_id"]] if d["sensor_id"] != sid]
            dry = rain.get(s["zone_id"]) is not None and rain[s["zone_id"]] < DRY
            if others and dry and all(d["last_value"] < THRESHOLDS["drain"].watch for d in others):
                out.append({
                    "code": "disagrees",
                    "message": "Act-now level, but nearby drains are normal and it is not raining. "
                               "Check the sensor before alerting.",
                })  # fmt: skip
        days = days_until_low(battery.get(sid, []))
        if days is not None and days <= BATTERY_WARN_DAYS:
            msg = "Battery is low now." if days == 0 else f"Battery below 20% in about {days:.0f} days."
            out.append({"code": "battery-soon", "message": msg + " Plan a visit."})
        flags[sid] = out
        conn.execute("UPDATE sensor_state SET flags = %s WHERE sensor_id = %s", (json.dumps(out), sid))
    return {k: v for k, v in flags.items() if v}
