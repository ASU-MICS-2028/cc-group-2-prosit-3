# backend/

The ingest pipeline (MQTT → PostgreSQL) and, from Stage 3, the REST API.

```
sca_backend/
  migrations/      numbered SQL files, applied once each, in order (schema_migrations table)
  ingest/
    validate.py    checks every message against docs/data-contract.md (topic, registry, ranges, time)
    writer.py      one transaction per batch: COPY → INSERT … ON CONFLICT DO NOTHING, latest readings, health
    service.py     MQTT v5 client: persistent session, shared subscription, ack only after commit
  clock.py         "now" = simulator clock in the demo, wall clock otherwise
  db.py            connection pool, migrations, seeding from shared/registry.json
  cli.py           sca-backend init | ingest | load | api | stress-setup | metrics
```

## How a reading gets stored

```
broker ──► on_message (network thread: just queue it)
             │
             ▼
        writer thread: wait for up to 500 messages or 200 ms
             │ validate each one ── bad ──► rejected_messages ("dead-letter" table)
             ▼
        one transaction: COPY into a temp table → INSERT INTO readings … ON CONFLICT DO NOTHING
                         → update latest_readings, sensor health, gateway status, sim clock
             │ commit
             ▼
        acknowledge every message to the broker (only now)  ──► ingest_metrics (per minute)
```

| Property | How |
|---|---|
| No reading lost if ingest restarts | Persistent MQTT session + ack after commit: the broker re-delivers anything unacknowledged |
| No reading stored twice | Primary key `(sensor_id, ts)` + `ON CONFLICT DO NOTHING` |
| Fake or misrouted messages refused | Topic, payload and sensor registry must agree; ranges and timestamps checked |
| Scale out | Shared subscription `$share/ingest/...`: run more ingest copies, the broker splits the load |
| Database outage | Writer retries every 2 s and acknowledges nothing until it succeeds |

Measured locally (laptop-class machine, one ingest process): **5,000 readings per minute** for 2 minutes,
10,000 stored, 0 rejected, worst broker-to-database delay 235 ms (`make stress SENSORS=5000`).

## Run without Docker

```bash
pip install -e ".[dev]"
export DATABASE_URL=postgresql://sca:sca@localhost:5432/sca   # any PostgreSQL 14+
sca-backend init           # tables + zones/sensors
sca-backend ingest         # needs an MQTT broker on localhost:1883
pytest                     # database tests use TEST_DATABASE_URL (default .../sca_test)
```

## AWS mapping (for later)

| Local | AWS |
|---|---|
| Mosquitto | AWS IoT Core (gateways authenticate with X.509 certificates) |
| `$share/ingest/...` subscription | IoT rule `SELECT * FROM 'sca/v1/+/+/+/reading'` → Kinesis Data Stream |
| `IngestService` writer thread | Lambda function with a Kinesis trigger (batch size 500), same `write_batch` code |
| PostgreSQL container | Amazon RDS for PostgreSQL 16 |
