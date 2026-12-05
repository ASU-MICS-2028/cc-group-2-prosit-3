# backend/

API, ingest pipeline and scheduled jobs for SmartCity Accra. Owner: Alice.
Plan and status: [docs/backend-plan.md](../docs/backend-plan.md). Message and API shapes: [docs/data-contract.md](../docs/data-contract.md).
Changes this code proposes to the contract: [docs/contract-proposals.md](../docs/contract-proposals.md).

> All sensor data is simulated. The demo accounts and numbers are fake.

## Layout

| Folder | What it is | Runs as |
|---|---|---|
| `sca_core/` | Rules and logic with no AWS code: message checks, status and health, access rules, approval workflow, suggestion engine, route planning, storage | imported by the others |
| `sca_ingest/` | Sensor messages in: IoT Core rule → Lambda, or IoT Core → Kinesis → Lambda | Lambda |
| `sca_api/` | REST API (FastAPI), contract §6 | Lambda behind API Gateway (via Mangum) |
| `sca_jobs/` | Every-5-minutes tick (escalate, suggest) and the entry point for model outputs | Lambda on an EventBridge schedule |
| `db/` | `schema.sql` (TimescaleDB, also runs on plain PostgreSQL) and `seed.sql` (zones, sensors, demo staff) | |
| `scripts/load_demo.py` | Loads a simulated storm day through the real ingest code | by hand |
| `tests/` | 180+ tests; they start their own throwaway PostgreSQL | `uv run pytest` |

## Run it locally

Needs [uv](https://docs.astral.sh/uv/) and PostgreSQL 15+ (`brew install postgresql@16`), or Docker.

```bash
cd backend
uv sync

# 1. A database. Either Docker (TimescaleDB, schema loaded automatically):
docker compose up -d
export DATABASE_URL=postgresql://sca:sca@localhost:5433/sca
#    ...or an existing PostgreSQL:
#    createdb sca && psql sca -f db/schema.sql -f db/seed.sql
#    export DATABASE_URL=postgresql://localhost/sca

# 2. Demo data for today up to now, then one scheduled tick to create suggestions
uv run python scripts/load_demo.py $DATABASE_URL
uv run python -c "import os, psycopg; from datetime import datetime, UTC; from sca_jobs.handler import tick; \
  print(tick(psycopg.connect(os.environ['DATABASE_URL']), datetime.now(UTC)))"

# 3. The API, with dev logins
AUTH_MODE=dev uv run uvicorn sca_api.app:create_app --factory --port 8000
```

Then open http://localhost:8000/api/v1/docs for every endpoint, with a "Try it out" button.

**Logging in locally.** With `AUTH_MODE=dev`, send `Authorization: Bearer dev:<userId>` using a demo account:

| User | Role | Zone |
|---|---|---|
| `U-01`, `U-02` | AMA officer | all |
| `U-03` | NADMO | all |
| `U-05` | Collector | Makola |
| `U-07` | Collector | East Legon |
| `U-08` | Collector (suspended: always refused) | East Legon |
| `U-09` | Admin | all |

Citizens send `X-Device-Id: <any 8–128 letters, digits or dashes>` instead. Open data (`/api/v1/open/...`) needs nothing.

```bash
curl -H "Authorization: Bearer dev:U-01" "localhost:8000/api/v1/sensors?zone=makola&type=drain"
curl -H "X-Device-Id: my-test-phone-01" "localhost:8000/api/v1/zones/makola/flood-risk"
curl "localhost:8000/api/v1/open/hourly?zone=makola&type=rain&format=csv"
```

Dev logins refuse to start inside Lambda. In AWS, `AUTH_MODE=cognito` checks Cognito ID tokens.

## Tests and checks

```bash
uv run pytest            # starts a temporary PostgreSQL from your local install
uv run ruff check . && uv run ruff format --check .
```

**Ingest speed.** `scripts/bench_ingest.py` measures it. On a laptop with local PostgreSQL: about 23,000 readings a
second on one connection, in batches of 500 (5 Dec 2026). The brief asks for thousands a minute. In AWS each insert
also pays the network delay to RDS, so expect less; batching inserts with psycopg's pipeline mode is the next step if needed.

To run the tests against another server (for example the Docker TimescaleDB), set a superuser URL:
`SCA_TEST_ADMIN_URL=postgresql://sca:sca@localhost:5433/postgres uv run pytest`.
GitHub Actions runs all of this, plus a TimescaleDB smoke test ([.github/workflows/backend.yml](../.github/workflows/backend.yml)).

## Packaging for AWS Lambda

```bash
scripts/build_lambda.sh   # -> dist/lambda.zip (Python 3.12, arm64, about 13 MB)
```
One zip holds every handler; each Lambda function points at a different one (listed at the top of the script).

## Settings (environment variables)

| Variable | Used by | Meaning |
|---|---|---|
| `DATABASE_URL` | all | PostgreSQL connection URL |
| `AUTH_MODE` | API | `cognito` (default) or `dev` (local only) |
| `COGNITO_REGION`, `COGNITO_USER_POOL_ID`, `COGNITO_CLIENT_ID` | API | the user pool that signs ID tokens |
| `DEVICE_ID_PEPPER` | API | secret mixed into citizen device IDs before hashing. **Required** outside dev mode: 32+ random characters (the API refuses to start otherwise). Changing it later unlinks citizens from their old reports |
| `CORS_ORIGINS` | API | comma-separated dashboard/app origins (default `http://localhost:5173`) |
| `DLQ_URL` | ingest | SQS queue for messages that fail validation (optional) |

## How the pieces fit

```
sensor message ─► sca_ingest ─► sca_core.store.ingest_batch ─► readings, sensor_state
                                  (validate, drop repeats, count lost messages)

every 5 min ─► sca_jobs.tick ─► expire_due (unopened act-now → escalated to NADMO)
                             └► engine.evaluate (latest readings + fresh model outputs → suggestions)

ML jobs ─► sca_jobs.predictions_handler ─► flood_risk, bin_forecasts, air_forecasts

officer ─► sca_api /suggestions/{id}/actions ─► workflow.apply ─► alerts + audit
```

Rules worth knowing:
- **Every response is filtered by role and zone in the backend** (`sca_core/access.py`). A Makola collector asking for East Legon gets `403`.
- **Offline or in-maintenance sensors never trigger a suggestion.**
- **The audit table cannot be changed**: a database trigger blocks `UPDATE`, `DELETE` and `TRUNCATE`.
- **Citizen device IDs are never stored**, only a peppered SHA-256 hash.
- **Thresholds** live in `sca_core/rules.py` and must match `frontend/src/lib/status.ts`.
