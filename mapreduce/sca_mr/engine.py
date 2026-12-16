"""A small MapReduce engine that follows Hadoop's execution model.

A job is three plain functions (see ``Job``):

    mapper(record)            -> (key, value) pairs     one input line at a time
    combiner(key, values)     -> (key, value) pairs     optional, runs on each map task's output
    reducer(key, values)      -> (key, value) pairs     once per key, after the shuffle

The engine runs them in the same phases as Hadoop MapReduce:

1. **Split.** Each input file is one *input split* (gzip files cannot be split,
   exactly as in Hadoop). ``sca-mr split`` cuts a big file into several splits
   so the map phase can run in parallel.
2. **Map.** One map task per split, run in parallel worker processes. Each task
   streams its split through the mapper, runs the combiner on its own output
   (local aggregation, which cuts the data sent to the shuffle), then
   *partitions* every key to one of R reducers with a stable hash and writes
   one sorted spill file per reducer.
3. **Shuffle and sort.** Reduce task r k-way merges spill file r from every map
   task (``heapq.merge``), so it sees all values of a key together, keys in order.
4. **Reduce.** One reduce task per partition, also in parallel. Output is
   ``part-r-0000N`` files of ``key<TAB>value`` lines, like Hadoop's.

Keys are tuples of strings and values are JSON, so the same job also runs
unchanged under Hadoop Streaming (see ``streaming.py``).

Counters are collected per phase (records read, map output, combine output,
reduce groups, ...) and written to ``_COUNTERS.json`` next to the output,
in the spirit of Hadoop's job counters.
"""
from __future__ import annotations

import gzip
import heapq
import io
import json
import os
import shutil
import tempfile
import time
import zlib
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

Key = tuple[str, ...]
Pair = tuple[Key, Any]

SEP = "\t"


@dataclass
class Job:
    """One MapReduce job. ``mapper`` gets a raw input line (header lines included: skip them)."""

    name: str
    mapper: Callable[[str], Iterable[Pair]]
    reducer: Callable[[Key, Iterable[Any]], Iterable[Pair]]
    combiner: Callable[[Key, Iterable[Any]], Iterable[Pair]] | None = None
    description: str = ""


@dataclass
class Counters:
    values: dict[str, int] = field(default_factory=lambda: defaultdict(int))

    def add(self, name: str, n: int = 1) -> None:
        self.values[name] += n

    def merge(self, other: dict[str, int]) -> None:
        for k, v in other.items():
            self.values[k] += v

    def as_dict(self) -> dict[str, int]:
        return dict(sorted(self.values.items()))


# ------------------------------------------------------------------ encoding
def encode(key: Key, value: Any) -> str:
    """One ``key<TAB>value`` line. Key parts are joined with '|', value is compact JSON."""
    return "|".join(key) + SEP + json.dumps(value, separators=(",", ":"))


def decode(line: str) -> Pair:
    k, v = line.rstrip("\n").split(SEP, 1)
    return tuple(k.split("|")), json.loads(v)


def partition(key: Key, reducers: int) -> int:
    """Stable hash partitioner (Python's hash() is randomised per process, so it cannot be used)."""
    return zlib.crc32("|".join(key).encode()) % reducers


def open_text(path: str | Path):
    path = str(path)
    return gzip.open(path, "rt", newline="") if path.endswith(".gz") else open(path, "r", newline="")


# ------------------------------------------------------------------ map task
def _map_task(args: tuple[Job, str, int, int, str]) -> dict:
    job, split, task_no, reducers, work = args
    c = Counters()
    t0 = time.perf_counter()
    buckets: dict[Key, list[Any]] = defaultdict(list)
    with open_text(split) as fh:
        for line in fh:
            c.add("map.input_records")
            for key, value in job.mapper(line):
                c.add("map.output_records")
                buckets[key].append(value)
    # combiner: local aggregation inside the map task, before anything is written
    out: list[Pair] = []
    for key, values in buckets.items():
        if job.combiner is not None:
            for pair in job.combiner(key, values):
                out.append(pair)
        else:
            out.extend((key, v) for v in values)
    c.add("combine.output_records", len(out))
    # partition and spill: one sorted file per reducer
    spills: list[list[str]] = [[] for _ in range(reducers)]
    for key, value in out:
        spills[partition(key, reducers)].append(encode(key, value))
    paths = []
    for r, lines in enumerate(spills):
        lines.sort()
        p = Path(work) / f"map-{task_no:05d}-part-{r:05d}"
        p.write_text("".join(x + "\n" for x in lines))
        c.add("map.spilled_bytes", p.stat().st_size)
        paths.append(str(p))
    c.add("map.task_ms", int((time.perf_counter() - t0) * 1000))
    return {"spills": paths, "counters": c.as_dict()}


