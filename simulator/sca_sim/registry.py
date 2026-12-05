"""Load the shared registry (``shared/registry.json``): zones, gateways, sensors.

The same file seeds the database, so the simulator and the backend always
agree on IDs, places and coordinates.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "shared" / "registry.json"


@dataclass(frozen=True)
class Zone:
    id: str
    code: str
    name: str
    depot: tuple[float, float]


@dataclass(frozen=True)
class Sensor:
    id: str
    type: str  # drain | bin | air | rain
    zone_id: str
    place: str
    lat: float
    lng: float
    battery: float
    gateway_id: str
    sim: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)


@dataclass(frozen=True)
class Gateway:
    id: str
    zone_id: str


@dataclass
class Registry:
    zones: dict[str, Zone]
    gateways: dict[str, Gateway]
    sensors: dict[str, Sensor]

    def of_type(self, sensor_type: str, zone_id: str | None = None) -> list[Sensor]:
        return [
            s for s in self.sensors.values()
            if s.type == sensor_type and (zone_id is None or s.zone_id == zone_id)
        ]

    def in_zone(self, zone_id: str) -> list[Sensor]:
        return [s for s in self.sensors.values() if s.zone_id == zone_id]

    def neighbours(self, sensor: Sensor, sensor_type: str, within_m: float) -> list[Sensor]:
        """Sensors of ``sensor_type`` in the same zone within ``within_m`` metres."""
        return [
            o for o in self.of_type(sensor_type, sensor.zone_id)
            if o.id != sensor.id and distance_m(sensor.lat, sensor.lng, o.lat, o.lng) <= within_m
        ]


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in metres (haversine formula)."""
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def load_registry(path: str | os.PathLike[str] | None = None) -> Registry:
    path = Path(path or os.environ.get("SCA_REGISTRY", DEFAULT_PATH))
    raw = json.loads(path.read_text(encoding="utf-8"))
    zones = {
        z["id"]: Zone(z["id"], z["code"], z["name"], tuple(z["depot"]))  # type: ignore[arg-type]
        for z in raw["zones"]
    }
    gateways = {g["id"]: Gateway(g["id"], g["zoneId"]) for g in raw["gateways"]}
    sensors = {
        s["id"]: Sensor(
            id=s["id"], type=s["type"], zone_id=s["zoneId"], place=s["place"],
            lat=s["lat"], lng=s["lng"], battery=float(s["battery"]),
            gateway_id=s["gatewayId"], sim=s.get("sim", {}),
        )
        for s in raw["sensors"]
    }
    return Registry(zones, gateways, sensors)
