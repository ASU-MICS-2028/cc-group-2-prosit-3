"""AWS Lambda entry points for sensor ingest.

Two ways in, same code behind them, so the pipeline choice (contract §8 q1)
is a deployment setting, not a code change:

* `iot_rule_handler`: IoT Core rule -> Lambda directly. Rule SQL:
      SELECT *, topic() AS topic FROM 'sca/v1/+/+/+/reading'
* `kinesis_handler`: IoT Core rule -> Kinesis Data Stream -> Lambda, same SQL.

Messages that fail validation are logged and sent to the dead-letter queue
(SQS, `DLQ_URL`) rather than retried: retrying a bad message never fixes it.
Database errors raise, so AWS retries the whole batch; `seq` and the primary
key make the retry safe.
"""

import base64
import json
import logging
import os
from datetime import UTC, datetime
from typing import Any

import psycopg

from sca_core.store import ingest_batch

log = logging.getLogger("sca.ingest")
log.setLevel(logging.INFO)

_conn: psycopg.Connection | None = None


def _connection() -> psycopg.Connection:
    """One connection per Lambda container, reused between calls."""
    global _conn
    if _conn is None or _conn.closed:
        _conn = psycopg.connect(os.environ["DATABASE_URL"])
    return _conn


def reset_connection() -> None:
    global _conn
    if _conn is not None and not _conn.closed:
        _conn.close()
    _conn = None


def send_dead_letters(items: list[dict[str, Any]]) -> None:
    """Send rejected messages to SQS, if a queue is configured."""
    for item in items:
        log.warning(json.dumps({"event": "rejected", **item}, default=str))
    url = os.environ.get("DLQ_URL")
    if not url or not items:
        return
    import boto3  # provided by the Lambda runtime

    sqs = boto3.client("sqs")
    for i in range(0, len(items), 10):  # SQS takes at most 10 per call
        sqs.send_message_batch(
            QueueUrl=url,
            Entries=[
                {"Id": str(n), "MessageBody": json.dumps(it, default=str)} for n, it in enumerate(items[i : i + 10])
            ],
        )


def _split(obj: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    payload = dict(obj)
    return payload.pop("topic", ""), payload


def _run(records: list[tuple[str, Any]], early_rejects: list[dict[str, Any]]) -> dict[str, int]:
    try:
        result = ingest_batch(_connection(), records, received_at=datetime.now(UTC))
    except psycopg.OperationalError:
        reset_connection()  # stale connection: drop it so the retry reconnects
        raise
    dead = early_rejects + [{"topic": r.topic, "payload": r.payload, "reason": r.reason} for r in result.rejected]
    send_dead_letters(dead)
    summary = {
        "stored": result.stored,
        "duplicates": result.duplicates,
        "missing": result.missing,
        "rejected": len(dead),
    }
    log.info(json.dumps({"event": "ingested", **summary}))
    return summary


def iot_rule_handler(event: dict[str, Any], context: Any) -> dict[str, int]:
    topic, payload = _split(event)
    return _run([(topic, payload)], [])


def kinesis_handler(event: dict[str, Any], context: Any) -> dict[str, list]:
    records, early = [], []
    for rec in event.get("Records", []):
        raw = rec["kinesis"]["data"]
        try:
            obj = json.loads(base64.b64decode(raw))
            if not isinstance(obj, dict):
                raise ValueError("not a JSON object")
        except ValueError as err:
            early.append({"topic": "", "payload": raw, "reason": f"invalid JSON: {err}"})
            continue
        records.append(_split(obj))
    _run(records, early)
    return {"batchItemFailures": []}
