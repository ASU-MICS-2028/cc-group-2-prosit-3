"""Command line: ``sca-backend migrate | seed | ingest | load | api | stress-setup | metrics | uptime``."""
from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import get_settings
from .db import drop_stress, migrate, seed, seed_stress


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="sca-backend")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate", help="create or update the database schema")
    sub.add_parser("seed", help="load zones, gateways and sensors from shared/registry.json")
    sub.add_parser("init", help="migrate + seed")
    i = sub.add_parser("ingest", help="run the MQTT -> database ingest service")
    i.add_argument("--client-id", default="ingest-1")
    ld = sub.add_parser("load", help="bulk-load a back-filled history CSV")
    ld.add_argument("csv")
    a = sub.add_parser("api", help="run the REST API")
    a.add_argument("--host", default="0.0.0.0")
    a.add_argument("--port", type=int, default=8000)
    st = sub.add_parser("stress-setup", help="register (or remove) load-test sensors")
    st.add_argument("--sensors", type=int, default=2000)
    st.add_argument("--remove", action="store_true")
    m = sub.add_parser("metrics", help="show ingest throughput for the last N minutes")
    m.add_argument("--minutes", type=int, default=10)
    u = sub.add_parser("uptime", help="sensor uptime over the last N hours (target 99.5%%)")
    u.add_argument("--hours", type=float, default=24)
    u.add_argument("--cloudwatch", action="store_true", help="also publish it to CloudWatch (on AWS)")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    s = get_settings()

    if args.cmd in ("migrate", "init"):
        print("applied:", migrate(s.database_url) or "nothing new")
    if args.cmd in ("seed", "init"):
        seed(s.database_url, s.registry_path)
    if args.cmd == "ingest":
        from .ingest.service import IngestService
        migrate(s.database_url)
        IngestService(s, client_id=args.client_id).run()
    elif args.cmd == "load":
        from .ingest.service import load_history
        print(f"loaded {load_history(s.database_url, args.csv)} readings")
    elif args.cmd == "api":
        import uvicorn
        uvicorn.run("sca_backend.api.app:create_app", factory=True, host=args.host, port=args.port)
    elif args.cmd == "stress-setup":
        if args.remove:
            drop_stress(s.database_url)
        else:
            seed_stress(s.database_url, args.sensors)
    elif args.cmd == "metrics":
        import psycopg
        with psycopg.connect(s.database_url) as conn:
            rows = conn.execute(
                """SELECT minute, received, inserted, duplicates, rejected, batches, max_lag_ms
                   FROM ingest_metrics WHERE minute > now() - make_interval(mins => %s) ORDER BY minute""",
                (args.minutes,),
            ).fetchall()
        for r in rows:
            print(json.dumps({"minute": r[0].isoformat(), "received": r[1], "inserted": r[2],
                              "duplicates": r[3], "rejected": r[4], "batches": r[5], "maxLagMs": r[6]}))

    elif args.cmd == "uptime":
        from datetime import datetime, timedelta, timezone

        import psycopg

        from .uptime import TARGET_PERCENT, publish_cloudwatch, sensor_uptime
        end = datetime.now(timezone.utc)
        with psycopg.connect(s.database_url) as conn:
            up = sensor_uptime(conn, end - timedelta(hours=args.hours), end)
        print(json.dumps({"percent": up.percent, "byType": up.by_type, "target": TARGET_PERCENT}))
        if args.cloudwatch:
            publish_cloudwatch(up)


if __name__ == "__main__":
    main()
