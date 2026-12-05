"""Writing sensor readings to the database.

`ingest_batch` is the one entry point the ingest Lambda uses, whichever way the
messages arrive (IoT Core rule, Kinesis or a local script).
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import psycopg
from psycopg.rows import dict_row
from pydantic import ValidationError

from .ingest import check_seq, to_row
from .messages import ReadingMessage, TopicError, parse_reading

# A reading stamped later than this after it arrived has a wrong clock. One older
# than this cannot be a gateway backlog (gateways keep 24 hours, contract §3.4).
MAX_AHEAD = timedelta(minutes=5)
MAX_AGE = timedelta(hours=48)


@dataclass(frozen=True)
class Rejected:
    """A message that could not be stored. Sent to the dead-letter queue."""

    topic: str
    payload: Any
    reason: str


@dataclass
class IngestResult:
    stored: int = 0
    duplicates: int = 0
    missing: int = 0
    rejected: list[Rejected] = field(default_factory=list)


def _reason(err: Exception) -> str:
    if isinstance(err, ValidationError):
        return "; ".join(f"{'.'.join(map(str, e['loc'])) or 'message'}: {e['msg']}" for e in err.errors())
    return str(err)


def ingest_batch(
    conn: psycopg.Connection,
    records: Iterable[tuple[str, Any]],
    *,
    received_at: datetime,
) -> IngestResult:
    """Validate and store a batch of `(topic, payload)` reading messages.

    Runs in one transaction. Messages are handled in `seq` order per sensor, so
    a batch may arrive in any order. Invalid messages are returned in
    `rejected`, never raised, so one bad message does not block the rest.
    """
    result = IngestResult()
    valid: list[tuple[str, Any, ReadingMessage]] = []
    for topic, payload in records:
        try:
            if not isinstance(payload, dict):
                raise TopicError("payload is not a JSON object")
            msg = parse_reading(topic, payload)
            if msg.ts > received_at + MAX_AHEAD:
                raise TopicError(f"timestamp {payload['ts']} is in the future: check the device clock")
            if msg.ts < received_at - MAX_AGE:
                raise TopicError(f"timestamp {payload['ts']} is older than {MAX_AGE.total_seconds() / 3600:g} hours")
            valid.append((topic, payload, msg))
        except (ValidationError, TopicError) as err:
            result.rejected.append(Rejected(topic, payload, _reason(err)))

    with conn.transaction():
        ids = sorted({m.sensor_id for _, _, m in valid})
        # Lock each sensor's state row (in a fixed order, to avoid deadlocks
        # between two Lambdas handling the same sensors).
        rows = (
            conn.cursor(row_factory=dict_row)
            .execute(
                "SELECT sensor_id, last_seq, last_ts FROM sensor_state"
                " WHERE sensor_id = ANY(%s) ORDER BY sensor_id FOR UPDATE",
                (ids,),
            )
            .fetchall()
        )
        states = {r["sensor_id"]: r for r in rows}

        known = []
        for topic, payload, msg in valid:
            if msg.sensor_id in states:
                known.append(msg)
            else:
                result.rejected.append(Rejected(topic, payload, f"sensor {msg.sensor_id} is not registered"))
        # Measurement-time order: both normal and buffered messages come out in
        # the order they were taken, even across a sensor reboot.
        known.sort(key=lambda m: (m.sensor_id, m.ts, m.seq))

        changes: dict[str, dict[str, Any]] = {}
        for msg in known:
            st = states[msg.sensor_id]
            ch = changes.setdefault(msg.sensor_id, {"dup": 0, "missing": 0, "recovered": 0, "latest": None})
            if (
                st["last_seq"] is not None
                and msg.seq < st["last_seq"]
                and (st["last_ts"] is None or msg.ts > st["last_ts"])
            ):
                # Lower seq but newer than anything stored: the sensor rebooted
                # and started counting again. Start a new sequence.
                st["last_seq"] = None
            seq = check_seq(last_seq=st["last_seq"], seq=msg.seq)
            if seq.duplicate:
                ch["dup"] += 1
                continue

            row = to_row(msg, received_at=received_at)
            inserted = conn.execute(
                "INSERT INTO readings (sensor_id, ts, value, battery, seq, buffered, simulated, received_at)"
                " VALUES (%(sensor_id)s, %(ts)s, %(value)s, %(battery)s, %(seq)s, %(buffered)s,"
                " %(simulated)s, %(received_at)s)"
                " ON CONFLICT (sensor_id, ts) DO NOTHING",
                row,
            ).rowcount
            if not inserted:
                ch["dup"] += 1
                continue

            result.stored += 1
            ch["missing"] += seq.missing
            if st["last_seq"] is not None and msg.seq < st["last_seq"]:
                ch["recovered"] += 1  # a late message filling an earlier gap
            st["last_seq"] = msg.seq if st["last_seq"] is None else max(st["last_seq"], msg.seq)
            if st["last_ts"] is None or msg.ts > st["last_ts"]:
                st["last_ts"] = msg.ts
                ch["latest"] = msg

        for sensor_id, ch in changes.items():
            latest: ReadingMessage | None = ch["latest"]
            conn.execute(
                """
                UPDATE sensor_state SET
                  last_seq        = %(last_seq)s,
                  last_seen_at    = GREATEST(last_seen_at, %(received_at)s),
                  duplicate_count = duplicate_count + %(dup)s,
                  missing_count   = GREATEST(0, missing_count + %(missing)s - %(recovered)s),
                  last_ts         = COALESCE(%(ts)s, last_ts),
                  last_value      = CASE WHEN %(has_latest)s THEN %(value)s ELSE last_value END,
                  battery         = COALESCE(%(battery)s, battery)
                WHERE sensor_id = %(sensor_id)s
                """,
                {
                    "sensor_id": sensor_id,
                    "last_seq": states[sensor_id]["last_seq"],
                    "received_at": received_at,
                    "dup": ch["dup"],
                    "missing": ch["missing"],
                    "recovered": ch["recovered"],
                    "has_latest": latest is not None,
                    "ts": latest.ts if latest else None,
                    "value": latest.value if latest else None,
                    "battery": latest.battery if latest else None,
                },
            )
            result.duplicates += ch["dup"]
            result.missing += ch["missing"]

    return result
