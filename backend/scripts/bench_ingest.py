"""Measure how fast ingest stores readings (brief: "thousands of readings per minute").

    uv run python scripts/bench_ingest.py postgresql://localhost/sca_bench --messages 50000 --batch 500

Use an EMPTY scratch database with schema.sql and seed.sql loaded: it writes
fake readings for the 24 demo sensors, one per minute going back in time.
Prints messages per second and per minute. It measures our code plus the
database on this machine, not AWS; it shows whether the design is in the right
range, not the final number.
"""

import argparse
import time
from datetime import UTC, datetime, timedelta

import psycopg

from sca_core.demo import GATEWAY, SENSORS, UNITS
from sca_core.store import ingest_batch


def messages(n: int, start: datetime):
    per_sensor = n // len(SENSORS) + 1
    count = 0
    for k in range(per_sensor):
        ts = (start + timedelta(minutes=k)).isoformat().replace("+00:00", "Z")
        for s in SENSORS:
            if count == n:
                return
            yield (
                f"sca/v1/{s.zone_id}/{s.type}/{s.sensor_id}/reading",
                {
                    "v": 1, "sensorId": s.sensor_id, "type": s.type, "zoneId": s.zone_id, "ts": ts,
                    "value": 50.0, "unit": UNITS[s.type], "battery": 80, "seq": k + 1,
                    "gatewayId": GATEWAY[s.zone_id], "buffered": False, "simulated": True,
                },
            )  # fmt: skip
            count += 1


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("database_url")
    p.add_argument("--messages", type=int, default=50_000)
    p.add_argument("--batch", type=int, default=500)
    a = p.parse_args()

    start = datetime(2020, 1, 1, tzinfo=UTC)
    with psycopg.connect(a.database_url) as conn:
        if conn.execute("SELECT count(*) FROM readings").fetchone()[0]:
            raise SystemExit("Use an empty scratch database: readings is not empty.")
        all_msgs = list(messages(a.messages, start))
        stored, t0 = 0, time.perf_counter()
        for i in range(0, len(all_msgs), a.batch):
            batch = all_msgs[i : i + a.batch]
            # "Arrived" just after the newest reading in the batch, as live data would.
            arrived = datetime.fromisoformat(batch[-1][1]["ts"].replace("Z", "+00:00"))
            stored += ingest_batch(conn, batch, received_at=arrived).stored
        secs = time.perf_counter() - t0
    rate = stored / secs
    print(f"stored {stored} readings in {secs:.1f} s, batches of {a.batch}")
    print(f"{rate:,.0f} readings/second = {rate * 60:,.0f} readings/minute (one connection)")


if __name__ == "__main__":
    main()
