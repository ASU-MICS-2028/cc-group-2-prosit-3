"""ML outputs (data contract §5): validation and storage.

Clifford's model jobs produce these JSON objects. `store_*` validates and
saves them; storing the same (zone, time) twice replaces the earlier row, so a
job can safely be re-run.
"""

import json
from typing import Any

import psycopg
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from .messages import ZoneId


class _Out(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class FloodRisk(_Out):
    """§5.1, per zone, every 15 minutes."""

    zone_id: ZoneId
    at: AwareDatetime
    score: float = Field(ge=0, le=100)
    horizon_hours: int = Field(gt=0, le=72)
    confidence: float | None = Field(None, ge=0, le=1)
    top_factors: list[str] = Field(default_factory=list, max_length=5)
    model_version: str = Field(min_length=1)


class BinForecast(_Out):
    """§5.2, per bin."""

    sensor_id: str = Field(pattern=r"^BF-[A-Z]{2}-\d{2}$")
    at: AwareDatetime
    predicted_full_at: AwareDatetime | None
    model_version: str = Field(min_length=1)


class AirHour(_Out):
    ts: AwareDatetime
    pm25: float = Field(ge=0)
    low: float | None = Field(None, ge=0)
    high: float | None = Field(None, ge=0)


class AirForecast(_Out):
    """§5.3, per zone, hourly for 48 hours."""

    zone_id: ZoneId
    issued_at: AwareDatetime
    hourly: list[AirHour] = Field(min_length=1, max_length=72)
    model_version: str = Field(min_length=1)


def store_flood_risk(conn: psycopg.Connection, data: dict[str, Any]) -> FloodRisk:
    f = FloodRisk.model_validate(data)
    conn.execute(
        """INSERT INTO flood_risk (zone_id, at, score, horizon_hours, confidence, top_factors, model_version)
           VALUES (%s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (zone_id, at) DO UPDATE SET score = EXCLUDED.score, horizon_hours = EXCLUDED.horizon_hours,
             confidence = EXCLUDED.confidence, top_factors = EXCLUDED.top_factors,
             model_version = EXCLUDED.model_version""",
        (f.zone_id, f.at, f.score, f.horizon_hours, f.confidence, f.top_factors, f.model_version),
    )
    return f


def store_bin_forecast(conn: psycopg.Connection, data: dict[str, Any]) -> BinForecast:
    b = BinForecast.model_validate(data)
    conn.execute(
        """INSERT INTO bin_forecasts (sensor_id, at, predicted_full_at, model_version) VALUES (%s, %s, %s, %s)
           ON CONFLICT (sensor_id, at) DO UPDATE SET predicted_full_at = EXCLUDED.predicted_full_at,
             model_version = EXCLUDED.model_version""",
        (b.sensor_id, b.at, b.predicted_full_at, b.model_version),
    )
    return b


def store_air_forecast(conn: psycopg.Connection, data: dict[str, Any]) -> AirForecast:
    a = AirForecast.model_validate(data)
    hourly = json.dumps([h.model_dump(mode="json", by_alias=True) for h in a.hourly]).replace("+00:00", "Z")
    conn.execute(
        """INSERT INTO air_forecasts (zone_id, issued_at, hourly, model_version) VALUES (%s, %s, %s, %s)
           ON CONFLICT (zone_id, issued_at) DO UPDATE SET hourly = EXCLUDED.hourly,
             model_version = EXCLUDED.model_version""",
        (a.zone_id, a.issued_at, hourly, a.model_version),
    )
    return a
