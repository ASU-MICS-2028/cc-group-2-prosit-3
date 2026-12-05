"""API response shapes (data contract §5 and §6). camelCase in JSON."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

Status = Literal["safe", "watch", "danger", "offline"]
Health = Literal["ok", "low-battery", "offline", "maintenance"]


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class Zone(CamelModel):
    id: str
    name: str
    kind: str
    outline: list[tuple[float, float]]


class Latest(CamelModel):
    ts: datetime | None
    value: float | None
    unit: str
    status: Status | None  # null for rain gauges, which have no thresholds


class Flag(CamelModel):
    code: str  # stuck | spike | disagrees | battery-soon
    message: str


class Sensor(CamelModel):
    """Contract §6.3, plus fault flags."""

    sensor_id: str
    type: str
    zone_id: str
    place: str
    lat: float
    lng: float
    battery: int | None
    last_seen_at: datetime | None
    health: Health
    in_maintenance: bool
    latest: Latest
    flags: list[Flag] = []


class LatestReading(CamelModel):
    sensor_id: str
    type: str
    zone_id: str
    ts: datetime | None
    value: float | None
    unit: str
    status: Status | None


class Point(CamelModel):
    ts: datetime  # start of the bucket
    value: float | None  # average over the bucket
    min: float | None
    max: float | None
    count: int


class Series(CamelModel):
    sensor_id: str
    unit: str
    step: str
    from_: datetime
    to: datetime
    points: list[Point]

    model_config = ConfigDict(alias_generator=lambda f: "from" if f == "from_" else to_camel(f), populate_by_name=True)


class FloodRisk(CamelModel):
    """Contract §5.1."""

    zone_id: str
    at: datetime
    score: float
    status: Status
    horizon_hours: int
    confidence: float | None
    top_factors: list[str]
    model_version: str


class AirHour(CamelModel):
    ts: datetime
    pm25: float
    low: float | None = None
    high: float | None = None


class AirForecast(CamelModel):
    """Contract §5.3."""

    zone_id: str
    issued_at: datetime
    hourly: list[AirHour]
    model_version: str
