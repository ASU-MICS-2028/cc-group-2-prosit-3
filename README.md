<p align="center">
  <img src="docs/assets/banner.svg" alt="SmartCity Accra: clean drains, clean air, fewer floods" width="100%">
</p>

<p align="center">
  <a href="https://d1nuovat96cddz.cloudfront.net"><b>Live system</b></a> ·
  <a href="https://drive.google.com/file/d/1tj4RX6kCT946PdByWL6vV_PdDH00_yep/view"><b>Demo video</b></a> ·
  <a href="https://drive.google.com/file/d/1hFosyCNCqHVnMcMl2twNiP8AioaW5V-G/view"><b>Slides</b></a> ·
  <a href="#10-run-it"><b>Run it</b></a>
</p>

An AI, machine learning and IoT platform that gives Accra early flood warnings, smarter waste collection and air quality forecasts, running on AWS. **A person always approves before residents are alerted.**

> **All sensor data in this project is simulated.** No physical devices are used, and every message says so (`"simulated": true`). See [Built vs simulated](#12-built-vs-simulated).

<p align="center">
  <img src="docs/assets/demo.gif" alt="15-second tour: satellite map of Makola, a live 3D view of a drain, and the live simulation cutting Makola's internet" width="100%">
  <br><sub>Satellite map of Makola · live 3D view of a drain · cutting a gateway's internet in the live simulation</sub>
</p>

## At a glance

| | |
|---|---|
| **Live system** | **https://d1nuovat96cddz.cloudfront.net** (AWS: EC2 in its own VPC, behind CloudFront) |
| **Demo logins** | One click on the sign-in page, or `ama1@demo.sca`, `nadmo1@demo.sca`, `makola1@demo.sca`, `admin@demo.sca` with password `demo1234` |
| **Presentation** | [Slides (PDF)](https://drive.google.com/file/d/1hFosyCNCqHVnMcMl2twNiP8AioaW5V-G/view) · [PowerPoint](https://drive.google.com/file/d/108diqq86fyqMqKu1mt_vzwcNirFV-Joh/view) · [all files](https://drive.google.com/drive/folders/1AfjkArTL2rRWp-BjQngbM218P0EgZcZ2) |
| **Demo video** | [Walkthrough with voice-over, 2 min 52 s](https://drive.google.com/file/d/1tj4RX6kCT946PdByWL6vV_PdDH00_yep/view) |
| **Run it yourself** | `make up`, then open http://localhost:5173 ([Run it](#10-run-it)) |
| **Focus** | Flooding, waste and air quality in East Legon and Makola Market |
| **Scale** | 24 sensors, 2 edge gateways; 5,000 readings a minute tested with none lost; 2.6 million readings in the batch layer |
| **Tests** | `make test`: simulator, backend, ML and MapReduce suites |

ICS 534 Cloud Computing · PROSIT 3 · Ashesi University · Team **Storm Surfers**

## Contents
1. [The problem](#1-the-problem)
2. [What the platform does](#2-what-the-platform-does)
3. [Architecture](#3-architecture)
4. [Cloud deployment and VPC](#4-cloud-deployment-and-vpc)
5. [Batch analytics with MapReduce](#5-batch-analytics-with-mapreduce)
6. [Where each requirement is met](#6-where-each-requirement-is-met)
7. [Architecture decisions](#7-architecture-decisions)
8. [Results](#8-results)
9. [Screens](#9-screens)
10. [Run it](#10-run-it)
11. [Security, privacy and accounts](#11-security-privacy-and-accounts)
12. [Built vs simulated](#12-built-vs-simulated)
13. [Limits and future work](#13-limits-and-future-work)
14. [Repository layout and documents](#14-repository-layout-and-documents)
15. [Team](#15-team-storm-surfers)

## 1. The problem
Accra floods almost every rainy season. Waste blocks the drains, and burned waste pollutes the air. We chose these three linked problems out of the brief's six:

| Area | Why it matters | The link |
|---|---|---|
| **Flooding** | Drains overflow in heavy rain; the 3 June 2015 flood and fire killed about 154 people | Uncollected waste blocks drains → floods |
| **Waste** | Bins overflow, especially in markets; only about 70% of Accra's waste is collected | Burned waste → air pollution |
| **Air quality** | PM2.5 is several times the WHO guideline, worst in the Harmattan | |

**Pilot zones:** East Legon (residential) and Makola Market (dense commerce), the two communities named in the brief. Traffic, water and energy are future work, because they need data from the Police, Ghana Water and ECG. Problem statement and users: [docs/CLARIFY.md](docs/CLARIFY.md).

## 2. What the platform does

<p align="center">
  <img src="docs/assets/flow.svg" alt="How one reading becomes a warning: sensor, gateway, MQTT, ingest, PostgreSQL, ML and AI agents, officer approval, SMS" width="100%">
</p>

1. **Sensors measure** drain water level, bin fill, PM2.5 and rain.
2. **Gateways forward** readings over a LoRaWAN radio, and keep up to 24 hours of data when the internet is down.
3. **The pipeline stores** every reading (MQTT → ingest service → PostgreSQL) and rejects bad data.
4. **ML models predict** flood risk 2 hours ahead, when each bin will be full, and PM2.5 for the next 48 hours. They also spot faulty sensors and sort citizen reports.
5. **AI agents suggest actions** (a flood alert, a collection route, an air advisory) with reasons and confidence.
6. **A person decides.** An AMA officer approves each suggestion. City-wide alerts need two officers, and an unanswered flood alert goes to NADMO after 10 minutes.
7. **People are told** by SMS (works on basic phones) and in the apps, in English, Twi and Ga.
8. **Everyone can see the trends** on a public open data page with SDG 11 indicators.
9. **MapReduce batch jobs** process the whole archive of readings into daily indicators per zone and a ranking of the drains and bins most often in danger.

## 3. Architecture

```mermaid
flowchart TB
  subgraph Field["Field (simulated)"]
    S["24 sensors<br/>drain · bin · PM2.5 · rain"] -->|"LoRaWAN radio<br/>collisions, signal loss"| G["2 edge gateways<br/>validate · send changes only<br/>storm mode · 24 h offline store"]
  end
  G -->|"MQTT over TLS"| B["Message broker<br/>Mosquitto → AWS IoT Core"]
  B --> I["Ingest service<br/>validate · reject bad data · bulk write"]
  I --> D[("PostgreSQL<br/>readings · alerts · audit log<br/>→ Amazon RDS")]
  D --> M["ML worker, every 15 min<br/>flood · bins · air · faults · reports"]
  M --> A["AI agents<br/>flood · waste · air<br/>route planner · digital twin"]
  A --> D
  D --> P["API (FastAPI)<br/>roles · approval workflow · SMS · open data"]
  P --> W["Web app (Vue 3)<br/>served through CloudFront"]
  W --> U1["AMA and NADMO officers"]
  W --> U2["Collectors and citizens"]
  W --> U3["Public: open data"]
  P -->|"after approval"| SMS["SMS to residents"]
  D -.->|"nightly export"| MR["Batch layer: MapReduce<br/>sensor_day → zone_daily + hotspots<br/>→ Amazon EMR"]
  MR -.->|"daily SDG 11 indicators"| D
```

Two processing paths, the **Lambda architecture**: the speed layer handles every reading within seconds for live alerts; the batch layer (dashed) goes through years of readings for planning and open data without loading the live database.

| Part | Locally (Docker) | On AWS now | Next (designed, not yet switched on) |
|---|---|---|---|
| Device messages | Mosquitto | Mosquitto on EC2 | AWS IoT Core (X.509 certificate per gateway) |
| Database | PostgreSQL container | PostgreSQL on EC2 | Amazon RDS in the VPC's private subnets |
| Ingest, API, ML worker | containers | containers on EC2 | containers on EC2; ML worker as Lambda |
| Web app | Vite dev server | Caddy on EC2, behind CloudFront | S3 + CloudFront |
| Batch layer | `sca-mr` (parallel processes) | `sca-mr` on EC2 | Amazon EMR (Hadoop Streaming) from S3 |
| Staff logins | local accounts | local accounts | Amazon Cognito (MFA) |

Message formats, API endpoints and ML outputs: [docs/data-contract.md](docs/data-contract.md). Screens and the approval workflow: [docs/design-brief.md](docs/design-brief.md).

## 4. Cloud deployment and VPC
The platform runs in **AWS eu-west-1 (Ireland)** on one EC2 server with Docker Compose, inside the project's own **VPC**, behind **Amazon CloudFront** for HTTPS. The network is defined as code in [`infra/aws/vpc.yaml`](infra/aws/vpc.yaml) (CloudFormation), and [`infra/aws/move-to-vpc.sh`](infra/aws/move-to-vpc.sh) moved the running server into it, with a rollback option.

<p align="center"><img src="docs/diagrams/vpc.png" alt="The SmartCity Accra VPC: public and private subnets in two Availability Zones" width="85%"></p>

| Layer | Setting | Why |
|---|---|---|
| VPC | 10.20.0.0/16 across two Availability Zones | Isolated from the shared default VPC |
| Subnets | 2 public (app server), 2 private (database tier, no route to the internet) | The database can never be reached from the internet |
| Firewall (`web-sg`) | Port 80 **only from CloudFront's addresses** (AWS-managed prefix list) | Nobody can bypass CloudFront to reach the server |
| Firewall (`db-sg`) | Port 5432 only from `web-sg` | Ready for Amazon RDS |
| Network ACLs | A second, stateless layer per subnet | Defence in depth |
| Other | S3 gateway endpoint, Flow Logs of rejected traffic, IMDSv2 only, no NAT gateway | Security evidence; free-plan cost |

SSH is opened for one address only while a deploy runs, then closed. Details, scripts and costs: [docs/deploy-aws.md](docs/deploy-aws.md).

## 5. Batch analytics with MapReduce
[`mapreduce/`](mapreduce/README.md) is a MapReduce engine that follows Hadoop's model step by step: input splits, parallel map tasks, combiners, a stable hash partitioner, sorted spill files, shuffle and merge, parallel reducers and job counters. It runs three chained jobs:

<p align="center"><img src="docs/diagrams/mapreduce.png" alt="MapReduce batch layer: three chained jobs over the readings archive" width="100%"></p>

| Job | Output | Used for |
|---|---|---|
| `sensor_day` | per sensor per day: time-weighted mean, minutes above watch and danger, rain mm, coverage | sensor uptime against the 99.5% target |
| `zone_daily` | per zone per day: PM2.5 and the WHO 24 h check, bin-full share, flood drain-hours, rain, uptime | SDG 11.6.1 and 11.6.2, the public `GET /api/v1/open/daily` |
| `hotspots` | per sensor per year: hours at watch and danger level | which drains need desilting, which bins need bigger skips |

- **2,630,292 readings** (four simulated years) in **about 15 seconds** on 2 cores; 2 workers are **2.0 times faster** than 1.
- **Checked against ground truth:** PM2.5 and bin-full share within 1% of the simulator's true values.
- **Portable:** the same mapper and reducer functions run on **Apache Spark** (identical output, tested) and under **Hadoop Streaming on Amazon EMR**.
- **Live:** on the AWS server the jobs have processed both the live database and the four-year archive; the open data page offers the daily indicators as a CSV download.

## 6. Where each requirement is met
Each line of the PROSIT 3 brief we cover, and where to find the evidence. ✅ built · 🟡 partly or simulated · ⬜ not in scope.

<details open>
<summary><b>Week 1: IoT sensor network</b></summary>

| Requirement | Status | Evidence |
|---|---|---|
| Multi-sensor network with LoRaWAN | 🟡 simulated | `simulator/sca_sim/devices.py`, `radio.py` (collisions, signal loss) |
| Edge computing | ✅ | `simulator/sca_sim/gateway.py`: validation, send-on-change, storm mode |
| Ingest of thousands of readings a minute | ✅ | `backend/sca_backend/ingest/`; `make stress`: 5,000 a minute, none lost |
| Offline resilience | ✅ | Gateway store-and-forward; `make outage`: 40-minute outage, 192 messages replayed |
| Device authentication and encryption | ✅ | MQTT over TLS; IoT Core policy per gateway and zone (PR #14) |
| Community app to report issues and view data | ✅ | Citizen app (`#/citizen`) |
| Flood, waste and air sensors | 🟡 simulated | drain level, bin fill, PM2.5, rain (`shared/registry.json`) |
</details>

<details open>
<summary><b>Week 2: ML analytics</b></summary>

| Requirement | Status | Evidence |
|---|---|---|
| Air quality forecast 24 to 48 h ahead | ✅ | `ml/sca_ml/air.py` (quantile models) |
| Waste: predict bin fill and optimise routes | ✅ | `ml/sca_ml/bins.py`, `routing.py` (OR-Tools) |
| Flood prediction | ✅ | `ml/sca_ml/flood.py` (LightGBM, 2 h ahead) |
| NLP for citizen complaints | ✅ | `ml/sca_ml/reports_nlp.py` |
| Anomaly detection, predictive maintenance | ✅ | `ml/sca_ml/anomaly.py` (faulty sensors, battery) |
| Model versioning and A/B testing | ✅ | `ml/sca_ml/registry.py`: production and shadow model per task |
| Real-time inference | ✅ | `ml/sca_ml/worker.py`, every 15 minutes |
| Retraining pipeline | ✅ | `make train` |
| Big-data processing of the sensor archive | ✅ | `mapreduce/`: MapReduce, Hadoop Streaming, Spark |
</details>

<details open>
<summary><b>Week 3: AI optimisation</b></summary>

| Requirement | Status | Evidence |
|---|---|---|
| Multi-agent coordination | ✅ | `ml/sca_ml/coordinator.py`: flood, waste and air agents |
| Automated waste collection scheduling | ✅ | `ml/sca_ml/routing.py`; collector app shows the route |
| Emergency response coordination | ✅ | Flood alerts with escalation to NADMO (`backend/sca_backend/workflow.py`) |
| Digital twin | ✅ | `ml/sca_ml/twin.py`; `make twin` |
| Explainable AI | ✅ | Top reasons shown for every flood prediction (review screen) |
| Accountable decisions | ✅ | Human approval and an audit log nobody can edit |
</details>

<details open>
<summary><b>Week 4: integrated platform and impact</b></summary>

| Requirement | Status | Evidence |
|---|---|---|
| Dashboard for AMA officials | ✅ | `#/` AMA dashboard, `#/review/<id>` |
| Citizen app and participation | ✅ | `#/citizen`: reports, alerts, languages |
| Open data portal | ✅ | `#/open`: zone averages, daily archive, CSV downloads |
| SDG 11 impact dashboard | ✅ | `#/open` SDG 11 panel; `/api/v1/open/daily` |
| Sustainability and community ownership | ✅ | [docs/sustainability.md](docs/sustainability.md) |
| Ethics and privacy | ✅ | [docs/ethics.md](docs/ethics.md) (Act 843) |
| Secure cloud deployment | ✅ | Own VPC, CloudFront-only access (`infra/aws/vpc.yaml`) |
| Open source modules | ✅ | This public repository |
</details>

## 7. Architecture decisions
The brief asks us to choose and justify each of these.

| Decision | Our choice | Why |
|---|---|---|
| IoT platform | **AWS IoT Core** (Mosquitto locally) | Per-device certificates and policies; same MQTT protocol, so the code does not change |
| Sensor communication | **LoRaWAN** | Long range, low power, no mobile data; suits drains and bins across a zone |
| Edge computing | **Raspberry Pi gateway** (simulated) | Cheap and local; checks readings, stores 24 h offline, sends only changes |
| Data pipeline | **MQTT + our ingest service** (not Kinesis or Kafka) | Thousands of readings a minute fit one service; Kinesis bills even when idle |
| Database | **PostgreSQL with BRIN indexes** (not InfluxDB) | One database for readings and workflow; runs on Amazon RDS |
| Batch analytics | **MapReduce over the archive** (not SQL on the live database) | Years of data without loading the live system; the same jobs run on EMR |
| ML orchestration | **Scheduled worker** (not Airflow) | Five models every 15 minutes do not need a cluster |
| Model versioning | **Own registry with shadow models** (not MLflow) | Small and testable; gives the A/B comparison the brief asks for |
| Network | **Dedicated VPC, CloudFront-only web access, no NAT gateway** | Isolation and defence in depth within the free plan |
| Alerts | **Human approval** for every alert | AI can be wrong; a person is accountable for what residents receive |
| Open data | **One hour late, zone averages only** | Live alerts come from the AMA; no personal data is published |

## 8. Results
Measured on held-out simulated data (the last 9 months, never used in training). Details: [ml/README.md](ml/README.md) and [mapreduce/README.md](mapreduce/README.md).

| What | Result | Simple baseline |
|---|---|---|
| Flood warning (drain will reach 80% within 2 h) | Precision 0.91, AUC 0.90, about 52 min warning | Rule of thumb: precision 0.46, 15 min warning |
| Bin full time | Average error 2.85 h | 9.35 h |
| PM2.5 forecast, 24 to 48 h | Average error 4.3 µg/m³, right status band 87% of the time | 10.4 µg/m³ |
| Faulty sensor detection | Precision 0.94 | |
| Citizen report sorting | 70% correct category | |
| Pipeline load test | 5,000 readings a minute, none lost, slowest 235 ms | |
| Digital twin, 60 rainy-season days, AI plan vs today's routine | 24% fewer hours of overflowing bins, 51% less burning, 45% more truck km | |
| MapReduce batch layer, 2.63 million readings | About 15 s on 2 cores; within 1% of ground truth for PM2.5 and bin fullness | 23 s with 1 worker |

The extra truck km is the trade-off: trucks go where bins are full, so less waste is burned.

## 9. Screens
Staff sign in and see only their own role's screens. The citizen app, open data and live simulation need no sign-in.

![Dashboard with the satellite map and the live 3D view of a drain](docs/screenshots/dashboard-satellite-3d.png)

| | |
|---|---|
| **Review screen**: evidence, the model's reasons, the message in three languages, who receives it, and the audit log. ![Review screen](docs/screenshots/review-screen.png) | **Live simulation**: per-zone weather, bin and internet controls next to the map. ![Live simulation](docs/screenshots/live-zone-controls.jpg) |
| **NADMO view**: flood alerts and the drains most at risk. ![NADMO view](docs/screenshots/nadmo.png) | **Open data and SDG 11**: zone status, indicators and CSV downloads. ![Open data](docs/screenshots/open-data.png) |
| **Admin**: sensor health, staff accounts, roles and access. ![Admin](docs/screenshots/admin.png) | **Phone apps**: the collector's route, and the citizen app. <br>![Collector app](docs/screenshots/collector-app.png) ![Citizen app](docs/screenshots/citizen-app.png) |

## 10. Run it

### Full system (Docker)
```bash
make up          # broker, database, ingest, API, ML worker, simulator (storm day from 12:00 at 60x), web app
```
Open http://localhost:5173 and pick a demo account on the sign-in page (password `demo1234`). To switch role, open the menu under your name and choose **Switch demo account**.

| Address | What it shows |
|---|---|
| `#/` | AMA dashboard: map (street or satellite), flood risk, suggestions waiting for approval |
| `#/review/<id>` | Review screen for one suggestion |
| `#/nadmo`, `#/collector`, `#/citizen`, `#/admin` | The other roles |
| `#/live` | Live simulation. Under each zone's map: weather, bin use and internet controls. A short alarm sounds at "Act now" (can be muted) |
| `#/open` | Open data portal, SDG 11 indicators and the daily archive |

| Command | What it does |
|---|---|
| `make demo` | Replay the storm day from 14:00 to 19:00 at 60x (5 minutes) |
| `make outage` | The same, but cut Makola's internet from 15:20 to 16:00 |
| `make stress` | Load test with fake sensors, then show the throughput |
| `make data` then `make train` | Make a year of history and retrain every model |
| `make twin` | Compare today's collection routine with the AI plan |
| `make batch` | MapReduce batch layer: export the readings, run the jobs, publish the daily indicators |
| `make test` | Run all automated tests |
| `make down` / `make reset` | Stop (keep data) / stop and delete all data |

`make help` lists them all.

**Demo tip:** the demo runs 60 times faster than real time, so the 10-minute "decide or escalate to NADMO" rule is stretched to 10 real minutes (`SCA_ESCALATE_MINUTES=600`). Use `SCA_ESCALATE_MINUTES=10 make up` for the real rule.

<details>
<summary><b>Batch layer on its own, web app only, recorded demo, AWS</b></summary>

**Batch layer**
```bash
pip install -e "mapreduce[dev]"
sca-sim backfill --days 1461 --end 2026-12-05 --out data/history.csv.gz --truth data/truth.csv.gz
sca-mr pipeline --input data/history.csv.gz --out data/mr-out --splits 8 --workers 2 --reducers 4
```
Hadoop Streaming, Spark and Amazon EMR commands: [mapreduce/README.md](mapreduce/README.md).

**Web app only, no Docker**
```bash
cd frontend && npm install && npm run dev
```
If the API is not reachable, the screens use built-in storm-day data, so the prototype always opens.

**Recorded demo, no install at all**
```bash
cd frontend && VITE_SNAPSHOT=1 npx vite build --base ./ --outDir dist-snapshot
```
Plays back a real recorded run of the whole system from any static web server: the backup for the presentation.

**On AWS:** [docs/deploy-aws.md](docs/deploy-aws.md) covers the VPC, the server, CloudFront, the scripts (`vpc.yaml`, `move-to-vpc.sh`, `update-server.sh`) and costs.
</details>

## 11. Security, privacy and accounts

| Area | What we do |
|---|---|
| Network | Own VPC; web traffic only from CloudFront; database tier in private subnets; SSH only during a deploy; Flow Logs |
| Devices | MQTT over TLS; on IoT Core each gateway gets its own certificate and may publish only to its own zone |
| Roles | Each person sees only their role's screens; the API enforces the same rules on every request |
| Decisions | Every approval, edit and send is in an audit log the database will not let anyone change |
| Passwords | NIST SP 800-63B rules; five wrong tries lock the account for 15 minutes; reset links are one-time, valid 30 minutes and stored only as a hash (OWASP) |
| Staff | Invited by an admin; no public sign-up; admins never see passwords |
| Citizens | No login; only a hashed device ID is kept |
| SMS | Screens show recipient counts, never phone numbers |
| Open data | Zone averages, one hour late, no personal data (Ghana Data Protection Act, 2012, Act 843) |
| Secrets | Never in git; generated on the server |

Email is **simulated**: messages are recorded in *Admin › Email outbox* (Amazon SES on AWS). Demo accounts cannot change their password or be locked, so nobody can lock the class out.

## 12. Built vs simulated
| Part | Status |
|---|---|
| Sensors (drain level, bin fill, PM2.5, rain) | **Simulated** in software |
| Edge gateway (Raspberry Pi) and LoRaWAN radio | **Simulated** in software |
| Weather forecast used by the flood model | **Simulated**, with realistic forecast errors |
| SMS alerts | **Simulated** delivery; real SMS to team test numbers with Arkesel or Amazon SNS ([docs/sms-testing.md](docs/sms-testing.md)) |
| AMA, Police, ECG, Ghana Water integrations | **Designed only**, not connected |
| Pipeline, database, API, ML models, AI agents, route planner, digital twin | **Built** |
| MapReduce batch layer | **Built** and running on AWS; EMR-ready, not run on a cluster |
| Dashboard, review, NADMO, collector, citizen, admin, live view, open data | **Built**, connected to the API |
| AWS deployment | **Running**: EC2 in its own VPC, behind CloudFront. Managed services (RDS, IoT Core, Cognito) designed in PR #14 |

## 13. Limits and future work
- **Simulated data.** The models are trained and tested on simulated data. Real sensors and a rainy season of real readings are needed before anyone relies on them.
- **Three of six areas.** Traffic (computer vision), energy and water need partner data; the same pipeline would carry them.
- **Batch accuracy.** Flood-hours and rain from the batch layer read 12% to 15% high, because a value is held until the next reading; cumulative rain gauges would fix this.
- **Not attempted:** reinforcement learning, federated learning, satellite imagery and a chatbot.
- **Next:** pilot real sensors on one Makola drain line in shadow mode; switch on RDS, IoT Core and Cognito in the VPC; run the batch layer nightly on EMR; hand over to the AMA ([docs/sustainability.md](docs/sustainability.md)).

## 14. Repository layout and documents
```
simulator/   sensors, radio, gateways, weather and storm scenarios (Python)
backend/     ingest service, API, approval workflow, SMS, open data (Python, FastAPI)
ml/          models, AI agents, route planner, digital twin, trained model files (Python)
mapreduce/   batch layer: MapReduce engine and jobs; Hadoop Streaming and Spark runners (Python)
frontend/    web app: dashboard, review, NADMO, phone apps, admin, live view, open data (Vue 3)
shared/      registry.json: zones, gateways and sensors, used by every part
infra/       broker configuration; AWS: VPC template and server scripts (infra/aws)
docs/        design documents, diagrams, screenshots and README assets (below)
```
Each code folder has its own README with the details.

| Read in this order | What it covers |
|---|---|
| [docs/CLARIFY.md](docs/CLARIFY.md) | The problem, users and scope |
| [docs/design-brief.md](docs/design-brief.md) | Screens and the alert approval workflow |
| [docs/data-contract.md](docs/data-contract.md) | Message formats, API endpoints, ML outputs, thresholds |
| [docs/deploy-aws.md](docs/deploy-aws.md) | The AWS deployment: VPC, server, CloudFront, scripts, cost |
| [ml/README.md](ml/README.md) | Models, data, evaluation |
| [mapreduce/README.md](mapreduce/README.md) | The MapReduce batch layer: jobs, engine, results, EMR |
| [docs/ethics.md](docs/ethics.md) | Privacy, fairness and the Data Protection Act |
| [docs/alert-templates.md](docs/alert-templates.md) | Alert wording in English, Twi and Ga |
| [docs/sms-providers.md](docs/sms-providers.md), [docs/sms-testing.md](docs/sms-testing.md) | SMS options in Ghana; real SMS to test phones |
| [docs/sustainability.md](docs/sustainability.md) | Sign-up, who pays, who maintains, hand-over |

## 15. Team: Storm Surfers
| Member | Role | Presented |
|---|---|---|
| Alice Iris Kare Acquah | Cloud and infrastructure | Slides 8 to 9: AI agents, dashboard |
| Henry Kofi Brandoh | Application (dashboard and apps) | Slides 10 to 13: security, community, lessons, demo |
| Clifford Yeboah | Data and ML | Slides 4 to 7: architecture, data flow, database, user flow |
| Isaac Ansah Amoah | Community, ethics and documentation | Slides 1 to 3: problem, stakeholders |

This repository is public and contains fake data only: no real names or phone numbers.