# ------------------------------------------------------------------ reduce task
def _sorted_pairs(paths: list[str]) -> Iterator[Pair]:
    files = [open(p) for p in paths]
    try:
        for line in heapq.merge(*files):
            yield decode(line)
    finally:
        for f in files:
            f.close()


def _reduce_task(args: tuple[Job, list[str], int, str]) -> dict:
    job, spills, r, out_dir = args
    c = Counters()
    t0 = time.perf_counter()
    out = Path(out_dir) / f"part-r-{r:05d}"
    with open(out, "w") as fh:
        for key, group in groupby(_sorted_pairs(spills), key=lambda kv: kv[0]):
            c.add("reduce.input_groups")
            values = []
            for _, v in group:
                values.append(v)
            c.add("reduce.input_records", len(values))
            for k2, v2 in job.reducer(key, values):
                fh.write(encode(k2, v2) + "\n")
                c.add("reduce.output_records")
    c.add("reduce.task_ms", int((time.perf_counter() - t0) * 1000))
    return {"part": str(out), "counters": c.as_dict()}


# ------------------------------------------------------------------ driver
def run(job: Job, inputs: list[str | Path], out_dir: str | Path, workers: int = 2, reducers: int = 2,
        log: Callable[[str], None] = lambda s: None) -> dict:
    """Run ``job`` over the input splits and write ``part-r-*`` files to ``out_dir``.

    Returns the merged counters plus timings. ``workers=1`` runs everything in this process.
    """
    inputs = [str(p) for p in inputs]
    if not inputs:
        raise ValueError("no input splits")
    out = Path(out_dir)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    counters = Counters()
    t_start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix=f"sca-mr-{job.name}-") as work:
        pool = ProcessPoolExecutor(max_workers=workers) if workers > 1 else None
        try:
            mapper_args = [(job, s, i, reducers, work) for i, s in enumerate(inputs)]
            t0 = time.perf_counter()
            maps = list(pool.map(_map_task, mapper_args) if pool else map(_map_task, mapper_args))
            t_map = time.perf_counter() - t0
            log(f"{job.name}: map phase done, {len(maps)} tasks in {t_map:.1f}s")
            for m in maps:
                counters.merge(m["counters"])
            # shuffle: reduce task r takes spill r from every map task
            reduce_args = [(job, [m["spills"][r] for m in maps], r, str(out)) for r in range(reducers)]
            t0 = time.perf_counter()
            reds = list(pool.map(_reduce_task, reduce_args) if pool else map(_reduce_task, reduce_args))
            t_reduce = time.perf_counter() - t0
            log(f"{job.name}: reduce phase done, {len(reds)} tasks in {t_reduce:.1f}s")
            for r in reds:
                counters.merge(r["counters"])
        finally:
            if pool:
                pool.shutdown()
    summary = {
        "job": job.name,
        "splits": len(inputs),
        "map_tasks": len(inputs),
        "reduce_tasks": reducers,
        "workers": workers,
        "seconds": {"map": round(t_map, 2), "shuffle_reduce": round(t_reduce, 2),
                    "total": round(time.perf_counter() - t_start, 2)},
        "counters": counters.as_dict(),
    }
    (out / "_COUNTERS.json").write_text(json.dumps(summary, indent=2))
    (out / "_SUCCESS").write_text("")
    return summary


def read_output(out_dir: str | Path) -> Iterator[Pair]:
    """All ``(key, value)`` pairs a job wrote, in key order within each part file."""
    for p in sorted(Path(out_dir).glob("part-r-*")):
        with open(p) as fh:
            for line in fh:
                yield decode(line)


def split_file(src: str | Path, out_dir: str | Path, parts: int, header: bool = True) -> list[str]:
    """Cut one (gzip) CSV into ``parts`` gzip splits of whole lines, each keeping the header.

    Lines are dealt round-robin in blocks of 50,000, so every split covers the whole
    period. This plays the role of HDFS blocks: the unit a map task works on.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    names = [out / f"split-{i:05d}.csv.gz" for i in range(parts)]
    fhs = [gzip.open(n, "wt", newline="", compresslevel=3) for n in names]
    try:
        with open_text(src) as fh:
            head = fh.readline() if header else ""
            if header:
                for f in fhs:
                    f.write(head)
            block, n = io.StringIO(), 0
            i = 0
            for line in fh:
                block.write(line)
                n += 1
                if n == 50_000:
                    fhs[i % parts].write(block.getvalue())
                    block, n, i = io.StringIO(), 0, i + 1
            if n:
                fhs[i % parts].write(block.getvalue())
    finally:
        for f in fhs:
            f.close()
    return [str(n) for n in names]


def default_workers() -> int:
    return max(1, min(os.cpu_count() or 1, 8))
