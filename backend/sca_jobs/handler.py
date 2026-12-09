"""Scheduled and model-facing Lambda entry points.

* `tick_handler`: EventBridge schedule, every 5 minutes. Escalates act-now
  suggestions nobody opened, checks sensors for faults, creates or refreshes
  suggestions, sends any alert SMS still waiting, and publishes sensor uptime
  to CloudWatch (namespace `SmartCityAccra`) for the 99.5% alarm.
* `predictions_handler`: called by the ML jobs (or an EventBridge/SQS message)
  with model outputs in the contract §5 shapes:
      {"floodRisk": [...], "binForecasts": [...], "airForecasts": [...]}
  Each list is optional. Invalid items are reported back, valid ones stored.
"""

import json
import logging
import os
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
from pydantic import ValidationError

from sca_core.anomaly import check_all
from sca_core.engine import evaluate
from sca_core.predictions import store_air_forecast, store_bin_forecast, store_flood_risk
from sca_core.sms import SmsConfig, dispatch_pending
from sca_core.suggest import expire_due
from sca_core.uptime import sensor_uptime

log = logging.getLogger("sca.jobs")
log.setLevel(logging.INFO)

METRICS_NAMESPACE = "SmartCityAccra"
UPTIME_WINDOW = timedelta(hours=1)


def _connect() -> psycopg.Connection:
    return psycopg.connect(os.environ["DATABASE_URL"])


def tick(conn: psycopg.Connection, now: datetime, sms: SmsConfig | None = None) -> dict[str, list[str]]:
    """Escalate, check sensors for faults, then suggest (faults first, so evidence can mention them).

    With `sms`, also send alert SMS the API did not manage to send.
    """
    with conn.transaction():
        expired = expire_due(conn, now)
        flagged = check_all(conn, now)
        created = evaluate(conn, now)
    out = {"expired": expired, "created": created, "flagged": sorted(flagged)}
    if sms is not None:
        out["sms"] = dispatch_pending(conn, sms, now)
    return out


def emf(now: datetime, metrics: dict[str, tuple[float, str]]) -> str:
    """A CloudWatch Embedded Metric Format log line: Lambda's log turns it into metrics, no API call."""
    return json.dumps(
        {
            "_aws": {
                "Timestamp": int(now.timestamp() * 1000),
                "CloudWatchMetrics": [
                    {
                        "Namespace": METRICS_NAMESPACE,
                        "Dimensions": [[]],
                        "Metrics": [{"Name": name, "Unit": unit} for name, (_, unit) in metrics.items()],
                    }
                ],
            },
            **{name: value for name, (value, _) in metrics.items()},
        }
    )


def health_metrics(conn: psycopg.Connection, now: datetime) -> dict[str, tuple[float, str]]:
    """Sensor uptime over the last hour, and alert SMS stuck for more than 10 minutes."""
    up = sensor_uptime(conn, now - UPTIME_WINDOW, now)
    out: dict[str, tuple[float, str]] = {}
    if up.percent is not None:
        out["SensorUptimePercent"] = (up.percent, "Percent")
    stuck = conn.execute(
        "SELECT count(*) FROM alerts WHERE sms_state IN ('pending', 'sending') AND sent_at < %s",
        (now - timedelta(minutes=10),),
    ).fetchone()[0]
    out["AlertSmsWaiting"] = (stuck, "Count")
    conn.commit()
    return out


_sms: SmsConfig | None = None


def tick_handler(event: Any, context: Any) -> dict[str, list[str]]:
    global _sms
    if _sms is None:
        _sms = SmsConfig.from_env()
    now = datetime.now(UTC)
    with _connect() as conn:
        out = tick(conn, now, _sms)
        metrics = health_metrics(conn, now)
    log.info(json.dumps({"event": "tick", **out}))
    print(emf(now, metrics), flush=True)  # EMF must be the whole log line, so not via the logger's format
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
