# Architecture decisions (DRAFT)

**Status:** draft for Alice to confirm or change. The brief (week 1) says we must **choose and justify** the IoT platform, sensor communication, edge computing, data pipeline and database. Each section gives the options, a recommendation and the reason, based on what is already built.
**Nothing here is final** until it says "Decided".

Prices change: check the AWS pricing pages before quoting numbers in the report.

---

## D1. IoT platform: AWS IoT Core

**Status:** Recommended. Matches the README and the data contract.

| Option | For | Against |
|---|---|---|
| **AWS IoT Core** | MQTT with per-device X.509 certificates; rules route messages to Lambda, Kinesis or SQS with no servers; our team already uses AWS | Ties us to AWS |
| Azure IoT Hub | Similar features | A second cloud to learn and pay for |
| Google Cloud IoT Core | — | **Google retired it in 2023.** Not an option |

**Why:** it gives device identity (one certificate per gateway, later per sensor), TLS encryption and routing to the rest of the pipeline. That covers the brief's "device authentication and data encryption".

## D2. Sensor communication: LoRaWAN from sensor to gateway, then cellular or fibre to the cloud

**Status:** Recommended. Simulated, as in the README.

| Option | For | Against |
|---|---|---|
| **LoRaWAN** | Several km of range on very little power: battery sensors in drains and bins last for years. Unlicensed band. Works where cellular coverage is weak | Low data rate (fine for a number every few minutes); needs gateways |
| NB-IoT | Uses the MTN/Telecel networks: no gateways to install | A SIM and a data plan per sensor; depends on operator support for NB-IoT in Accra |
| WiFi | Cheap modules | Short range and power hungry: not for a drain sensor |
| Bluetooth mesh | Low power | Short range; mesh is fragile across a market |

**Why:** the sensors send small readings rarely, run on batteries and sit in drains and bins, where LoRaWAN is the usual fit. Only the gateway needs an internet link. The National Communications Authority (NCA) regulates the radio band; Isaac to check the requirements for a real deployment.

## D3. Edge computing: Raspberry Pi gateway per zone

**Status:** Recommended. Built as `simulator/sca_sim/gateway.py`.

| Option | For | Against |
|---|---|---|
| **Raspberry Pi** (with a LoRa concentrator board) | Cheap, low power, runs Python, easy to replace locally | Limited compute |
| NVIDIA Jetson | Runs vision models (traffic cameras) | Costly and power hungry: not needed for drains, bins and air |
| Cloud-only (no edge logic) | Simpler | Nothing works when the uplink drops |

**Why:** the edge jobs here are small: storm mode, sanity checks, **store and forward for 24 h** and a **local alarm** when the cloud is unreachable. A Pi does all of it. A Jetson becomes worth it only if traffic cameras are added (future work).

## D4. Data pipeline: IoT Core rule → Lambda (now); Kinesis when the load needs it

**Status:** Needs Alice's decision (contract §8, question 1). Both are already built: `sca_ingest.handler.iot_rule_handler` and `kinesis_handler`. Switching is configuration, not code.

| Option | For | Against |
|---|---|---|
| **IoT rule → Lambda** | Costs nothing when idle; simplest; one Lambda call per message | One database write per message; under very high load, many Lambdas each open a connection |
| IoT rule → **Kinesis** → Lambda | Batches messages (fewer, bigger writes); replays data after a bug; standard for "thousands of readings per minute" | A provisioned shard is charged every hour, even when idle (on-demand mode costs more per GB); one more service |
| Kafka (MSK) | Very high throughput | Far too big and costly for a pilot |
| SQS → Lambda | Batches, cheap, no idle cost | No replay; less standard for streaming data |

**Recommendation:** start with **IoT rule → Lambda** for the pilot (24 sensors, about 2,000 readings an hour in a storm). Document Kinesis as the **scale-up path**, with the trigger: when the ingest Lambda runs more than about 50 at once, or the brief's 100,000-device target is in reach.
**Evidence:** the ingest code stores about 23,000 readings a second on one connection (laptop, `scripts/bench_ingest.py`). The database is not the limit at pilot scale.

## D5. Database: TimescaleDB (PostgreSQL)

**Status:** Recommended. The type of database is settled in code; *where* it runs is open (contract §8, question 2).

