"""Sensor uptime: the share of expected reporting slots that had at least one reading.

Used by the impact metrics (`GET /metrics`) and by the scheduled tick, which
publishes it to CloudWatch so an alarm fires below the brief's 99.5% target.
"""

from dataclasses import dataclass
from datetime import datetime

import psycopg
from psycopg.rows import dict_row

# Normal reporting interval per type in minutes (contract §3.3).
EXPECTED_EVERY = {"drain": 5, "bin": 15, "air": 10, "rain": 5}
TARGET_PERCENT = 99.5


@dataclass(frozen=True)
class Uptime:
    percent: float | None  # None when no slot was expected (window too short, no sensors)
    by_type: dict[str, float | None]


def _pct(a: int, b: int) -> float | None:
    return None if not b else round(100 * a / b, 1)


def sensor_uptime(conn: psycopg.Connection, start: datetime, end: datetime) -> Uptime:
    """Uptime over the half-open window [start, end), so each slot is counted once."""
    cur = conn.cursor(row_factory=dict_row)
    rows = cur.execute(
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
        {"from": start, "to": end, "types": list(EXPECTED_EVERY), "every": list(EXPECTED_EVERY.values())},
    ).fetchall()
    n_sensors = {r["type"]: r["n"] for r in cur.execute("SELECT type, count(*) AS n FROM sensors GROUP BY type")}
    minutes = (end - start).total_seconds() / 60
    by_type: dict[str, float | None] = {}
    got_all = expected_all = 0
    for u in rows:
        expected = n_sensors[u["type"]] * int(minutes // u["every"])
        got = min(u["got"], expected)  # a slot cut by the window edge must not push it over 100%
        got_all += got
        expected_all += expected
        by_type[u["type"]] = _pct(got, expected)
    return Uptime(_pct(got_all, expected_all), by_type)
