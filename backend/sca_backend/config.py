"""Settings from environment variables (12-factor style: same code, different config
per environment - laptop, Docker, AWS). Defaults suit a laptop."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "postgresql://sca:sca@localhost:5432/sca"))
    mqtt_host: str = field(default_factory=lambda: _env("MQTT_HOST", "localhost"))
    mqtt_port: int = field(default_factory=lambda: int(_env("MQTT_PORT", "1883")))
    mqtt_tls_ca: str | None = field(default_factory=lambda: os.environ.get("MQTT_TLS_CA"))
    mqtt_tls_cert: str | None = field(default_factory=lambda: os.environ.get("MQTT_TLS_CERT"))
    mqtt_tls_key: str | None = field(default_factory=lambda: os.environ.get("MQTT_TLS_KEY"))
    # "sim": follow the simulator's clock (demo). "wall": real time (production).
    clock: str = field(default_factory=lambda: _env("SCA_CLOCK", "sim"))
    registry_path: Path = field(default_factory=lambda: Path(_env(
        "SCA_REGISTRY", str(Path(__file__).resolve().parents[2] / "shared" / "registry.json"))))
    # Ingest batching: write when this many messages are waiting, or after this long.
    batch_size: int = field(default_factory=lambda: int(_env("INGEST_BATCH_SIZE", "500")))
    batch_wait_ms: int = field(default_factory=lambda: int(_env("INGEST_BATCH_WAIT_MS", "200")))
    # Login tokens (Stage 3). Local only: AWS uses Cognito-signed tokens instead.
    jwt_secret: str = field(default_factory=lambda: _env("JWT_SECRET", "dev-only-secret-change-me-in-production-0123456789"))
    # Cognito (AWS). When the pool id is set, the API also accepts Cognito ID tokens.
    cognito_region: str = field(default_factory=lambda: _env("COGNITO_REGION", "eu-west-1"))
    cognito_user_pool_id: str = field(default_factory=lambda: _env("COGNITO_USER_POOL_ID", ""))
    cognito_client_id: str = field(default_factory=lambda: _env("COGNITO_CLIENT_ID", ""))
    cors_origins: str = field(default_factory=lambda: _env("CORS_ORIGINS", "http://localhost:5173"))


def get_settings() -> Settings:
    return Settings()
