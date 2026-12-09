"""API settings, read from environment variables."""

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sca_core.sms import SmsConfig

DEV_PEPPER = "dev-pepper-change-me"


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class Settings:
    database_url: str
    # "cognito" in AWS. "dev" lets you log in locally with "Bearer dev:U-01"
    # (any user id from the users table). Dev mode refuses to start in Lambda.
    auth_mode: str = "cognito"
    cognito_region: str = ""
    cognito_user_pool_id: str = ""
    cognito_client_id: str = ""
    # Secret mixed into citizen device IDs before hashing, so stored hashes
    # cannot be matched to devices without it.
    device_pepper: str = DEV_PEPPER
    # Allowed browser origins for the dashboard and apps.
    cors_origins: list[str] = field(default_factory=lambda: ["http://localhost:5173"])
    # Where approved alerts go by SMS: provider and the team's test phones only.
    sms: SmsConfig = field(default_factory=SmsConfig)
    # Replaceable in tests, so "now" can be a fixed moment of the demo day.
    clock: Callable[[], datetime] = _utcnow

    def __post_init__(self) -> None:
        if self.auth_mode not in ("cognito", "dev"):
            raise ValueError(f"AUTH_MODE must be 'cognito' or 'dev', not {self.auth_mode!r}")
        if self.auth_mode == "dev" and os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
            raise RuntimeError("AUTH_MODE=dev is for local use only and cannot run in Lambda")
        if self.auth_mode == "cognito" and (self.device_pepper == DEV_PEPPER or len(self.device_pepper) < 32):
            raise RuntimeError("Set DEVICE_ID_PEPPER to a long random secret (32+ characters) outside dev mode")

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ
        return cls(
            database_url=e["DATABASE_URL"],
            auth_mode=e.get("AUTH_MODE", "cognito"),
            cognito_region=e.get("COGNITO_REGION", ""),
            cognito_user_pool_id=e.get("COGNITO_USER_POOL_ID", ""),
            cognito_client_id=e.get("COGNITO_CLIENT_ID", ""),
            device_pepper=e.get("DEVICE_ID_PEPPER", DEV_PEPPER),
            cors_origins=[o for o in e.get("CORS_ORIGINS", "http://localhost:5173").split(",") if o],
            sms=SmsConfig.from_env(),
        )
