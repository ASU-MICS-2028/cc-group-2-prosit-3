"""``sca-mr``: run the MapReduce batch analytics.

    sca-mr pipeline --input data/history.csv.gz --out mr-out      # all three jobs + report
    sca-mr run sensor_day --input split-*.csv.gz --out mr-out/sensor_day
    sca-mr split data/history.csv.gz --parts 8 --out mr-out/splits
    sca-mr export --out data/readings.csv.gz                       # live readings from PostgreSQL
    sca-mr load-db mr-out                                          # zone_daily into PostgreSQL (open data API)
"""
from __future__ import annotations

import argparse
import csv
import glob
import gzip
import json
import logging
import os
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

from . import engine
from .jobs import JOBS

log = logging.getLogger("sca_mr")

ZONE_DAILY_FIELDS = ["pm25_mean", "pm25_over_who24h", "bin_full_share", "flood_drain_hours", "drain_max",
                     "rain_mm", "uptime", "sensors", "readings"]


def _expand(patterns: list[str]) -> list[str]:
    out: list[str] = []
    for p in patterns:
        path = Path(p)
        if path.is_dir():
            out += sorted(str(x) for x in path.glob("part-r-*"))
        else:
            out += sorted(glob.glob(p)) or [p]
    return out


# ------------------------------------------------------------------ commands
def cmd_split(a) -> None:
    parts = engine.split_file(a.src, a.out, a.parts)
    print(f"{len(parts)} splits in {a.out}")


def cmd_run(a) -> None:
    job = JOBS[a.job]
    inputs = _expand(a.input)
    if a.engine == "spark":
        from .spark import run as spark_run
        t0 = time.perf_counter()
        n = spark_run(job, inputs, a.out, a.workers)
        print(json.dumps({"job": job.name, "engine": "spark", "records": n, "seconds": round(time.perf_counter() - t0, 1)}))
        return
    s = engine.run(job, inputs, a.out, workers=a.workers, reducers=a.reducers, log=log.info)
    print(json.dumps(s, indent=2))


def cmd_pipeline(a) -> None:
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    inputs = _expand(a.input)
    if len(inputs) == 1 and a.splits > 1:
        log.info("splitting %s into %d input splits", inputs[0], a.splits)
        inputs = engine.split_file(inputs[0], out / "splits", a.splits)
    t_split = time.perf_counter() - t0
    runs = {"split_seconds": round(t_split, 2), "jobs": {}}
    s1 = engine.run(JOBS["sensor_day"], inputs, out / "sensor_day", a.workers, a.reducers, log.info)
    runs["jobs"]["sensor_day"] = s1
    days = _expand([str(out / "sensor_day")])
    for name in ("zone_daily", "hotspots"):
        runs["jobs"][name] = engine.run(JOBS[name], days, out / name, a.workers, a.reducers, log.info)
    runs["total_seconds"] = round(time.perf_counter() - t0, 2)
    (out / "pipeline.json").write_text(json.dumps(runs, indent=2))
    write_report(out, runs)
    print(f"done in {runs['total_seconds']}s; see {out / 'report.md'}")


def cmd_report(a) -> None:
    out = Path(a.dir)
    runs = json.loads((out / "pipeline.json").read_text()) if (out / "pipeline.json").exists() else None
    write_report(out, runs)
    print(out / "report.md")


def cmd_export(a) -> None:
    """Export the readings table to a gzip CSV in the same layout as ``sca-sim backfill``."""
    import psycopg

    url = a.db or os.environ["DATABASE_URL"]
    sql = ("COPY (SELECT sensor_id, to_char(ts AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), value "
           "FROM readings WHERE value IS NOT NULL ORDER BY ts) TO STDOUT WITH (FORMAT csv, HEADER false)")
    n = 0
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    with psycopg.connect(url) as conn, gzip.open(a.out, "wt", newline="") as fh:
        fh.write("sensor_id,ts,value\n")
        with conn.cursor().copy(sql) as cp:
            for block in cp:
                text = bytes(block).decode()
                n += text.count("\n")
                fh.write(text)
    print(f"{n} readings -> {a.out}")


