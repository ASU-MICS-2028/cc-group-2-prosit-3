"""The ML worker: every 15 minutes (of platform time) it

1. reads the latest readings and rainfall forecasts from the database,
2. runs the production models (and the shadow flood model, for comparison),
3. checks every sensor for faults,
4. sorts new citizen reports,
5. lets the coordinator's agents turn all of that into suggestions for officers,

and writes everything back to the database, where the API serves it.

In the demo it follows the simulator's clock, so a storm at 60x speed gets a
fresh prediction every 15 simulated minutes (15 real seconds).
On AWS this would be a scheduled Lambda (EventBridge, every 15 minutes).
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import air, anomaly, flood, registry
from .coordinator import NEAR_DRAIN_M, ZonePicture, run as coordinate
from .data import ZONES, load_readings_db, load_registry, to_grid
from .routing import Stop, distance_m

log = logging.getLogger(__name__)
HISTORY_DAYS = 16  # enough for the 7-day litter feature and the 2-week drift baseline


class Worker:
    def __init__(self, database_url: str | None = None):
        self.url = database_url or os.environ.get("DATABASE_URL", "postgresql://sca:sca@localhost:5432/sca")
        self.clock_mode = os.environ.get("SCA_CLOCK", "sim")
        self.reg = load_registry()
        self._models_mtime = 0.0
        self.models: dict = {}
        self.last_slot: datetime | None = None

    # ------------------------------------------------------------------ models
    def load_models(self) -> None:
        path = registry.ROOT / "registry.json"
        mtime = path.stat().st_mtime if path.exists() else 0.0
        if mtime == self._models_mtime:
            return
        self.models = {
            "flood": registry.load("flood"), "flood_shadow": registry.load("flood", "shadow"),
            "bins": registry.load("bins"), "air": registry.load("air"), "reports": registry.load("reports"),
        }
        self._models_mtime = mtime
        log.info("models loaded: %s", {k: getattr(v, "version", None) for k, v in self.models.items()})

    # ------------------------------------------------------------------ time
    def now(self, conn) -> datetime:
        if self.clock_mode == "sim":
            row = conn.execute("SELECT ts FROM sim_clock WHERE id = 1").fetchone()
            if row:
                return row["ts"].astimezone(timezone.utc)  # the database says "Etc/UTC"; pandas wants "UTC"
        return datetime.now(timezone.utc)

    def run(self, once: bool = False) -> None:
        while True:
            try:
                with psycopg.connect(self.url, row_factory=dict_row) as conn:
                    self.load_models()
                    now = self.now(conn)
                    slot = now.replace(minute=now.minute - now.minute % 15, second=0, microsecond=0)
                    if once or self.last_slot is None or slot > self.last_slot or slot < self.last_slot - timedelta(hours=1):
                        t0 = time.monotonic()
                        self.cycle(conn, slot)
                        conn.commit()
                        self.last_slot = slot
                        log.info("cycle for %s done in %.1fs", slot.isoformat(), time.monotonic() - t0)
            except psycopg.OperationalError as e:
                log.error("database unavailable: %s", e)
            except Exception:  # keep the worker alive; one bad cycle must not stop predictions
                log.exception("cycle failed")
                if once:
                    raise
            if once:
                return
            time.sleep(2)

    # ------------------------------------------------------------------ one cycle
    def cycle(self, conn, slot: datetime) -> None:
        readings = load_readings_db(conn, slot - timedelta(days=HISTORY_DAYS), slot + timedelta(minutes=15))
        if readings.empty:
            log.info("no readings yet")
            return
        end = pd.Timestamp(slot)
        grid = to_grid(readings, end=end)
        zones = {r["zone_id"]: r for r in conn.execute(
            "SELECT zone_id, name, subscribers, collectors, depot FROM zones WHERE zone_id <> 'stress'").fetchall()}
        faulty = self.detect_faults(conn, readings, end)
        pictures = []
        for zone in ZONES:
            if zone not in zones or zone not in {self.reg[c].zone_id for c in grid.columns if c in self.reg}:
                continue
            z = zones[zone]
            pic = ZonePicture(zone, z["name"], z["subscribers"], z["collectors"], tuple(z["depot"]))
            pic.faulty = {k: v for k, v in faulty.items() if self.reg.get(k) and self.reg[k].zone_id == zone}
            self.flood(conn, grid, zone, end, pic)
            self.bins(conn, grid, zone, end, pic)
            self.air(conn, grid, zone, end, pic)
            pictures.append(pic)
        self.classify_reports(conn)
        workflow_now = slot
        from sca_backend import workflow
        workflow.expire_due(conn, workflow_now)
        coordinate(conn, pictures, workflow_now)

    # ------------------------------------------------------------------ flood
    def forecast_series(self, conn, zone: str, end: pd.Timestamp) -> pd.Series | None:
        rows = conn.execute(
            "SELECT issued_at, rain_2h_mm FROM weather_forecasts WHERE zone_id = %s AND issued_at > %s AND issued_at <= %s",
            (zone, end - pd.Timedelta(days=2), end + pd.Timedelta(minutes=14)),
        ).fetchall()
        if not rows:
            return None
        s = pd.Series({pd.Timestamp(r["issued_at"]).floor("15min"): r["rain_2h_mm"] for r in rows}).sort_index()
        return s

    def flood(self, conn, grid, zone, end, pic: ZonePicture) -> None:
        fc = self.forecast_series(conn, zone, end)
        feats = flood.zone_features(grid, self.reg, zone, fc)
        row = feats.tail(1)
        if row["drain_max"].isna().all():
            return
        drains = [c for c in grid.columns if self.reg.get(c) and self.reg[c].type == "drain" and self.reg[c].zone_id == zone]
        last = grid[drains].iloc[-1].dropna()
        if not last.empty:
            pic.top_drain = (str(last.idxmax()), float(last.max()))
        pic.rain_forecast_2h = float(row["rain_fc_2h_mm"].iloc[0])
        for key, model in (("flood", self.models.get("flood")), ("flood_shadow", self.models.get("flood_shadow"))):
            if model is None:
                continue
            p = float(model.predict_proba(row)[0])
            factors = model.explain(row)[0]
            conn.execute(
                """INSERT INTO flood_risk (zone_id, at, score, horizon_hours, confidence, top_factors, model_version)
                   VALUES (%s, %s, %s, 2, %s, %s, %s)
                   ON CONFLICT (zone_id, at, model_version) DO UPDATE SET score = EXCLUDED.score,
                     confidence = EXCLUDED.confidence, top_factors = EXCLUDED.top_factors""",
                (zone, end.to_pydatetime(), round(p * 100, 1), round(max(p, 1 - p), 2), Jsonb(factors), model.version),
            )
            if key == "flood":
                pic.flood_score, pic.flood_factors = p * 100, factors
                pic.flood_confidence, pic.flood_model = max(p, 1 - p), model.version

    # ------------------------------------------------------------------ bins
    def bins(self, conn, grid, zone, end, pic: ZonePicture) -> None:
        model = self.models.get("bins")
        drains = [m for m in self.reg.values() if m.type == "drain" and m.zone_id == zone]
        for sid, meta in self.reg.items():
            if meta.type != "bin" or meta.zone_id != zone or sid not in grid:
                continue
            s = grid[sid]
            if pd.isna(s.iloc[-1]):
                continue
            level = float(s.iloc[-1])
            hours = None
            if model is not None:
                pace = model.pace(sid, zone, s.loc[end - pd.Timedelta(hours=3):end])
                hours = model.hours_to_full(sid, zone, end, level, pace)
                conn.execute(
                    """INSERT INTO bin_forecasts (sensor_id, at, predicted_full_at, model_version) VALUES (%s, %s, %s, %s)
                       ON CONFLICT (sensor_id, at, model_version) DO UPDATE SET predicted_full_at = EXCLUDED.predicted_full_at""",
                    (sid, end.to_pydatetime(), None if hours is None else (end + pd.Timedelta(hours=hours)).floor("min").to_pydatetime(),
                     model.version),
                )
            near = any(distance_m((meta.lat, meta.lng), (d.lat, d.lng)) / 1.4 <= NEAR_DRAIN_M for d in drains)
            pic.bins.append(Stop(sid, meta.lat, meta.lng, level, hours, near_drain=near))

    # ------------------------------------------------------------------ air
    def air(self, conn, grid, zone, end, pic: ZonePicture) -> None:
        airs = [c for c in grid.columns if self.reg.get(c) and self.reg[c].type == "air" and self.reg[c].zone_id == zone]
        for c in airs:
            v = grid[c].iloc[-1]
            if not pd.isna(v):
                pic.air_now[c] = float(v)
        model = self.models.get("air")
        if model is not None:
            row = conn.execute("SELECT hourly, issued_at FROM air_forecasts WHERE zone_id = %s ORDER BY issued_at DESC LIMIT 1",
                               (zone,)).fetchone()
            fresh = row and abs((end.to_pydatetime() - row["issued_at"]).total_seconds()) < 3600
            hourly = row["hourly"] if fresh else None
            if not fresh:
                hourly = air.forecast_now(model, grid, self.reg, zone)
                if hourly:
                    conn.execute(
                        """INSERT INTO air_forecasts (zone_id, issued_at, hourly, model_version) VALUES (%s, %s, %s, %s)
                           ON CONFLICT DO NOTHING""",
                        (zone, end.to_pydatetime(), Jsonb(hourly), model.version))
            if hourly:
                pic.air_peak_6h = max(h["pm25"] for h in hourly[:6])
        # Burning? An evening jump of 30+ next to an overflowing bin.
        if 17 <= end.hour <= 23:
            for c in airs:
                s = grid[c].dropna()
                if len(s) < 5:
                    continue
                if s.iloc[-1] >= 75 and s.iloc[-1] - s.iloc[-5:-1].min() >= 30:
                    meta = self.reg[c]
                    for b in pic.bins:
                        if b.fill >= 95 and distance_m((meta.lat, meta.lng), (b.lat, b.lng)) / 1.4 <= 300:
                            pic.burning_near.append(b.sensor_id)

    # ------------------------------------------------------------------ faults
    def detect_faults(self, conn, readings: pd.DataFrame, end: pd.Timestamp) -> dict[str, str]:
        recent = readings[readings["ts"] >= end - pd.Timedelta(days=2)]
        dets = []
        for sid, g in recent.groupby("sensor_id"):
            if sid in self.reg and self.reg[sid].type != "drain":
                dets += anomaly.detect_sensor(g.set_index("ts")["value"], sid, self.reg[sid].type)
        for sid, g in readings.groupby("sensor_id"):  # drains: drift needs the 2-week history
            if sid in self.reg and self.reg[sid].type == "drain":
                dets += anomaly.detect_sensor(g.set_index("ts")["value"], sid, "drain")
        dets += anomaly.detect_silent(recent, self.reg)
        for d in dets:
            if d.at < end - pd.Timedelta(days=2):
                continue
            conn.execute(
                """INSERT INTO anomalies (sensor_id, detected_at, kind, detail, score, model_version)
                   VALUES (%s, %s, %s, %s, %s, 'anomaly-1') ON CONFLICT DO NOTHING""",
                (d.sensor_id, d.at.to_pydatetime(), d.kind, d.detail, d.score))
        fresh = {d.sensor_id: d.kind for d in dets if d.at >= end - pd.Timedelta(hours=6) and d.kind in ("stuck", "spike", "drift")}
        return fresh

    # ------------------------------------------------------------------ reports
    def classify_reports(self, conn) -> None:
        model = self.models.get("reports")
        if model is None:
            return
        rows = conn.execute("SELECT ref, kind, note FROM reports WHERE category IS NULL LIMIT 200").fetchall()
        if not rows:
            return
        texts = [f"{r['kind']} {r['note']}" for r in rows]
        for r, (cat, urg, conf) in zip(rows, model.predict(texts)):
            conn.execute("UPDATE reports SET category = %s, urgency = %s, category_confidence = %s WHERE ref = %s",
                         (str(cat), str(urg), float(np.round(conf, 2)), r["ref"]))
