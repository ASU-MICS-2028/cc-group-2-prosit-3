# backend/

The ingest pipeline (MQTT → PostgreSQL) and the REST API the dashboard and apps use.
Interactive API docs: **http://localhost:8000/docs** (after `make up`).

```
sca_backend/
  migrations/      numbered SQL files, applied once each, in order (schema_migrations table)
  ingest/
    validate.py    checks every message against docs/data-contract.md (topic, registry, ranges, time)
    writer.py      one transaction per batch: COPY → INSERT … ON CONFLICT DO NOTHING, latest readings, health
    service.py     MQTT v5 client: persistent session, shared subscription, ack only after commit
  api/
    app.py         FastAPI app, CORS, shared runtime (clock, SMS, MQTT commands)
    auth.py        logins (JWT locally, Cognito on AWS), role checks, citizen device hash
    routes_data.py zones, sensors + health, latest readings, time series, rain, flood risk, air forecast
    routes_workflow.py  suggestions, approve/reject, two-person rule, alerts, NADMO acknowledge, audit
    routes_field.py     collector route, "mark as emptied", citizen reports
    routes_admin.py     login, users (invite/suspend), sensor maintenance, clock, health
    routes_open.py      citizen zone status, open data portal (hourly, delayed 1 h, CSV)
  workflow.py      the approval state machine (suggested → in-review → sent / rejected / expired)
  rules.py         thresholds, status colours, sensor health, alert templates (en/tw/ga), SMS parts
  sms.py           simulated SMS by default; Arkesel or Amazon SNS to test numbers only (docs/sms-testing.md)
  uptime.py        sensor uptime against the 99.5% target (`sca-backend uptime`)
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

## Demo logins (local only)

Password for all: `demo1234`. Fake accounts with role names, matching the dashboard mock-up.

| Email | Role | Zone |
|---|---|---|
| ama1@demo.sca, ama2@demo.sca | AMA officer | all |
| nadmo1@demo.sca | NADMO | all |
| makola1@demo.sca, makola2@demo.sca | Waste collector | Makola |
| eastlegon1@demo.sca | Waste collector | East Legon |
| admin@demo.sca | System admin | all |

Citizens don't log in: send any `X-Device-Id` header (8+ characters) to `POST /api/v1/reports`.

## What the API enforces (not just the screens)

| Rule | Where |
|---|---|
| Collectors see only bins in their zone; NADMO only drains and rain | `common.scope` → 403 |
| Only AMA officers act on suggestions; opening one locks it for 5 minutes | `workflow.open_suggestion` → 409 |
| City-wide alerts need a second, different officer | `workflow.approve` |
| Rejections need a reason | `workflow.reject` → 400 |
| "Act now" not decided in 10 min → escalated to NADMO, not sent to the public | `workflow.expire_due` |
| Every action audited; the database refuses edits/deletes to the audit log | trigger in `002_workflow.sql` |
| Suspending a user locks them out at once, even with a valid token | `auth.current_user` |
| No phone numbers anywhere; citizen device IDs stored only as a keyed hash | `auth.device_hash` |
| Open data is zone-level, hourly, and one hour behind | `routes_open` |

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
| `sca-backend api` (FastAPI) | API Gateway + Lambda (Mangum adapter), or the same container on App Runner |
| Demo JWT logins | Amazon Cognito user pool; groups `ama`, `nadmo`, `collector`, `admin`; `custom:zone` |
| `SimulatedSms` / `ArkeselSms` | Same code in a "send-alert" Lambda; API key in AWS Secrets Manager |