def cmd_load_db(a) -> None:
    """Upsert zone_daily results into PostgreSQL, where the open data API serves them."""
    import psycopg

    url = a.db or os.environ["DATABASE_URL"]
    rows = [(k[0], k[1], json.dumps(v), v.get("pm25_mean"), v.get("bin_full_share"), v.get("flood_drain_hours"),
             v.get("rain_mm"), v.get("uptime"))
            for k, v in engine.read_output(Path(a.dir) / "zone_daily")]
    with psycopg.connect(url) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS zone_daily_stats (
            zone_id text NOT NULL, day date NOT NULL, stats jsonb NOT NULL,
            pm25_mean real, bin_full_share real, flood_drain_hours real, rain_mm real, uptime real,
            computed_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (zone_id, day))""")
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO zone_daily_stats (zone_id, day, stats, pm25_mean, bin_full_share, flood_drain_hours, rain_mm, uptime)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (zone_id, day) DO UPDATE SET stats = EXCLUDED.stats, pm25_mean = EXCLUDED.pm25_mean,
                     bin_full_share = EXCLUDED.bin_full_share, flood_drain_hours = EXCLUDED.flood_drain_hours,
                     rain_mm = EXCLUDED.rain_mm, uptime = EXCLUDED.uptime, computed_at = now()""", rows)
    print(f"{len(rows)} zone-days loaded into zone_daily_stats")


# ------------------------------------------------------------------ report
def write_report(out: Path, runs: dict | None) -> None:
    daily = sorted(engine.read_output(out / "zone_daily"))
    with open(out / "zone_daily.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["zone", "date", *ZONE_DAILY_FIELDS])
        for (zone, day), v in daily:
            w.writerow([zone, day, *[v.get(f) for f in ZONE_DAILY_FIELDS]])

    yearly: dict[tuple[str, str], dict] = defaultdict(lambda: defaultdict(list))
    for (zone, day), v in daily:
        y = yearly[(zone, day[:4])]
        for f in ("pm25_mean", "bin_full_share", "uptime"):
            if v.get(f) is not None:
                y[f].append(v[f])
        y["flood"].append(v["flood_drain_hours"])
        y["rain"].append(v["rain_mm"] or 0)
        y["who"].append(1 if v.get("pm25_over_who24h") else 0)
    year_rows = []
    for (zone, year), y in sorted(yearly.items()):
        year_rows.append({
            "zone": zone, "year": year, "days": len(y["flood"]),
            "pm25_mean": round(statistics.fmean(y["pm25_mean"]), 1) if y["pm25_mean"] else None,
            "who24h_days_over": sum(y["who"]),
            "bin_full_share": round(statistics.fmean(y["bin_full_share"]), 3) if y["bin_full_share"] else None,
            "flood_drain_hours": round(sum(y["flood"]), 1),
            "rain_mm": round(sum(y["rain"])),
            "uptime": round(statistics.fmean(y["uptime"]), 4) if y["uptime"] else None,
        })
    _write_csv(out / "zone_yearly.csv", year_rows)

    hot = sorted(engine.read_output(out / "hotspots"))
    top_rows = []
    by_year: dict[str, list] = defaultdict(list)
    for (year, sid), v in hot:
        by_year[year].append((sid, v))
    for year, items in sorted(by_year.items()):
        for kind in ("drain", "bin"):
            ranked = sorted((x for x in items if x[1]["type"] == kind), key=lambda x: -x[1]["danger_hours"])
            for rank, (sid, v) in enumerate(ranked[:3], 1):
                top_rows.append({"year": year, "type": kind, "rank": rank, "sensor": sid, "place": v["place"],
                                 "zone": v["zone"], "danger_hours": v["danger_hours"], "danger_days": v["danger_days"],
                                 "watch_hours": v["watch_hours"]})
    _write_csv(out / "hotspots_top.csv", top_rows)

    md = ["# SmartCity Accra: MapReduce batch analytics", ""]
    if runs:
        md += ["## Jobs", "", "| Job | Map tasks | Reduce tasks | Input records | Map output | After combiner | Output | Seconds |",
               "|---|---|---|---|---|---|---|---|"]
        for name, s in runs["jobs"].items():
            c = s["counters"]
            md.append(f"| {name} | {s['map_tasks']} | {s['reduce_tasks']} | {c.get('map.input_records', 0):,} | "
                      f"{c.get('map.output_records', 0):,} | {c.get('combine.output_records', 0):,} | "
                      f"{c.get('reduce.output_records', 0):,} | {s['seconds']['total']} |")
        md += ["", f"Total, including splitting: {runs['total_seconds']} s.", ""]
    md += ["## Zone indicators per year", "",
           "| Zone | Year | Days | PM2.5 mean | Days over WHO 24 h | Bin-full share | Flood drain-hours | Rain mm | Uptime |",
           "|---|---|---|---|---|---|---|---|---|"]
    for r in year_rows:
        md.append(f"| {r['zone']} | {r['year']} | {r['days']} | {r['pm25_mean']} | {r['who24h_days_over']} | "
                  f"{r['bin_full_share']} | {r['flood_drain_hours']} | {r['rain_mm']} | {r['uptime']} |")
    md += ["", "## Hotspots (top 3 drains and bins per year, by hours at danger level)", "",
           "| Year | Type | Rank | Sensor | Place | Zone | Danger hours | Danger days |", "|---|---|---|---|---|---|---|---|"]
    for r in top_rows:
        md.append(f"| {r['year']} | {r['type']} | {r['rank']} | {r['sensor']} | {r['place']} | {r['zone']} | "
                  f"{r['danger_hours']} | {r['danger_days']} |")
    (out / "report.md").write_text("\n".join(md) + "\n")


def _write_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="") as fh:
        if not rows:
            return
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


