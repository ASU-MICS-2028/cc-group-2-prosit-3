"""Write a batch of validated messages to PostgreSQL in one transaction.

Batching is what makes thousands of readings per minute cheap: one round trip
and one commit per batch instead of per message. Readings go in with COPY
(PostgreSQL's bulk-load command) into a temporary table, then
``INSERT ... ON CONFLICT DO NOTHING`` moves them into ``readings``, silently
skipping duplicates (QoS 1 can deliver a message twice).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime

import psycopg

from .validate import Reading, SensorStatus


@dataclass
class Batch:
    readings: list[Reading] = field(default_factory=list)
    statuses: list[SensorStatus] = field(default_factory=list)
    gateways: list[dict] = field(default_factory=list)
    clock: dict | None = None
    forecasts: list[dict] = field(default_factory=list)
    rejected: list[tuple[str, str, str]] = field(default_factory=list)  # (topic, reason, payload)
    received: int = 0


@dataclass
class WriteResult:
    inserted: int
    duplicates: int


def write_batch(conn: psycopg.Connection, b: Batch, received_at: datetime) -> WriteResult:
    inserted_rows: list[tuple] = []
    with conn.transaction():
        if b.readings:
            conn.execute(
                "CREATE TEMP TABLE IF NOT EXISTS tmp_readings (LIKE readings INCLUDING DEFAULTS) ON COMMIT DELETE ROWS"
            )
            with conn.cursor() as cur:
                with cur.copy(
                    "COPY tmp_readings (sensor_id, ts, value, battery, seq, buffered, simulated, received_at) FROM STDIN"
                ) as cp:
                    for r in b.readings:
                        cp.write_row((r.sensor_id, r.ts, r.value, r.battery, r.seq, r.buffered, r.simulated, received_at))
                cur.execute(
                    """INSERT INTO readings SELECT DISTINCT ON (sensor_id, ts) * FROM tmp_readings
                       ORDER BY sensor_id, ts
                       ON CONFLICT (sensor_id, ts) DO NOTHING
                       RETURNING sensor_id, ts, value, battery, seq"""
                )
                inserted_rows = cur.fetchall()
            _update_latest(conn, inserted_rows, received_at)

        for s in b.statuses:
            conn.execute(
                """UPDATE sensors SET battery = COALESCE(%s, battery), rssi = COALESCE(%s, rssi),
                     last_seen_at = GREATEST(last_seen_at, %s) WHERE sensor_id = %s""",
                (s.battery, s.rssi, s.ts, s.sensor_id),
            )
        for g in b.gateways:
            conn.execute(
                """UPDATE gateways SET online = %s, storm_mode = %s, backlog = %s,
                     last_seen_at = GREATEST(last_seen_at, %s), last_status = %s WHERE gateway_id = %s""",
                (bool(g.get("online")), bool(g.get("stormMode", False)), int(g.get("backlog", 0)),
                 g.get("ts"), json.dumps(g), g["gatewayId"]),
            )
        if b.clock:
            conn.execute(
                """INSERT INTO sim_clock (id, ts, speed, scenario, updated_at) VALUES (1, %s, %s, %s, now())
                   ON CONFLICT (id) DO UPDATE SET ts = EXCLUDED.ts, speed = EXCLUDED.speed,
                     scenario = EXCLUDED.scenario, updated_at = now()""",
                (b.clock["ts"], b.clock.get("speed", 1.0), b.clock.get("scenario")),
            )
        for f in b.forecasts:
            conn.execute(
                """INSERT INTO weather_forecasts (zone_id, issued_at, rain_2h_mm, rain_6h_mm, source)
                   VALUES (%(zone_id)s, %(issued_at)s, %(rain_2h_mm)s, %(rain_6h_mm)s, %(source)s)
                   ON CONFLICT (zone_id, issued_at) DO UPDATE SET rain_2h_mm = EXCLUDED.rain_2h_mm,
                     rain_6h_mm = EXCLUDED.rain_6h_mm""", f)
        if b.rejected:
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO rejected_messages (topic, reason, payload) VALUES (%s, %s, %s)", b.rejected
                )
    return WriteResult(inserted=len(inserted_rows), duplicates=len(b.readings) - len(inserted_rows))


def _update_latest(conn: psycopg.Connection, rows: list, received_at: datetime) -> None:
    """Keep latest_readings and the sensors' health columns current."""
    newest: dict[str, tuple] = {}
    for row in rows:
        sid, ts = row["sensor_id"], row["ts"]
        if sid not in newest or ts > newest[sid]["ts"]:
            newest[sid] = row
    if not newest:
        return
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO latest_readings (sensor_id, ts, value, received_at) VALUES (%s, %s, %s, %s)
               ON CONFLICT (sensor_id) DO UPDATE SET ts = EXCLUDED.ts, value = EXCLUDED.value,
                 received_at = EXCLUDED.received_at
               WHERE latest_readings.ts < EXCLUDED.ts""",
            [(r["sensor_id"], r["ts"], r["value"], received_at) for r in newest.values()],
        )
        cur.executemany(
            """UPDATE sensors SET last_seen_at = GREATEST(last_seen_at, %s),
                 battery = CASE WHEN last_seen_at IS NULL OR %s >= last_seen_at THEN COALESCE(%s, battery) ELSE battery END,
                 last_seq = CASE WHEN last_seen_at IS NULL OR %s >= last_seen_at THEN %s ELSE last_seq END
               WHERE sensor_id = %s""",
            [(r["ts"], r["ts"], r["battery"], r["ts"], r["seq"], r["sensor_id"]) for r in newest.values()],
        )


def record_metrics(conn: psycopg.Connection, minute: datetime, received: int, res: WriteResult,
                   rejected: int, lag_ms: int) -> None:
    conn.execute(
        """INSERT INTO ingest_metrics (minute, received, inserted, duplicates, rejected, batches, max_lag_ms)
           VALUES (%s, %s, %s, %s, %s, 1, %s)
           ON CONFLICT (minute) DO UPDATE SET
             received = ingest_metrics.received + EXCLUDED.received,
             inserted = ingest_metrics.inserted + EXCLUDED.inserted,
             duplicates = ingest_metrics.duplicates + EXCLUDED.duplicates,
             rejected = ingest_metrics.rejected + EXCLUDED.rejected,
             batches = ingest_metrics.batches + 1,
             max_lag_ms = GREATEST(ingest_metrics.max_lag_ms, EXCLUDED.max_lag_ms)""",
        (minute, received, res.inserted, res.duplicates, rejected, lag_ms),
    )

