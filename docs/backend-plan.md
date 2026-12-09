# Backend plan (draft)

**Owner:** Alice. **Status:** draft. It follows [data-contract.md](data-contract.md) v0.1 and the PROSIT 3 brief (`Prosit 3.docx`).

## Approach
Build from the inside out. First build the parts that do not depend on AWS: message validation, status rules and the database schema. Then connect them to AWS one service at a time. Each stage should be testable on a laptop before it is deployed.

**Language:** Python 3.12. It is a Lambda runtime, and the ML code uses Python too, so both can share code.

## What the brief asks the backend for

| Brief requirement (week) | Where it is covered |
|---|---|
| Choose **and justify** IoT platform, data pipeline and database (W1) | Decision record, stage 0 |
| Ingestion of "thousands of readings per minute" (W1) | Stage 3, load test in stage 11 |
| Offline-resilient architecture (W1) | Gateway buffering (simulator) + stage 3 accepts late `buffered` readings in order |
| Device authentication and encryption (W1) | Stage 3: one X.509 certificate per simulated sensor, TLS on MQTT, least-privilege IoT policy |
| Citizen app to report issues and view data (W1) | Stages 4 and 7 |
| Real-time inference, model versioning, monitoring and retraining (W2) | Stage 8 |
| Anomaly detection and predictive maintenance (W2) | Stage 8: faulty or drifting sensors |
| NLP to sort citizen complaints (W2) | Stage 8: report categorisation |
| Automated waste collection scheduling (W3) | Stage 7: collector route in fill-time order |
| Emergency response coordination (W3) | Stage 6: NADMO copy and acknowledgement |
| Explainable AI, accountable decisions (W3) | `topFactors` on every suggestion, human approval, audit log (stage 6) |
| Open data portal (W4) | Stage 9 |
| Citizen input into AI decisions (W4) | Stage 9: citizens rate alerts and reports |
| SDG 11 impact dashboard (W4) | Stage 9: metrics endpoint |
| 99.5% sensor uptime, scale to 100,000+ devices (success metrics) | Stage 11: uptime metric, alarms, load test |

Traffic, energy and water stay future work (see the README): they need Police, ECG and Ghana Water data. The schema keeps `type` open so they can be added.

## Stages

| # | Stage | Depends on | Needs a decision? |
|---|---|---|---|
| 0 | 🟡 **Decision record** (`docs/decisions.md`, drafted): IoT platform, pipeline, database, edge, radio, each with the reason and what we rejected. The brief marks this "must choose and justify" | — | **Yes (Alice)**: Kinesis or IoT Core rule → Lambda; TimescaleDB on existing RDS or a new instance |
| 1 | ✅ **Core package** (`backend/sca_core`): message models, MQTT topic parsing, status and health rules, reading → DB row, duplicate and gap detection by `seq` | — | No |
| 2 | ✅ **Database schema** (`backend/db/schema.sql`) plus a local Postgres + TimescaleDB in Docker, seed data for both zones. Also tables for predictions, suggestions, audit, alerts, reports | 1 | No (where it is hosted is stage 0) |
| 3 | 🟡 **Ingest**: IoT Core rule → (Kinesis →) Lambda → `readings`, batched writes; bad messages to a dead-letter queue. Per-device certificates and IoT policy | 1, 2, 0 | Pipeline choice (stage 0) |
| 4 | ✅ **Read API** (FastAPI on Lambda behind API Gateway): `/zones`, `/sensors`, `/readings/latest`, `/readings`, `/rain` | 2 | No |
| 5 | 🟡 **Auth**: Cognito groups `ama`, `nadmo`, `collector`, `admin` and `custom:zone`; role and zone filtering in the API; `X-Device-Id` for citizens | 4 | No |
| 6 | ✅ **Workflow API**: suggestions, `open`/`approve`/`reject`, two-officer approval, audit log that cannot be edited, alerts, NADMO acknowledgement | 4, 5 | No |
| 7 | ✅ **Field API**: collector route (bins ordered by predicted full time), bin emptied, citizen reports | 5, 8 | No |
| 8 | 🟡 **ML serving** (with Clifford): scheduled job every 15 min runs the flood, bin and air models, stores results with `modelVersion`, creates suggestions above threshold. Sensor anomaly flags. Report categorisation. Model registry and monitoring | 2, ML models | Thresholds; orchestration tool (Step Functions + EventBridge vs MLflow/Airflow) with Clifford |
| 9 | ✅ **Public and community API**: open data portal (hourly zone averages, no device IDs, CC-BY), citizen feedback on alerts, SDG 11 metrics | 4, 6 | Licence and what counts as non-sensitive (Isaac) |
| 10 | ✅ **SMS**: send approved alerts to test numbers only | 6 | SMS provider (D10: SNS for the pilot) |
| 11 | ✅ **Infrastructure as code** (AWS SAM), CI running tests, CloudWatch alarms, uptime metric, load test at the simulator's maximum rate | 3, 4 | Tool choice (D9: SAM) |

## Status (9 Dec 2026)
✅ built and tested locally · 🟡 code done, AWS part waiting on a decision · blank = not started

| Stage | What is left |
|---|---|
| 3 Ingest | Both pipelines are in `template.yaml` (`IngestPipeline=direct` or `kinesis`), with the IoT rule, a dead-letter queue and a least-privilege gateway policy. `scripts/provision_gateways.py` makes one certificate per gateway. Left: deploy it (DEPLOY.md) |
| 5 Auth | User pool, the four groups and the app client are in `template.yaml`. Left: deploy, then create the first admin (DEPLOY.md step 4) |
| 8 ML serving | Placeholder rules (same as the dashboard mock) create suggestions; model outputs are stored and used when fresh; sensor fault checks (stuck, spike, disagrees, battery forecast); keyword triage of citizen reports. Left: Clifford's models, an orchestration choice |
| 10 SMS | Built (`sca_core/sms.py`): approved alerts go to the team's test phones through Amazon SNS (or only to the log), with retries from the tick and counts in `delivery`. Left: verify the test phones in the SNS sandbox; a Ghanaian aggregator with a registered sender ID for a real launch (D10) |
| 11 Infra | `template.yaml` (SAM) with 10 CloudWatch alarms, including sensor uptime against 99.5% (the tick publishes it). CI also lints the template and builds the zip. Left: the first deploy, which needs the database URL and AWS access (DEPLOY.md) |

Changes the code proposes to the contract are listed in [contract-proposals.md](contract-proposals.md) for team review.
Stage 0 is drafted in [decisions.md](decisions.md), with a recommendation for each choice, for Alice to confirm.

## Testing
- Stage 1 is pure Python, tested with `pytest`.
- Stages 2–9 run against a local TimescaleDB in Docker.
- The simulator and the frontend both test against the data contract, so a contract change shows up as a failing test.

## Out of scope for now
WebSockets (polling every 60 s first), real devices, Twi and Ga templates, traffic/energy/water.
