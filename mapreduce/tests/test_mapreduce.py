"""Tests for the MapReduce engine and jobs.

The key checks:
* the engine gives the same answer with 1 or many workers, splits and reducers
  (a MapReduce job must not depend on how the data is partitioned);
* the combiner does not change the result;
* sensor_day's time-weighted figures are right on a hand-made day;
* the Hadoop Streaming path (map | sort | reduce) gives the same output as the engine.
"""
from __future__ import annotations

import gzip
import json
import random
import subprocess
import sys
from pathlib import Path

import pytest

from sca_mr import engine
from sca_mr.jobs import JOBS, sensor_day, zone_daily
from sca_mr.registry import sensors

REG = sensors()
DRAIN = next(s for s, m in REG.items() if m["type"] == "drain")
BIN = next(s for s, m in REG.items() if m["type"] == "bin")
AIR = next(s for s, m in REG.items() if m["type"] == "air")
RAIN = next(s for s, m in REG.items() if m["type"] == "rain")


def _csv(rows: list[tuple[str, str, float | str]]) -> str:
    return "sensor_id,ts,value,battery,seq,buffered,simulated,received_at\n" + "".join(
        f"{s},{t},{v},90,1,False,True,{t}\n" for s, t, v in rows)


def _fake_history(days: int = 6, seed: int = 1) -> list[tuple[str, str, float]]:
    rng = random.Random(seed)
    rows = []
    for d in range(days):
        day = f"2026-06-{d + 1:02d}"
        for sid in list(REG)[:12]:
            minute = rng.randrange(0, 20)
            while minute < 1440:
                v = round(rng.uniform(0, 100), 1)
                rows.append((sid, f"{day}T{minute // 60:02d}:{minute % 60:02d}:00Z", v))
                minute += rng.choice([1, 5, 15, 30, 60])
    rng.shuffle(rows)  # late, out-of-order arrival, as after an outage
    return rows


def _write_splits(tmp: Path, rows, parts: int) -> list[str]:
    paths = []
    for i in range(parts):
        p = tmp / f"in-{i}.csv.gz"
        with gzip.open(p, "wt") as fh:
            fh.write(_csv(rows[i::parts]))
        paths.append(str(p))
    return paths


def _result(out: Path) -> dict:
    return {k: v for k, v in engine.read_output(out)}


def test_sensor_day_time_weighting(tmp_path):
    # drain at 50 from 00:00, 85 from 06:00, 40 from 06:30, then silent after 07:00 + 45 min
    rows = [(DRAIN, "2026-06-01T00:00:00Z", 50), (DRAIN, "2026-06-01T00:30:00Z", 50),
            (DRAIN, "2026-06-01T06:00:00Z", 85), (DRAIN, "2026-06-01T06:30:00Z", 40),
            (DRAIN, "2026-06-01T07:00:00Z", 40)]
    out = list(sensor_day.reducer((DRAIN, "2026-06-01"), [[int(t[11:13]) * 3600 + int(t[14:16]) * 60, v] for _, t, v in rows]))
    (_, v), = out
    assert v["danger_min"] == 30.0          # 06:00-06:30 at 85
    assert v["watch_min"] == 30.0
    # covered: 00:00-00:30, 00:30-01:15 (45 min cap), 06:00-06:30, 06:30-07:00, 07:00-07:45
    assert v["covered_min"] == 30 + 45 + 30 + 30 + 45
    assert v["longest_gap_min"] == 330.0


def test_carry_in_crosses_midnight():
    pairs = list(sensor_day.mapper(f"{RAIN},2026-06-01T23:50:00Z,12,90,1,False,True,x\n"))
    assert [k for k, _ in pairs] == [(RAIN, "2026-06-01"), (RAIN, "2026-06-02")]
    assert pairs[1][1][0] == -600
    # next day: the carry-in covers 00:00-00:35 at 12 mm/h = 7 mm
    (_, v), = sensor_day.reducer((RAIN, "2026-06-02"), [[-600, 12.0], [3600, 0.0]])
    assert v["rain_mm"] == 7.0


def test_mapper_skips_header_blanks_and_unknown_sensors():
    assert list(sensor_day.mapper("sensor_id,ts,value\n")) == []
    assert list(sensor_day.mapper(f"{DRAIN},2026-06-01T00:00:00Z,,90\n")) == []
    assert list(sensor_day.mapper("STRESS-0001,2026-06-01T00:00:00Z,3,90\n")) == []