# ------------------------------------------------------------------ main
def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="sca-mr", description="SmartCity Accra MapReduce batch analytics")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("split", help="cut a big CSV into input splits")
    s.add_argument("src")
    s.add_argument("--parts", type=int, default=engine.default_workers() * 2)
    s.add_argument("--out", required=True)
    s.set_defaults(func=cmd_split)

    r = sub.add_parser("run", help="run one job")
    r.add_argument("job", choices=sorted(JOBS))
    r.add_argument("--input", nargs="+", required=True, help="files, globs or a previous job's output folder")
    r.add_argument("--out", required=True)
    r.add_argument("--workers", type=int, default=engine.default_workers())
    r.add_argument("--reducers", type=int, default=2)
    r.add_argument("--engine", choices=["local", "spark"], default="local")
    r.set_defaults(func=cmd_run)

    pl = sub.add_parser("pipeline", help="sensor_day, then zone_daily and hotspots, then the report")
    pl.add_argument("--input", nargs="+", required=True)
    pl.add_argument("--out", required=True)
    pl.add_argument("--splits", type=int, default=engine.default_workers() * 2)
    pl.add_argument("--workers", type=int, default=engine.default_workers())
    pl.add_argument("--reducers", type=int, default=2)
    pl.set_defaults(func=cmd_pipeline)

    rp = sub.add_parser("report", help="write report.md and CSVs from a pipeline folder")
    rp.add_argument("dir")
    rp.set_defaults(func=cmd_report)

    e = sub.add_parser("export", help="export the readings table to CSV (input for the pipeline)")
    e.add_argument("--out", required=True)
    e.add_argument("--db")
    e.set_defaults(func=cmd_export)

    ld = sub.add_parser("load-db", help="load zone_daily into PostgreSQL for the open data API")
    ld.add_argument("dir")
    ld.add_argument("--db")
    ld.set_defaults(func=cmd_load_db)

    a = p.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main(sys.argv[1:])
