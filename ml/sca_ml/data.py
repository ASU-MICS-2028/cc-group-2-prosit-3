"""Load readings and put them on a regular 15-minute grid.

Sensors do not report on a fixed clock (the gateway only forwards changes,
plus a heartbeat every 30 minutes), so the first step for every model is the
same: for each sensor, take its latest value in each 15-minute slot and carry
it forward for up to 45 minutes. After that, a missing value really means
"no data" (the sensor is offline), and the models see it as missing.

Training reads the simulator's CSV history; the live worker reads the same
shape from PostgreSQL, so both go through exactly the same code.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd

GRID = "15min"
FILL_LIMIT = 3  # carry a value forward at most 3 slots (45 minutes)
REGISTRY_PATH = Path(__file__).resolve().parents[2] / "shared" / "registry.json"


@dataclass(frozen=True)
class SensorMeta:
    id: str
    type: str
    zone_id: str
    lat: float
    lng: float


def load_registry(path: Path | str | None = None) -> dict[str, SensorMeta]:
    import os

    p = Path(path or os.environ.get("SCA_REGISTRY", REGISTRY_PATH))
    raw = json.loads(p.read_text(encoding="utf-8"))
    return {s["id"]: SensorMeta(s["id"], s["type"], s["zoneId"], s["lat"], s["lng"]) for s in raw["sensors"]}


def load_history_csv(path: str | Path) -> pd.DataFrame:
    """Readings from ``sca-sim backfill`` as a long table: sensor_id, ts, value."""
    df = pd.read_csv(path, usecols=["sensor_id", "ts", "value"])
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    return df.dropna(subset=["value"])


def load_readings_db(conn, start: datetime, end: datetime) -> pd.DataFrame:
    """The same long table, from PostgreSQL."""
    rows = conn.execute(
        "SELECT sensor_id, ts, value FROM readings WHERE ts >= %s AND ts < %s AND value IS NOT NULL ORDER BY ts",
        (start, end),
    ).fetchall()
    df = pd.DataFrame([dict(r) if not isinstance(r, tuple) else dict(zip(("sensor_id", "ts", "value"), r)) for r in rows],
                      columns=["sensor_id", "ts", "value"])
    if not df.empty:
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
    return df


def to_grid(readings: pd.DataFrame, start: pd.Timestamp | None = None, end: pd.Timestamp | None = None) -> pd.DataFrame:
    """Wide table: one row per 15-minute slot, one column per sensor (latest value in the slot)."""
    if readings.empty:
        return pd.DataFrame()
    slot = readings["ts"].dt.floor(GRID)
    wide = (
        readings.assign(slot=slot)
        .sort_values("ts")
        .groupby(["slot", "sensor_id"])["value"].last()
        .unstack("sensor_id")
    )
    idx = pd.date_range(start or wide.index.min(), end or wide.index.max(), freq=GRID, tz="UTC")
    return wide.reindex(idx).ffill(limit=FILL_LIMIT)


def sensors_of(reg: dict[str, SensorMeta], sensor_type: str, zone_id: str | None = None) -> list[str]:
    return [s.id for s in reg.values() if s.type == sensor_type and (zone_id is None or s.zone_id == zone_id)]


ZONES = ["east-legon", "makola"]
