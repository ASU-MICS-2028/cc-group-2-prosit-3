"""Contract §1: times are ISO 8601 in UTC with a trailing "Z"."""

from datetime import UTC, datetime
from typing import Any


def iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat().replace("+00:00", "Z")


def z(obj: Any) -> Any:
    """Turn every datetime inside dicts and lists into a "...Z" string."""
    if isinstance(obj, datetime):
        return iso(obj)
    if isinstance(obj, dict):
        return {k: z(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [z(v) for v in obj]
    return obj
