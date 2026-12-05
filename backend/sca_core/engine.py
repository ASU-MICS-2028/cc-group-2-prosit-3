"""Turning readings and model outputs into suggestions for an officer.

Runs on a schedule (every few minutes). Until Clifford's models are deployed,
placeholder rules stand in for them; the rules are the same as the frontend
mock (`suggestionsAt` in frontend/src/data/mock.ts), so the demo is unchanged.
When a model output exists, it is used and named as the source.

Sensors that are offline or in maintenance never trigger a suggestion: an
alert must not rest on a reading nobody can trust (design brief §8.3).
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

import psycopg
from psycopg.rows import dict_row, tuple_row

from .rules import THRESHOLDS, health_for, status_for
from .suggest import create_suggestion

# A model output older than this is ignored, and the rule is used instead.
FRESH = timedelta(minutes=30)
SEVERITY_RANK = {"safe": 0, "watch": 1, "danger": 2}
# After an officer rejects or sends, the same zone and kind are not suggested
# again for a while, unless things get worse. Avoids nagging every few minutes.
QUIET_AFTER = {"rejected": timedelta(hours=1), "sent": timedelta(hours=3)}


@dataclass(frozen=True)
class Reading:
    sensor_id: str
    type: str
    zone_id: str
    place: str
    value: float
    status: str
    flags: tuple[str, ...] = ()  # fault check codes from sca_core.anomaly


def _usable_readings(conn: psycopg.Connection, now: datetime) -> list[Reading]:
    rows = (
        conn.cursor(row_factory=dict_row)
        .execute(
            """SELECT s.sensor_id, s.type, s.zone_id, s.place, s.in_maintenance, st.last_ts, st.last_value, st.battery,
                  st.flags
           FROM sensors s JOIN sensor_state st USING (sensor_id) WHERE s.type IN ('drain', 'bin', 'air')"""
        )
        .fetchall()
    )
    out = []
    for r in rows:
        health = health_for(
            battery=r["battery"], last_seen_at=r["last_ts"], now=now, in_maintenance=r["in_maintenance"]
        )
        if health in ("offline", "maintenance") or r["last_value"] is None:
            continue
        out.append(
            Reading(
                r["sensor_id"],
                r["type"],
                r["zone_id"],
                r["place"],
                r["last_value"],
                status_for(r["type"], r["last_value"]),
                tuple(f["code"] for f in r["flags"]),
            )
        )
    return out


def _latest_rain(conn: psycopg.Connection, zone_id: str, now: datetime) -> float | None:
    r = (
        conn.cursor(row_factory=tuple_row)
        .execute(
            """SELECT st.last_value FROM sensors s JOIN sensor_state st USING (sensor_id)
           WHERE s.zone_id = %s AND s.type = 'rain' AND st.last_ts > %s""",
            (zone_id, now - FRESH),
        )
        .fetchone()
    )
    return None if r is None else r[0]


def _latest_flood_model(conn: psycopg.Connection, zone_id: str, now: datetime):
    return (
        conn.cursor(row_factory=dict_row)
        .execute(
            "SELECT * FROM flood_risk WHERE zone_id = %s AND at > %s AND at <= %s ORDER BY at DESC LIMIT 1",
            (zone_id, now - FRESH, now),
        )
        .fetchone()
    )


def _recently_handled(conn: psycopg.Connection, zone_id: str, kind: str, severity: str, now: datetime) -> bool:
    last = (
        conn.cursor(row_factory=tuple_row)
        .execute(
            """SELECT state, coalesce(review_severity, severity), updated_at FROM suggestions
           WHERE zone_id = %s AND kind = %s AND state IN ('sent', 'rejected')
           ORDER BY updated_at DESC LIMIT 1""",
            (zone_id, kind),
        )
        .fetchone()
    )
    if last is None:
        return False
    state, last_severity, at = last
    worse = SEVERITY_RANK[severity] > SEVERITY_RANK[last_severity]
    return not worse and now - at < QUIET_AFTER[state]


def _fmt(v: float) -> str:
    return f"{v:g}" if v != int(v) else str(int(v))


def evaluate(conn: psycopg.Connection, now: datetime) -> list[str]:
    """Create or refresh suggestions. Returns the IDs of new ones."""
    zones = dict(conn.cursor(row_factory=tuple_row).execute("SELECT zone_id, name FROM zones").fetchall())
    by_zone: dict[str, list[Reading]] = defaultdict(list)
    for r in _usable_readings(conn, now):
        by_zone[r.zone_id].append(r)

    created = []
    for zone_id, name in zones.items():
        readings = by_zone.get(zone_id, [])

        # ---- flood: worst drain, or the flood model if it has a fresh score
        drains = sorted((r for r in readings if r.type == "drain"), key=lambda r: -r.value)
        model = _latest_flood_model(conn, zone_id, now)
        drain_sev = drains[0].status if drains else "safe"
        model_sev = status_for("flood", model["score"]) if model else "safe"
        suspect = bool(drains) and "disagrees" in drains[0].flags
        if suspect and drain_sev == "danger":
            # One drain says "act now" but its neighbours and the rain gauge do not:
            # ask a person to look, without starting the 10-minute escalation clock.
            drain_sev = "watch"
        severity = max(drain_sev, model_sev, key=SEVERITY_RANK.get)
        if severity != "safe" and not _recently_handled(conn, zone_id, "flood", severity, now):
            worst = drains[0] if drains else None
            rain = _latest_rain(conn, zone_id, now)
            rising = sum(1 for d in drains if d.status != "safe")
            parts = []
            if worst:
                parts.append(f"{worst.sensor_id} at {_fmt(worst.value)}% (limit {_fmt(THRESHOLDS['drain'].danger)}%)")
            if rain is not None:
                parts.append(f"rain {_fmt(rain)} mm/h")
            if drains:
                # Several drains agreeing makes a faulty single sensor unlikely.
                parts.append(f"{rising} of {len(drains)} drains above normal")
            if model:
                parts.append(f"flood risk {_fmt(model['score'])}/100")
            if worst and set(worst.flags) & {"disagrees", "stuck", "spike"}:
                parts.append(f"check {worst.sensor_id}: it may be faulty")
            trigger = (
                {
                    "sensorId": worst.sensor_id,
                    "value": worst.value,
                    "limit": THRESHOLDS["drain"].danger,
                    "unit": "percent",
                }
                if worst
                else {"sensorId": None, "value": model["score"], "limit": THRESHOLDS["flood"].danger, "unit": "score"}
            )
            sid, new = create_suggestion(
                conn,
                kind="flood",
                zone_id=zone_id,
                severity=severity,
                title=f"Flood {'warning' if severity == 'danger' else 'watch'}: {name}",
                trigger=trigger,
                evidence=" · ".join(parts),
                source=model["model_version"] if model else "flood-rule-0",
                confidence=model["confidence"] if model else None,
                top_factors=model["top_factors"] if model else parts[:3],
                now=now,
            )
            if new:
                created.append(sid)

        # ---- waste: two or more full bins
        full = sorted((r for r in readings if r.type == "bin" and r.status == "danger"), key=lambda r: -r.value)
        waste_sev = "danger" if len(full) >= 4 else "watch"
        if len(full) >= 2 and not _recently_handled(conn, zone_id, "waste", waste_sev, now):
            evidence = f"{len(full)} bins at or above {_fmt(THRESHOLDS['bin'].danger)}% full"
            sid, new = create_suggestion(
                conn,
                kind="waste",
                zone_id=zone_id,
                severity=waste_sev,
                title=f"Send collection truck early: {name}",
                trigger={
                    "sensorId": full[0].sensor_id,
                    "value": full[0].value,
                    "limit": THRESHOLDS["bin"].danger,
                    "unit": "percent",
                },
                evidence=evidence,
                source="bin-rule-0",
                top_factors=[f"{r.sensor_id} at {_fmt(r.value)}%" for r in full[:3]],
                now=now,
            )
            if new:
                created.append(sid)

        # ---- air: worst PM2.5 in the act-now band (an advisory, so "watch")
        air = sorted((r for r in readings if r.type == "air"), key=lambda r: -r.value)
        if air and air[0].status == "danger" and not _recently_handled(conn, zone_id, "air", "watch", now):
            w = air[0]
            sid, new = create_suggestion(
                conn,
                kind="air",
                zone_id=zone_id,
                severity="watch",
                title=f"Air quality advisory: {name}",
                trigger={"sensorId": w.sensor_id, "value": w.value, "limit": THRESHOLDS["air"].danger, "unit": "ug/m3"},
                evidence=f"PM2.5 {_fmt(w.value)} ug/m3 at {w.place} (limit {_fmt(THRESHOLDS['air'].danger)})",
                source="air-rule-0",
                now=now,
            )
            if new:
                created.append(sid)
    return created