@pytest.mark.parametrize("parts,workers,reducers", [(1, 1, 1), (3, 2, 2), (5, 2, 4)])
def test_same_result_however_the_work_is_split(tmp_path, parts, workers, reducers):
    rows = _fake_history()
    ref = engine.run(JOBS["sensor_day"], _write_splits(tmp_path, rows, 1), tmp_path / "ref", 1, 1)
    assert ref["counters"]["map.input_records"] == len(rows) + 1
    got = engine.run(JOBS["sensor_day"], _write_splits(tmp_path, rows, parts), tmp_path / "got", workers, reducers)
    assert _result(tmp_path / "got") == _result(tmp_path / "ref")
    assert got["counters"]["reduce.output_records"] == ref["counters"]["reduce.output_records"]


def test_combiner_does_not_change_the_answer(tmp_path):
    rows = _fake_history()
    engine.run(JOBS["sensor_day"], _write_splits(tmp_path, rows, 3), tmp_path / "sd", 1, 2)
    days = sorted(str(p) for p in (tmp_path / "sd").glob("part-r-*"))
    with_c = engine.run(JOBS["zone_daily"], days, tmp_path / "with", 1, 2)
    no_c = engine.Job("zone_daily_nc", zone_daily.mapper, zone_daily.reducer)
    without = engine.run(no_c, days, tmp_path / "without", 1, 2)
    assert _result(tmp_path / "with") == _result(tmp_path / "without")
    assert with_c["counters"]["combine.output_records"] < without["counters"]["combine.output_records"]


def test_zone_daily_against_a_direct_calculation(tmp_path):
    """An independent pandas calculation of bin-full share must agree with the MapReduce chain."""
    pd = pytest.importorskip("pandas")
    rows = [(BIN, f"2026-06-01T{h:02d}:00:00Z", 95 if 8 <= h < 14 else 30) for h in range(24)]
    rows += [(BIN, f"2026-06-01T{h:02d}:30:00Z", 95 if 8 <= h < 14 else 30) for h in range(24)]
    engine.run(JOBS["sensor_day"], _write_splits(tmp_path, rows, 2), tmp_path / "sd", 1, 1)
    engine.run(JOBS["zone_daily"], sorted(str(p) for p in (tmp_path / "sd").glob("part-r-*")), tmp_path / "zd", 1, 1)
    (k, v), = engine.read_output(tmp_path / "zd")
    df = pd.DataFrame(rows, columns=["s", "ts", "v"]).assign(ts=lambda d: pd.to_datetime(d.ts)).sort_values("ts")
    s = df.set_index("ts")["v"].resample("1min").ffill()
    s = s.reindex(pd.date_range("2026-06-01", periods=1440, freq="1min", tz="UTC")).ffill()
    assert v["bin_full_share"] == pytest.approx((s >= 90).mean(), abs=1e-3)
    assert k == (REG[BIN]["zone"], "2026-06-01")


def test_hadoop_streaming_pipeline_matches_engine(tmp_path):
    """map | sort | reduce through the streaming entry point, exactly as Hadoop Streaming runs it."""
    rows = _fake_history(days=2)
    src = tmp_path / "in.csv"
    src.write_text(_csv(rows))
    engine.run(JOBS["sensor_day"], [str(src)], tmp_path / "eng", 1, 1)
    py = [sys.executable, "-m", "sca_mr.streaming", "sensor_day"]
    mapped = subprocess.run(py + ["map"], input=src.read_text(), capture_output=True, text=True, check=True).stdout
    shuffled = "".join(sorted(mapped.splitlines(keepends=True)))  # Hadoop's shuffle and sort
    reduced = subprocess.run(py + ["reduce"], input=shuffled, capture_output=True, text=True, check=True).stdout
    assert dict(engine.decode(x) for x in reduced.splitlines()) == _result(tmp_path / "eng")


def test_partitioner_is_stable():
    assert engine.partition(("DL-MK-01", "2026-06-01"), 4) == engine.partition(("DL-MK-01", "2026-06-01"), 4)
    assert {engine.partition((str(i),), 4) for i in range(100)} == {0, 1, 2, 3}


def test_split_file_keeps_every_line(tmp_path):
    rows = _fake_history(days=1)
    src = tmp_path / "all.csv.gz"
    with gzip.open(src, "wt") as fh:
        fh.write(_csv(rows))
    parts = engine.split_file(src, tmp_path / "splits", 3)
    total = sum(sum(1 for _ in gzip.open(p, "rt")) - 1 for p in parts)
    assert total == len(rows)


def test_counters_file_written(tmp_path):
    engine.run(JOBS["sensor_day"], _write_splits(tmp_path, _fake_history(days=1), 2), tmp_path / "o", 1, 2)
    c = json.loads((tmp_path / "o" / "_COUNTERS.json").read_text())
    assert c["map_tasks"] == 2 and c["reduce_tasks"] == 2 and (tmp_path / "o" / "_SUCCESS").exists()
