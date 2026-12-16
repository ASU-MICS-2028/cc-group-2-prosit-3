# MapReduce batch analytics (`sca-mr`)

The platform has two ways of processing sensor data:

| Layer | What it does | Latency | Where |
|---|---|---|---|
| **Speed layer** | Each reading flows MQTT → ingest → PostgreSQL → ML worker every 15 minutes, for live alerts | Seconds to minutes | `backend/`, `ml/` |
| **Batch layer** (this folder) | MapReduce jobs read the **whole archive** of readings and compute daily and yearly indicators for planning and open data | Minutes, run nightly | `mapreduce/` |

This is the *Lambda architecture* pattern. The live database answers "what is happening now?". The batch layer answers "what happened over four years, per zone and per drain?", a question that would mean scanning millions of rows on the live database.

## The jobs
Three jobs, chained like a Hadoop workflow. Each job is just a mapper, an optional combiner and a reducer ([sca_mr/jobs](sca_mr/jobs)).

```
readings archive (CSV, 2.6 million rows)
        │
  ┌─────▼─────────────────────────────────────────────────────────────┐
  │ Job 1  sensor_day      key: sensor | day                          │
  │  map:     parse a reading, look up the sensor, emit (sensor, day) │
  │           (a reading near midnight is also sent to the next day)  │
  │  reduce:  sort the day's readings by time (secondary sort), hold  │
  │           each value until the next reading (max 45 min), and     │
  │           compute minutes above watch/danger, time-weighted mean, │
  │           rain in mm, longest gap, coverage (uptime)              │
  └─────┬─────────────────────────────────────────────────────────────┘
        │ 35,064 sensor-days
  ┌─────▼──────────────────────────┐   ┌──────────────────────────────────┐
  │ Job 2  zone_daily              │   │ Job 3  hotspots                  │
  │  key: zone | day               │   │  key: year | sensor              │
  │  combiner adds partial sums    │   │  combiner adds partial sums      │
  │  reduce: PM2.5 mean, WHO 24 h, │   │  reduce: hours at watch/danger,  │
  │  bin-full share, flood         │   │  danger days, worst reading      │
  │  drain-hours, rain, uptime     │   │  → planning: which drains and    │
  │  → SDG 11 open data            │   │    bins need investment          │
  └────────────────────────────────┘   └──────────────────────────────────┘
```

| Job | Input | Output | Used for |
|---|---|---|---|
| `sensor_day` | raw readings | one row per sensor per day | input to the other jobs; sensor uptime against the 99.5% target |
| `zone_daily` | `sensor_day` | one row per zone per day | SDG 11.6.1 and 11.6.2 indicators, the open data API `GET /api/v1/open/daily` |
| `hotspots` | `sensor_day` | one row per sensor per year | ranking drains and bins for desilting, bigger skips or extra pick-ups |

**Why a reducer is needed, not just an average.** Gateways report *by exception*: a reading is sent only when the value changes, plus a heartbeat every 30 minutes. Readings buffered during an internet outage arrive late and out of order. A plain average of readings would be biased towards busy periods. So `sensor_day` sorts each sensor-day by time and weights every value by how long it held, for at most 45 minutes (the same staleness rule as the ML data grid).

## How the engine works
[`sca_mr/engine.py`](sca_mr/engine.py) follows Hadoop's execution model step by step. It uses only the Python standard library.

1. **Split.** Every input file is one input split. Gzip files cannot be split, exactly as in Hadoop, so `sca-mr split` cuts a big file into N splits (the role of HDFS blocks).
2. **Map.** One map task per split, in parallel worker processes. Each task runs the mapper over its split, then the **combiner** on its own output, then **partitions** each key to one of R reducers with a stable hash (CRC32), and writes one **sorted spill file** per reducer.
3. **Shuffle and sort.** Reduce task *r* k-way merges spill file *r* from every map task, so it sees each key's values together, keys in order.
4. **Reduce.** One reduce task per partition, in parallel. Output files are `part-r-00000`, `part-r-00001`, ... with `key<TAB>value` lines, plus `_SUCCESS` and `_COUNTERS.json` (job counters).

The same job functions also run on:
- **Hadoop Streaming / Amazon EMR**, through [`sca_mr/streaming.py`](sca_mr/streaming.py), which reads stdin and writes stdout;
- **Apache Spark**, through [`sca_mr/spark.py`](sca_mr/spark.py) (`--engine spark`), with the combiner running per partition.

## Results on the four-year archive
Input: `sca-sim backfill --days 1461 --end 2026-12-05 --seed 7`, which gives **2,630,292 readings** from 24 sensors (5 December 2022 to 4 December 2026). Run on 2 CPU cores with 8 splits and 4 reducers:

| Job | Map tasks | Reduce tasks | Input records | Map output | After combiner | Output | Seconds |
|---|---|---|---|---|---|---|---|
| sensor_day | 8 | 4 | 2,630,300 | 2,705,962 | 2,705,962 | 35,064 | 12.1 |
| zone_daily | 4 | 4 | 35,064 | 35,064 | 8,766 | 2,922 | 0.2 |
| hotspots | 4 | 4 | 35,064 | 32,142 | 440 | 110 | 0.1 |

The whole pipeline, including splitting the input, takes **about 15 seconds**. The combiners cut the records sent to the shuffle by **75%** (`zone_daily`) and **99%** (`hotspots`).

**Scaling.** `sensor_day` on 8 splits: **23.3 s with 1 worker, 11.7 s with 2 workers** (2.0 times faster on 2 cores). The map and reduce phases both scale, because the work is spread by split and by partition.

