"""Scheduled and model-facing Lambda entry points.

* `tick_handler`: EventBridge schedule, every 5 minutes. Escalates act-now
  suggestions nobody opened, then creates or refreshes suggestions.
* `predictions_handler`: called by the ML jobs (or an EventBridge/SQS message)
  with model outputs in the contract §5 shapes:
      {"floodRisk": [...], "binForecasts": [...], "airForecasts": [...]}
  Each list is optional. Invalid items are reported back, valid ones stored.
"""

import json
import logging
import os
from datetime import UTC, datetime
from typing import Any

import psycopg
from pydantic import ValidationError

from sca_core.anomaly import check_all
from sca_core.engine import evaluate
from sca_core.predictions import store_air_forecast, store_bin_forecast, store_flood_risk
from sca_core.suggest import expire_due

log = logging.getLogger("sca.jobs")
log.setLevel(logging.INFO)


def _connect() -> psycopg.Connection:
    return psycopg.connect(os.environ["DATABASE_URL"])


def tick(conn: psycopg.Connection, now: datetime) -> dict[str, list[str]]:
    """Escalate, check sensors for faults, then suggest (faults first, so evidence can mention them)."""
    with conn.transaction():
        expired = expire_due(conn, now)
        flagged = check_all(conn, now)
        created = evaluate(conn, now)
    return {"expired": expired, "created": created, "flagged": sorted(flagged)}


def tick_handler(event: Any, context: Any) -> dict[str, list[str]]:
    with _connect() as conn:
        out = tick(conn, datetime.now(UTC))
    log.info(json.dumps({"event": "tick", **out}))
    return out


STORES = {"floodRisk": store_flood_risk, "binForecasts": store_bin_forecast, "airForecasts": store_air_forecast}


def store_predictions(conn: psycopg.Connection, body: dict[str, Any]) -> dict[str, Any]:
    stored, errors = 0, []
    with conn.transaction():
        for key, store in STORES.items():
            for i, item in enumerate(body.get(key) or []):
                try:
                    with conn.transaction():  # savepoint: one bad item does not undo the rest
                        store(conn, item)
                    stored += 1
                except (ValidationError, psycopg.errors.ForeignKeyViolation) as e:
                    errors.append({"item": f"{key}[{i}]", "error": str(e).splitlines()[0]})
    return {"stored": stored, "errors": errors}


def predictions_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    body = json.loads(event["body"]) if isinstance(event.get("body"), str) else event
    with _connect() as conn:
        out = store_predictions(conn, body)
    log.info(json.dumps({"event": "predictions", "stored": out["stored"], "errors": len(out["errors"])}))
    return out
