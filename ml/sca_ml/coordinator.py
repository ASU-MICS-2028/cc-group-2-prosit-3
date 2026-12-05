"""The AI coordinator: three agents turn predictions into suggestions for officers.

* **Flood agent** - watches each zone's flood risk. Score 40+ -> "watch"
  suggestion (prepare); 70+ -> "act now" (public SMS alert, NADMO copied).
* **Waste agent** - watches bins. Bins that will overflow soon get a
  collection plan (an OR-Tools route) for the zone's collectors.
* **Air agent** - watches PM2.5 now and the 48-hour forecast. Accra's air is
  above the WHO 24-hour guideline most days, so an advisory is only suggested
  when it becomes "unhealthy" for everyone (55+ ug/m3, US AQI scale), "act now"
  at 150+; a sudden evening spike next to overflowing bins -> "probably
  burning waste", which the waste agent then treats as urgent.

They **coordinate** through a shared picture of each zone:

* when the flood agent sees rain coming, the waste agent moves bins next to
  drains to the front of the route (litter in a drain during a storm causes
  floods: the project's waste -> flood link);
* when the air agent suspects burning, the waste agent prioritises the bins
  near the smoke (remove the fuel);
* if a sensor that triggered a suggestion is flagged as faulty by the anomaly
  detector, the suggestion says so and its confidence is lowered.

Nothing is ever sent from here. Every suggestion goes to the approval queue,
where an AMA officer decides (backend/sca_backend/workflow.py).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sca_backend import workflow
from sca_backend.rules import draft_messages

from .routing import Stop, plan, prioritise

log = logging.getLogger(__name__)
NEAR_DRAIN_M = 400
AIR_UNHEALTHY = 55.5  # US AQI "unhealthy" band starts here (PM2.5, ug/m3)
AIR_VERY_UNHEALTHY = 150.5


@dataclass
class ZonePicture:
    """Everything the agents know about one zone at one moment."""
    zone_id: str
    name: str
    subscribers: int
    collectors: int
    depot: tuple[float, float]
    flood_score: float | None = None
    flood_factors: list[str] = field(default_factory=list)
    flood_confidence: float = 0.5
    flood_model: str = "rule-0"
    top_drain: tuple[str, float] | None = None  # (sensor, level)
    rain_forecast_2h: float = 0.0
    bins: list[Stop] = field(default_factory=list)
    air_now: dict[str, float] = field(default_factory=dict)  # sensor -> PM2.5
    air_peak_6h: float | None = None
    faulty: dict[str, str] = field(default_factory=dict)  # sensor -> anomaly kind
    burning_near: list[str] = field(default_factory=list)  # bins near suspected smoke


def flood_agent(conn, z: ZonePicture, now: datetime) -> str | None:
    if z.flood_score is None or z.flood_score < 40 or z.top_drain is None:
        return None
    severity = "danger" if z.flood_score >= 70 else "watch"
    sensor, level = z.top_drain
    evidence = "; ".join(z.flood_factors) or f"{sensor} at {level:.0f}%"
    confidence = z.flood_confidence
    if sensor in z.faulty:
        evidence += f". Caution: {sensor} may be faulty ({z.faulty[sensor]})"
        confidence *= 0.6
    title = (f"Flood risk {z.flood_score:.0f} in {z.name}: send a flood alert" if severity == "danger"
             else f"Flood risk rising in {z.name} ({z.flood_score:.0f}): warn residents")
    return workflow.create_suggestion(
        conn, kind="flood", zone_id=z.zone_id, title=title, severity=severity,
        trigger={"sensorId": sensor, "value": round(level, 1), "limit": 80, "unit": "percent"},
        evidence=evidence[:400], confidence=round(confidence, 2), source=z.flood_model, now=now,
        draft=draft_messages("flood", severity, zone=z.name),
        audience={"label": f"Residents and traders in {z.name}", "count": z.subscribers, "isPublic": True},
        top_factors=z.flood_factors,
    )


def waste_agent(conn, z: ZonePicture, now: datetime) -> str | None:
    rain_expected = z.rain_forecast_2h >= 5 or (z.flood_score or 0) >= 40
    candidates = [b for b in z.bins if b.fill >= 60 or (b.hours_to_full is not None and b.hours_to_full <= 6)]
    for b in candidates:
        if b.sensor_id in z.burning_near:
            b.fill = max(b.fill, 99)
            b.reasons.append("smoke nearby: likely burning, remove the waste")
    ranked = prioritise(candidates, rain_expected)
    urgent = [b for b in ranked if b.fill >= 90 or (b.hours_to_full is not None and b.hours_to_full <= 3)]
    if not urgent:
        return None
    route = plan(z.depot, ranked, shift_minutes=150)
    if not route.stops:
        return None
    first = route.stops[0]
    due = now + timedelta(hours=min(3.0, max(1.0, min(b.hours_to_full or 3.0 for b in urgent))))
    why = "; ".join(f"{s.sensor_id}: {', '.join(s.reasons)}" for s in route.stops[:3] if s.reasons)
    if rain_expected:
        why = f"Rain expected ({z.rain_forecast_2h:.0f} mm in 2 h): bins near drains first. " + why
    n_full = sum(1 for b in urgent)
    return workflow.create_suggestion(
        conn, kind="waste", zone_id=z.zone_id,
        title=f"Collect {len(route.stops)} {'bin' if len(route.stops) == 1 else 'bins'} in {z.name} ({n_full} full or nearly full)",
        severity="danger" if any(b.fill >= 99 for b in urgent) else "watch",
        trigger={"sensorId": first.sensor_id, "value": round(first.fill), "limit": 90, "unit": "percent"},
        evidence=why[:400] or f"{n_full} bins at or near full", confidence=0.8, source="bins-1 + route planner",
        now=now,
        draft=draft_messages("waste", "watch", zone=z.name, evidence=f"{n_full} bins full or nearly full",
                             time=due.strftime("%H:%M")),
        audience={"label": f"Collectors in {z.name}", "count": z.collectors, "isPublic": False},
        plan={"route": [s.sensor_id for s in route.stops], "km": route.km, "minutes": route.minutes,
              "etaMinutes": route.eta_min, "dueAt": due.isoformat(), "rainExpected": rain_expected,
              "skipped": [s.sensor_id for s in route.dropped]},
        top_factors=[f"{s.sensor_id} {s.fill:.0f}%" for s in route.stops[:3]],
    )


def air_agent(conn, z: ZonePicture, now: datetime) -> str | None:
    if not z.air_now:
        return None
    worst_sensor, worst = max(z.air_now.items(), key=lambda kv: kv[1])
    peak = max(worst, z.air_peak_6h or 0)
    if peak < AIR_UNHEALTHY:
        return None
    severity = "danger" if worst >= AIR_VERY_UNHEALTHY else "watch"
    parts = [f"{worst_sensor} PM2.5 {worst:.0f} ug/m3 now (limit 35)"]
    if z.air_peak_6h:
        parts.append(f"forecast peak {z.air_peak_6h:.0f} in the next 6 h")
    if z.burning_near:
        parts.append(f"likely burning near {', '.join(z.burning_near)}")
    if worst_sensor in z.faulty:
        parts.append(f"caution: {worst_sensor} may be faulty")
    return workflow.create_suggestion(
        conn, kind="air", zone_id=z.zone_id, title=f"Unhealthy air in {z.name}: send an advisory",
        severity=severity, trigger={"sensorId": worst_sensor, "value": round(worst), "limit": 35, "unit": "ug/m3"},
        evidence="; ".join(parts), confidence=0.7, source="air-1", now=now,
        draft=draft_messages("air", severity, zone=z.name, value=round(worst)),
        audience={"label": f"Residents and traders in {z.name}", "count": z.subscribers, "isPublic": True},
        top_factors=parts,
    )


def run(conn, zones: list[ZonePicture], now: datetime) -> list[str]:
    """One coordination round. Order matters: air first (it can flag burning for the waste agent)."""
    created: list[str] = []
    for z in zones:
        for agent in (air_agent, flood_agent, waste_agent):
            try:
                sid = agent(conn, z, now)
            except Exception:  # one agent failing must not stop the others
                log.exception("%s failed for %s", agent.__name__, z.zone_id)
                continue
            if sid:
                created.append(sid)
                log.info("%s suggested %s for %s", agent.__name__, sid, z.zone_id)
    return created