| Option | For | Against |
|---|---|---|
| **TimescaleDB** | It is PostgreSQL: one database for readings **and** users, suggestions, audit and reports, with joins and transactions (the approval workflow needs these); time partitioning and fast time grouping | **Amazon RDS did not offer the TimescaleDB extension** (true in 2025; check the current RDS extension list). If still so, we need Timescale Cloud, an EC2 instance, or plain PostgreSQL on RDS |
| InfluxDB | Built for time series | A second database for everything that is not a reading; no transactions for the workflow |
| DynamoDB | Serverless, no idle cost | Time-range queries and averages are awkward; no joins |

**Where to run it** (Alice to choose):
1. **Plain PostgreSQL on our existing RDS.** The schema already runs without TimescaleDB (all local tests do). Lowest effort and cost. At pilot scale (thousands of rows an hour) PostgreSQL with the `(sensor_id, ts)` index is fine. Add TimescaleDB later if needed.
2. **Timescale Cloud** (managed TimescaleDB on AWS). Real hypertables. Another account and bill.
3. **TimescaleDB on an EC2 instance.** Full control; we run backups and patches ourselves.

**Recommendation:** option 1 for the build and demo. Say in the report that the design is TimescaleDB-ready: the schema turns on hypertables when the extension is present, and CI tests that on TimescaleDB.

## D6. Compute and API: Lambda + API Gateway (HTTP API)

**Status:** Recommended. Built: FastAPI behind Mangum, one zip (`scripts/build_lambda.sh`).

**Why:** no servers to run, no cost when idle, scales with load. Connections: use **RDS Proxy** if the Lambdas open too many database connections at peak.

## D7. Login: Amazon Cognito for staff; no accounts for citizens

**Status:** Recommended, as in the contract. Built and tested with a locally made signing key.

**Why:** managed passwords, MFA for officers and admins, email invites. Citizens use a random device ID (only a hash is stored), so the citizen app collects no personal data (Act 843).

## D8. ML pipeline orchestration and model versions (week 2)

**Status:** Needs Clifford and Alice.

| Option | For | Against |
|---|---|---|
| **EventBridge schedule + Lambda** (or Step Functions for multi-step training) | Same tools as the rest; no idle cost; model files in S3 named by `modelVersion` | Less ML tooling (no experiment tracking) |
| SageMaker Pipelines + Model Registry | Proper versioning, monitoring, endpoints | Cost and learning time |
| Airflow (MWAA) / Kubeflow | Industry standard | Heavy and costly for three small models |
| MLflow (self-hosted) for tracking | Free; good experiment history | One more thing to host |

**Recommendation:** EventBridge + Lambda for scheduled inference (already wired through `sca_jobs`), model files in S3 by version. Track training runs with MLflow locally. Every stored prediction already records `modelVersion`, so model monitoring compares predictions with what happened.

## D9. Infrastructure as code

**Status:** Needs Alice.

| Option | For | Against |
|---|---|---|
| **AWS SAM** | Small YAML file; built for Lambda + API Gateway + EventBridge | AWS only |
| AWS CDK | Real code; better for large setups | More to learn |
| Terraform | Multi-cloud | Not needed here |

**Recommendation:** SAM: our stack is mostly Lambdas, and the zip is already built.
**Built:** `backend/template.yaml`, steps in `backend/DEPLOY.md`. The pipeline (D4) and the VPC are parameters, so those choices do not need a template change.

## D10. SMS provider (contract §8, question 4)

**Status:** Needs Alice and Isaac. Built with the recommendation; the provider is one setting (`SMS_PROVIDER`).

| Option | For | Against |
|---|---|---|
| **Amazon SNS** (direct SMS) | Already in our AWS account and IAM; no new contract; its sandbox only sends to verified numbers, which enforces "test numbers only" | Sender IDs and delivery to Ghanaian networks depend on SNS country support (check the SNS supported-countries page); costlier per message than local providers |
| Ghanaian aggregator (e.g. Hubtel, Arkesel, mNotify) | Local rates; registered sender ID such as "AMA-ALERT" that people trust; direct links to MTN, Telecel and AirtelTigo | Account and sender ID registration take time (contract §8 q4); another API key to keep secret |
| Twilio | Good API and delivery reports | Costly for Ghana; another account |

**Recommendation:** SNS for the pilot, sending only to the team's verified test phones. For a real launch, move to a
Ghanaian aggregator with a registered sender ID: it is one more `Sender` class in `sca_core/sms.py`.
Isaac: check what the NCA and the networks need for a public-alert sender ID.
