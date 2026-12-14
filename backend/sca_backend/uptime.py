"""Sensor uptime: the share of expected reporting slots that had at least one reading.

The brief's target is 99.5%. ``sca-backend uptime`` prints it, and on AWS the
same number can be published to CloudWatch (``--cloudwatch``) so an alarm fires
below the target (infra/aws/managed/stack.yaml, SensorUptimeAlarm).

Ported from Alice's ``backend/initial`` branch (sca_core/uptime.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import psycopg
from psycopg.rows import dict_row

# Normal reporting interval per type in minutes (docs/data-contract.md).
EXPECTED_EVERY = {"drain": 5, "bin": 15, "air": 10, "rain": 5}
TARGET_PERCENT = 99.5


@dataclass(frozen=True)
class Uptime:
    percent: float | None  # None when no slot was expected (window too short, no sensors)
    by_type: dict[str, float | None]


def _pct(a: int, b: int) -> float | None:
    return None if not b else round(100 * a / b, 1)


def sensor_uptime(conn: psycopg.Connection, start: datetime, end: datetime) -> Uptime:
    """Uptime over the half-open window [start, end), so each slot is counted once.

    Load-test sensors (``stress-setup``) are left out: they are not part of the city.
    """
    cur = conn.cursor(row_factory=dict_row)
    rows = cur.execute(
        """SELECT s.type,
                  count(DISTINCT (r.sensor_id, date_bin(make_interval(mins => e.every), r.ts,
                                                         TIMESTAMPTZ '2000-01-01Z')))
                    FILTER (WHERE r.sensor_id IS NOT NULL) AS got,
                  e.every
           FROM sensors s
           JOIN unnest(%(types)s::text[], %(every)s::int[]) AS e(type, every) ON e.type = s.type
           LEFT JOIN readings r ON r.sensor_id = s.sensor_id AND r.ts >= %(from)s AND r.ts < %(to)s
           WHERE s.zone_id <> 'stress'
           GROUP BY s.type, e.every""",
        {"from": start, "to": end, "types": list(EXPECTED_EVERY), "every": list(EXPECTED_EVERY.values())},
    ).fetchall()
    n_sensors = {r["type"]: r["n"] for r in cur.execute(
        "SELECT type, count(*) AS n FROM sensors WHERE zone_id <> 'stress' GROUP BY type")}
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


def publish_cloudwatch(u: Uptime, namespace: str = "SmartCityAccra") -> None:  # pragma: no cover - needs AWS
    import boto3

    if u.percent is None:
        return
    boto3.client("cloudwatch").put_metric_data(
        Namespace=namespace,
        MetricData=[{"MetricName": "SensorUptimePercent", "Value": u.percent, "Unit": "Percent"}],
    )