**The same answer on Spark.** Running `sensor_day` with `--engine spark` (Spark local mode) gives exactly the same 35,064 records as our engine.

### Checked against the simulator's ground truth (2025)
The simulator also writes the *true* state of the city (`truth.csv.gz`), so the batch results can be checked:

| Indicator, 2025 | Zone | MapReduce (from sensor readings) | Ground truth | Note |
|---|---|---|---|---|
| Mean PM2.5 (µg/m³) | East Legon | 29.2 | 29.0 | within 1% |
| | Makola | 55.1 | 54.9 | within 1% |
| Share of bin-time over 90% full | East Legon | 0.332 | 0.333 | within 0.3% |
| | Makola | 0.530 | 0.529 | within 0.2% |
| Drain-hours at flood level | East Legon | 9.1 | 5.2 | higher: sensor noise around 80% and the 45-minute hold |
| | Makola | 25.9 | 23.0 | 13% higher, same reason |
| Rain (mm) | East Legon | 1,526 | 1,364 | 12% higher: a rain rate is held up to 45 minutes |
| | Makola | 1,447 | 1,263 | 15% higher, same reason |

PM2.5 and bin figures match the truth closely. Flood hours and rain read somewhat high, because a reading is held until the next one. A real rain gauge reports a cumulative tip count, which would remove this error; that is listed as next work.

### What the archive shows (simulated data)
- Makola's bins are over 90% full about **53%** of the time, against **33%** in East Legon. Three Makola bins (fish and meat section, Okaishie lorry stop, market square north) top the hotspot list every year. Evidence for a second daily pick-up or bigger skips.
- The drains most often at flood level are **Okaishie main drain**, **Kojo Thompson Road drain** and the **Odaw side channel**, all in Makola. Evidence for desilting before the major rainy season.
- Daily PM2.5 is above the WHO 24-hour guideline (15 µg/m³) on every day in both zones, consistent with published studies of Accra air.
- Sensor uptime is **99.5% to 99.7%** per zone-year, around the 99.5% target.

Run `sca-mr pipeline` to get the full tables: `report.md`, `zone_daily.csv`, `zone_yearly.csv` and `hotspots_top.csv`.

## Run it
```bash
pip install -e "mapreduce[dev]"            # no dependencies beyond the standard library

# 1. the four-year archive (about 8 minutes), or export the live database (step 1b)
sca-sim backfill --days 1461 --end 2026-12-05 --out data/history.csv.gz --truth data/truth.csv.gz
# 1b. sca-mr export --out data/readings.csv.gz        (needs DATABASE_URL)

# 2. all three jobs and the report
sca-mr pipeline --input data/history.csv.gz --out data/mr-out --splits 8 --workers 2 --reducers 4

# 3. publish the daily indicators to the open data API
sca-mr load-db data/mr-out                            # then GET /api/v1/open/daily?format=csv
```

With Docker, `make batch` does steps 1b, 2 and 3 inside the ML image.

One job at a time, or on Spark:
```bash
sca-mr run sensor_day --input "data/mr-out/splits/*.csv.gz" --out out/sensor_day --workers 2 --reducers 4
sca-mr run zone_daily --input out/sensor_day --out out/zone_daily
pip install pyspark && sca-mr run sensor_day --engine spark --input "data/mr-out/splits/*.csv.gz" --out out/spark
```

### On a Hadoop cluster or Amazon EMR
The jobs run unchanged under Hadoop Streaming. Ship the code and the sensor registry with `-files`:

```bash
cd mapreduce && zip -r sca_mr.zip sca_mr && cp ../shared/registry.json .
aws s3 cp sca_mr.zip s3://BUCKET/code/ && aws s3 cp registry.json s3://BUCKET/code/

hadoop jar /usr/lib/hadoop/hadoop-streaming.jar \
  -files s3://BUCKET/code/sca_mr.zip,s3://BUCKET/code/registry.json \
  -cmdenv PYTHONPATH=sca_mr.zip -cmdenv SCA_REGISTRY=registry.json \
  -D mapreduce.job.reduces=4 \
  -input s3://BUCKET/readings/ -output s3://BUCKET/out/sensor_day \
  -mapper  "python3 -m sca_mr.streaming sensor_day map" \
  -reducer "python3 -m sca_mr.streaming sensor_day reduce"
```

Then run `zone_daily` and `hotspots` with `-input s3://BUCKET/out/sensor_day` and `-combiner "python3 -m sca_mr.streaming zone_daily combine"`. On EMR each command is added as a step (`aws emr add-steps`). The readings would come from a nightly `sca-mr export` (or an RDS export to S3).

The streaming path is tested without a cluster by the same pipe Hadoop uses between phases:
```bash
zcat data/history.csv.gz | python3 -m sca_mr.streaming sensor_day map | sort | python3 -m sca_mr.streaming sensor_day reduce
```

## Tests
```bash
cd mapreduce && pytest -q
```
The tests check that:
- the result is the same with 1 or many workers, splits and reducers;
- the combiner changes the amount of data shuffled but not the answer;
- the time-weighting and the midnight carry-in are right on hand-made days;
- `zone_daily` agrees with an independent pandas calculation;
- the Hadoop Streaming pipeline (`map | sort | reduce`) gives the same output as the engine.

## Limits and next steps
- Our engine runs on one machine (parallel processes). The same jobs are ready for EMR, but we have not run an EMR cluster, to stay within the AWS free plan.
- Flood-hours and rain read high because values are held until the next reading. Next: cumulative rain gauges, and a shorter hold for drains during storm mode.
- The batch layer is run on demand (`make batch`). Next: a nightly schedule (EventBridge or cron) after an export to S3.
