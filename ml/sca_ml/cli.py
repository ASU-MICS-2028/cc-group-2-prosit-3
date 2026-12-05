"""Command line: ``sca-ml train | publish | worker | twin``."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="sca-ml")
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train", help="train and test every model on the back-filled history")
    t.add_argument("--data", default="data", help="folder with history.csv.gz, truth.csv.gz, faults.csv")
    sub.add_parser("publish", help="copy model versions and test results into the database")
    w = sub.add_parser("worker", help="run predictions and the AI coordinator every 15 (simulated) minutes")
    w.add_argument("--once", action="store_true", help="run one cycle and exit")
    tw = sub.add_parser("twin", help="digital twin: compare today's collection routine with the AI plan")
    tw.add_argument("--days", type=int, default=60)
    tw.add_argument("--start", default="2026-05-01")
    tw.add_argument("--seed", type=int, default=7)
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if a.cmd == "train":
        from .train import run

        print(json.dumps(run(Path(a.data)), indent=2, default=str))
    elif a.cmd == "publish":
        import psycopg

        from .registry import publish_to_db

        with psycopg.connect(os.environ.get("DATABASE_URL", "postgresql://sca:sca@localhost:5432/sca")) as conn:
            publish_to_db(conn)
        print("published")
    elif a.cmd == "worker":
        from .worker import Worker

        Worker().run(once=a.once)
    elif a.cmd == "twin":
        from .twin import compare

        print(json.dumps(compare(a.start, a.days, a.seed), indent=2))


if __name__ == "__main__":
    main()
