"""Run the same jobs on Apache Spark (for example Spark on Amazon EMR).

Spark is not needed for normal use. It is here to show that the jobs are not
tied to our engine: the mapper, combiner and reducer functions are passed to
Spark unchanged. The combiner runs inside each partition (``mapPartitions``),
which is Spark's equivalent of Hadoop's map-side combine.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .engine import Job, encode


def run(job: Job, inputs: list[str], out_dir: str, partitions: int = 4) -> int:
    from pyspark.sql import SparkSession  # optional dependency

    spark = (SparkSession.builder.master(f"local[{partitions}]").appName(f"sca-mr-{job.name}")
             .config("spark.ui.enabled", "false").getOrCreate())
    sc = spark.sparkContext
    sc.setLogLevel("ERROR")
    try:
        lines = sc.textFile(",".join(str(p) for p in inputs), minPartitions=partitions)

        def map_and_combine(it):
            buckets = defaultdict(list)
            for line in it:
                for k, v in job.mapper(line):
                    buckets[k].append(v)
            for k, vs in buckets.items():
                if job.combiner:
                    yield from job.combiner(k, vs)
                else:
                    for v in vs:
                        yield k, v

        result = (lines.mapPartitions(map_and_combine)
                  .groupByKey(numPartitions=partitions)
                  .flatMap(lambda kv: job.reducer(kv[0], list(kv[1])))
                  .map(lambda kv: encode(*kv))
                  .collect())
    finally:
        spark.stop()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "part-r-00000").write_text("".join(x + "\n" for x in sorted(result)))
    return len(result)
