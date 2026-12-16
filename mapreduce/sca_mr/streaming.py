"""Hadoop Streaming entry point: the same jobs, reading stdin and writing stdout.

Hadoop Streaming runs any program as mapper, combiner and reducer. It pipes
input lines to the mapper's stdin, sorts the mapper's ``key<TAB>value`` output
by key, and pipes each reducer's partition to its stdin. So on a cluster
(Hadoop, or Amazon EMR) a job runs like this:

    hadoop jar hadoop-streaming.jar \\
        -files registry.json,sca_mr.zip \\
        -cmdenv SCA_REGISTRY=registry.json -cmdenv PYTHONPATH=sca_mr.zip \\
        -input  s3://bucket/readings/  -output s3://bucket/out/sensor_day \\
        -mapper  "python3 -m sca_mr.streaming sensor_day map" \\
        -reducer "python3 -m sca_mr.streaming sensor_day reduce"

and the same thing can be checked on one machine with a shell pipeline, which is
exactly what Hadoop does between the phases:

    zcat readings.csv.gz | python3 -m sca_mr.streaming sensor_day map \\
        | sort | python3 -m sca_mr.streaming sensor_day reduce
"""
from __future__ import annotations

import sys
from itertools import groupby

from .engine import decode, encode
from .jobs import JOBS


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or argv[0] not in JOBS or argv[1] not in ("map", "combine", "reduce"):
        print(f"usage: python -m sca_mr.streaming {{{','.join(JOBS)}}} {{map,combine,reduce}}", file=sys.stderr)
        return 2
    job, phase = JOBS[argv[0]], argv[1]
    out = sys.stdout
    if phase == "map":
        for line in sys.stdin:
            for k, v in job.mapper(line):
                out.write(encode(k, v) + "\n")
        return 0
    fn = job.reducer if phase == "reduce" else (job.combiner or (lambda k, vs: ((k, v) for v in vs)))
    pairs = (decode(line) for line in sys.stdin if line.strip())
    for key, group in groupby(pairs, key=lambda kv: kv[0]):
        for k, v in fn(key, [v for _, v in group]):
            out.write(encode(k, v) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
