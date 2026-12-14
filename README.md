# SmartCity Accra

**Clean drains, clean air, fewer floods.**

A cloud platform that uses IoT (connected sensors), machine learning and AI to give Accra early flood
warnings, smarter waste collection and air quality forecasts. A person always approves before
residents are alerted.

ICS 534 Cloud Computing · PROSIT 3 capstone · Ashesi University · Team **Storm Surfers**

> **All sensor data in this project is simulated.** No physical devices are used, and every message says
> so (`"simulated": true`). See [Built vs simulated](#10-built-vs-simulated).

![AMA dashboard during a simulated storm: Makola flood risk 100, two flood alerts waiting for approval](docs/screenshots/ama-dashboard.png)

## At a glance

| | |
|---|---|
| **Live demo** | **https://d1nuovat96cddz.cloudfront.net** (AWS: EC2 behind CloudFront, HTTPS) |
| **Demo logins** | `ama1@demo.sca`, `nadmo1@demo.sca`, `makola1@demo.sca`, `admin@demo.sca` · password `demo1234` (one-click on the sign-in page) |
| **Run it yourself** | `make up`, then open http://localhost:5173 ([Run it](#8-run-it)) |
| **Focus** | Flooding, waste and air quality, in East Legon and Makola Market |
| **Scale** | 24 sensors, 2 edge gateways, 5,000 readings a minute tested with none lost |
| **Tests** | `make test`: backend, simulator and ML test suites |

## Contents
1. [The problem](#1-the-problem)
2. [What the platform does](#2-what-the-platform-does)
3. [Architecture](#3-architecture)
4. [Where each requirement is met](#4-where-each-requirement-is-met)
5. [Architecture decisions](#5-architecture-decisions)
6. [Results](#6-results)
7. [Screens](#7-screens)
8. [Run it](#8-run-it)
9. [Security, privacy and accounts](#9-security-privacy-and-accounts)
10. [Built vs simulated](#10-built-vs-simulated)
11. [Limits and future work](#11-limits-and-future-work)
12. [Repository layout and documents](#12-repository-layout-and-documents)
13. [Team](#13-team-storm-surfers)

## 1. The problem
Accra floods every rainy season. Waste blocks the drains, and burned waste pollutes the air. We chose
these three linked problems out of the brief's six:

| Area | Why it matters | The link |
|---|---|---|
| **Flooding** | Drains overflow during heavy rain | Uncollected waste blocks drains → floods |
| **Waste** | Bins overflow, especially in markets | Burned waste → air pollution |
| **Air quality** | PM2.5 is high, worst in Harmattan | |

**Pilot zones:** East Legon (residential) and Makola Market (dense commerce), the two communities named in
the brief. Traffic, water and energy are future work, because they need data from the Police, Ghana Water
and ECG. Full problem statement and users: [docs/CLARIFY.md](docs/CLARIFY.md).

## 2. What the platform does
1. **Sensors measure** drain water level, bin fill, PM2.5 and rain.
2. **Gateways forward** readings over a LoRaWAN radio, and keep up to 24 hours of data when the internet is down.
3. **The pipeline stores** every reading (MQTT → ingest service → PostgreSQL) and rejects bad data.
4. **ML models predict** flood risk 2 hours ahead, when each bin will be full, and PM2.5 for the next 48 hours.
   They also spot faulty sensors and sort citizen reports.
5. **AI agents suggest actions** (a flood alert, a collection route, an air advisory) with reasons and confidence.
6. **A person decides.** An AMA officer approves each suggestion. City-wide alerts need two officers, and an
   unanswered flood alert goes to NADMO.
7. **People are told** by SMS (works on basic phones) and in the apps, in English, Twi and Ga.
8. **Everyone can see the trends** on a public open data page with SDG 11 indicators.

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
  P --> W["Web app (Vue)<br/>S3 + CloudFront"]
  W --> U1["AMA and NADMO officers"]
  W --> U2["Collectors and citizens"]
  W --> U3["Public: open data"]
  P -->|"after approval"| SMS["SMS to residents"]
```

**On AWS today:** everything runs on one EC2 server (`m7i-flex.large`, eu-west-1) with Docker Compose,
behind CloudFront for HTTPS ([docs/deploy-aws.md](docs/deploy-aws.md)).

**Managed services, ready to switch on:** Amazon RDS, AWS IoT Core with one certificate per gateway, S3 +
CloudFront for the web app, Cognito for staff logins, and CloudWatch alarms. One script does the move and
can undo it ([docs/aws-managed.md](docs/aws-managed.md), `infra/aws/managed/`).

| Part | Locally (Docker) | AWS now | AWS managed (ready) |
|---|---|---|---|
| Device messages | Mosquitto | Mosquitto on EC2 | AWS IoT Core (X.509 certificate per gateway) |
| Database | PostgreSQL container | PostgreSQL on EC2 | Amazon RDS for PostgreSQL |
| Ingest, API, ML worker | containers | containers on EC2 | containers on EC2 |
| Web app | Vite dev server | Caddy on EC2 + CloudFront | S3 + CloudFront |
| Staff logins | local accounts | local accounts | Amazon Cognito |
| Monitoring | logs | logs | CloudWatch alarms by email |

Message formats, API endpoints and ML outputs: [docs/data-contract.md](docs/data-contract.md).
Screens and the approval workflow: [docs/design-brief.md](docs/design-brief.md).

## 4. Where each requirement is met
Each line of the PROSIT 3 brief we cover, and where to find the evidence. ✅ built · 🟡 partly or simulated · ⬜ not in scope.

### Week 1: IoT sensor network
| Requirement | Status | Evidence |
|---|---|---|
| Multi-sensor network with LoRaWAN | 🟡 simulated | `simulator/sca_sim/devices.py`, `radio.py` (collisions, signal loss) |
| Edge computing | ✅ | `simulator/sca_sim/gateway.py`: validation, send-on-change, storm mode |
| Ingest of thousands of readings a minute | ✅ | `backend/sca_backend/ingest/`; `make stress`: 5,000 a minute, none lost |
| Offline resilience | ✅ | Gateway store-and-forward; `make outage`: 40-minute outage, 192 messages replayed |
| Device authentication and encryption | ✅ | MQTT over TLS; IoT Core policy per gateway and zone (`infra/aws/managed/stack.yaml`) |
| Community app to report issues and view data | ✅ | Citizen app (`#/citizen`) |
| Flood, waste and air sensors | 🟡 simulated | drain level, bin fill, PM2.5, rain (`shared/registry.json`) |

### Week 2: ML analytics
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

### Week 3: AI optimisation
| Requirement | Status | Evidence |
|---|---|---|
| Multi-agent coordination | ✅ | `ml/sca_ml/coordinator.py`: flood, waste and air agents |
| Automated waste collection scheduling | ✅ | `ml/sca_ml/routing.py`; collector app shows the route |
| Emergency response coordination | ✅ | Flood alerts with escalation to NADMO (`backend/sca_backend/workflow.py`) |
| Digital twin | ✅ | `ml/sca_ml/twin.py`; `make twin` |
| Explainable AI | ✅ | Top reasons shown for every flood prediction (review screen) |
| Accountable decisions | ✅ | Human approval and an audit log nobody can edit |

### Week 4: integrated platform and impact
| Requirement | Status | Evidence |
|---|---|---|
| Dashboard for AMA officials | ✅ | `#/` AMA dashboard, `#/review/<id>` |
| Citizen app and participation | ✅ | `#/citizen`: reports, alerts, languages |
| Open data portal | ✅ | `#/open`: zone averages, CSV downloads |
| SDG 11 impact dashboard | ✅ | `#/open` SDG 11 panel |
| Sustainability and community ownership | ✅ | [docs/sustainability.md](docs/sustainability.md) |
| Ethics and privacy | ✅ | [docs/ethics.md](docs/ethics.md) (Act 843) |
| Open source modules | ✅ | This public repository |

## 5. Architecture decisions
The brief asks us to choose and justify each of these.

| Decision | Our choice | Why |
|---|---|---|
| IoT platform | **AWS IoT Core** (Mosquitto locally) | Per-device certificates and policies; same MQTT protocol, so the code does not change |
| Sensor communication | **LoRaWAN** | Long range, low power, works without mobile data; suits drains and bins across a zone |
| Edge computing | **Raspberry Pi gateway** (simulated) | Cheap and local; checks readings, stores 24 h offline, sends only changes |
| Data pipeline | **MQTT + our ingest service** (not Kinesis or Kafka) | Thousands of readings a minute is well within one service; Kinesis costs money even when idle |
| Database | **PostgreSQL with BRIN indexes** (not InfluxDB) | One database for readings and workflow; runs on Amazon RDS; BRIN suits time-ordered data |
| ML orchestration | **Scheduled worker** (not Airflow) | Five models every 15 minutes do not need a cluster |
| Model versioning | **Own registry with shadow models** (not MLflow) | Small and testable; gives the A/B comparison the brief asks for |
| Alerts | **Human approval** for every alert | AI can be wrong; a person is accountable for what residents receive |
| Gateway sending | **Changes only** + 30-minute heartbeat, every minute in a storm | Saves battery and data, but never misses a flood |
| Open data | **One hour late, zone averages only** | Live alerts come from the AMA; no personal data is published |

## 6. Results
Measured on held-out simulated data (the last 270 days, never used in training). Details: [ml/README.md](ml/README.md).

| What | Result | Simple baseline |
|---|---|---|
| Flood warning (drain will reach 80% within 2 h) | Precision 0.91, AUC 0.90, about 52 min warning | Rule of thumb: precision 0.46, 15 min warning |
| Bin full time | Average error 2.85 h | 9.35 h |
| PM2.5 forecast, 24 to 48 h | Average error 4.3 µg/m³, right status band 87% of the time | 10.4 µg/m³ |
| Faulty sensor detection | Precision 0.94 | |
| Citizen report sorting | 70% correct category | |
| Pipeline load test | 5,000 readings a minute, none lost, slowest 235 ms | |
| Digital twin, 60 rainy-season days, AI plan vs today's routine | 24% fewer hours of overflowing bins, 51% less burning, 45% more truck km | |

The extra truck km is the trade-off: trucks go where bins are full, so less waste is burned.

## 7. Screens
Staff sign in and see only their own role's screens. The citizen app, open data and live simulation need no sign-in.

| | |
|---|---|
| **Review screen**: evidence, the model's reasons, the message in three languages, who receives it, and the audit log. ![Review screen](docs/screenshots/review-screen.png) | **Live simulation**: every sensor message as it reaches the cloud, during a storm. ![Live simulation](docs/screenshots/live-simulation.png) |
| **NADMO view**: flood alerts and the drains most at risk. ![NADMO view](docs/screenshots/nadmo.png) | **Open data and SDG 11**: zone status, indicators and CSV downloads. ![Open data](docs/screenshots/open-data.png) |
| **Admin**: sensor health, staff accounts, roles and access. ![Admin](docs/screenshots/admin.png) | **Phone apps**: the collector's route, and the citizen app. <br>![Collector app](docs/screenshots/collector-app.png) ![Citizen app](docs/screenshots/citizen-app.png) |

## 8. Run it

### Full system (Docker)
```bash
make up          # broker, database, ingest, API, ML worker, simulator (storm day from 12:00 at 60x), web app
```
Open http://localhost:5173 and pick a demo account on the sign-in page (password `demo1234`). To switch
role, open the menu under your name and choose **Switch demo account**.

| Address | What it shows |
|---|---|
| `#/` | AMA dashboard: map, flood risk, suggestions waiting for approval |
| `#/review/<id>` | Review screen for one suggestion |
| `#/nadmo`, `#/collector`, `#/citizen`, `#/admin` | The other roles |
| `#/live` | Live simulation. Under each zone's map: weather, bin use and internet controls. A short alarm sounds at "Act now" (can be muted) |
| `#/open` | Open data portal and SDG 11 indicators |

| Command | What it does |
|---|---|
| `make demo` | Replay the storm day from 14:00 to 19:00 at 60x (5 minutes) |
| `make outage` | The same, but cut Makola's internet from 15:20 to 16:00 |
| `make stress` | Load test with fake sensors, then show the throughput |
| `make data` then `make train` | Make a year of history and retrain every model |
| `make twin` | Compare today's collection routine with the AI plan |
| `make test` | Run all automated tests |
| `make down` / `make reset` | Stop (keep data) / stop and delete all data |

`make help` lists them all.

**Demo tip:** the demo runs 60 times faster than real time, so the 10-minute "decide or escalate to NADMO"
rule is stretched to 10 real minutes (`SCA_ESCALATE_MINUTES=600`). Use `SCA_ESCALATE_MINUTES=10 make up` for the real rule.

### Web app only, no Docker
```bash
cd frontend && npm install && npm run dev
```
If the API is not reachable, the screens use built-in storm-day data, so the prototype always opens.

### Recorded demo, no install at all
```bash
cd frontend && VITE_SNAPSHOT=1 npx vite build --base ./ --outDir dist-snapshot
```
Plays back a real recorded run of the whole system from any static web server. This is the backup for the presentation.

### On AWS
Demo server: [docs/deploy-aws.md](docs/deploy-aws.md). Managed services: [docs/aws-managed.md](docs/aws-managed.md).

## 9. Security, privacy and accounts

| Area | What we do |
|---|---|
| Devices | MQTT over TLS; on IoT Core each gateway has its own certificate and may publish only to its own zone |
| Database | Reachable only from the app server; on RDS encrypted, password in Secrets Manager |
| Roles | Each person sees only their role's screens; the API enforces the same rules |
| Decisions | Every approval, edit and send is in an audit log the database will not let anyone change |
| Passwords | NIST SP 800-63B rules; five wrong tries lock the account for 15 minutes; reset links are one-time and stored only as a hash |
| Staff | Invited by an admin; there is no public sign-up. Cognito (with MFA) on AWS |
| Citizens | No login; only a hashed device ID is kept |
| SMS | Screens show recipient counts, never phone numbers |
| Open data | Zone averages, one hour late, no personal data (Ghana Data Protection Act, Act 843) |
| Secrets | Never in git (`.gitignore`); generated on the server |

Email is **simulated**: messages are recorded in *Admin › Email outbox* (Amazon SES on AWS).
Demo accounts cannot change their password or be locked, so nobody can lock the class out.

## 10. Built vs simulated
| Part | Status |
|---|---|
| Sensors (drain level, bin fill, PM2.5, rain) | **Simulated** in software |
| Edge gateway (Raspberry Pi) | **Simulated** in software |
| Radio network (LoRaWAN) | **Simulated** |
| Weather forecast used by the flood model | **Simulated**, with realistic forecast errors |
| SMS alerts | **Simulated** delivery counts |
| AMA, Police, ECG, Ghana Water integrations | **Designed only**, not connected |
| Pipeline, database, API, ML models, AI agents, route planner, digital twin | **Built** |
| Dashboard, review, NADMO, collector, citizen, admin, live view, open data | **Built**, connected to the API |
| AWS deployment | **Running** on EC2 + CloudFront; managed services **ready**, not yet switched on |

## 11. Limits and future work
- **Simulated data.** The models are trained and tested on simulated data. Real sensors and a rainy season of
  real readings are needed before anyone relies on them.
- **Three of six areas.** Traffic (computer vision), energy and water need partner data; the same pipeline would carry them.
- **Not attempted:** reinforcement learning, federated learning, satellite imagery and a chatbot.
- **Login screen.** The API accepts Cognito tokens, but the sign-in screen still uses local accounts.
- **Next:** switch on the managed AWS services, pilot real sensors in one Makola drain line, and hand over to
  the AMA ([docs/sustainability.md](docs/sustainability.md)).

## 12. Repository layout and documents
```
simulator/   sensors, radio, gateways, weather and storm scenarios (Python)
backend/     ingest service, API, approval workflow, SMS, open data (Python, FastAPI)
ml/          models, AI agents, route planner, digital twin, trained model files (Python)
frontend/    web app: dashboard, review, NADMO, phone apps, admin, live view, open data (Vue)
shared/      registry.json: zones, gateways and sensors, used by every part
infra/       broker configuration; AWS demo server (infra/aws) and managed services (infra/aws/managed)
docs/        design documents and screenshots (below)
```
Each code folder has its own README with the details.

| Read in this order | What it covers |
|---|---|
| [docs/CLARIFY.md](docs/CLARIFY.md) | The problem, users and scope |
| [docs/design-brief.md](docs/design-brief.md) | Screens and the alert approval workflow |
| [docs/data-contract.md](docs/data-contract.md) | Message formats, API endpoints, ML outputs, thresholds |
| [docs/deploy-aws.md](docs/deploy-aws.md) | The AWS demo server: what runs where, scripts, cost |
| [docs/aws-managed.md](docs/aws-managed.md) | Moving to RDS, IoT Core, S3 + CloudFront, Cognito |
| [ml/README.md](ml/README.md) | Models, data, evaluation |
| [docs/ethics.md](docs/ethics.md) | Privacy, fairness and the Data Protection Act |
| [docs/alert-templates.md](docs/alert-templates.md) | Alert wording in English, Twi and Ga |
| [docs/sms-providers.md](docs/sms-providers.md) | SMS options in Ghana |
| [docs/sustainability.md](docs/sustainability.md) | Sign-up, who pays, who maintains, hand-over |

## 13. Team: Storm Surfers
| Member | Role |
|---|---|
| Alice Iris Kare Acquah | Cloud and infrastructure |
| Henry Kofi Brandoh | Application (dashboard and apps) |
| Clifford Yeboah | Data and ML |
| Isaac Ansah Amoah | Community, ethics and documentation |

This repo is public and contains fake data only: no real names or phone numbers.
