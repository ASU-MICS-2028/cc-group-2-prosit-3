# SmartCity Accra

**Clean drains, clean air, fewer floods.**

A cloud platform that uses IoT (connected sensors), machine learning and AI to give early warnings and better city services in Accra, Ghana. Built for ICS 534 Cloud Computing (PROSIT 3), Ashesi University.

> **All sensor data in this project is simulated.** No physical devices are used. See [Built vs simulated](#built-vs-simulated).

![AMA dashboard during a simulated storm: Makola flood risk 100, two flood alerts waiting for approval](docs/screenshots/ama-dashboard.png)

## Contents
- [Focus areas](#focus-areas)
- [What the platform does](#what-the-platform-does)
- [Screens](#screens)
- [Architecture](#architecture)
- [Results](#results)
- [Run it](#run-it)
- [Built vs simulated](#built-vs-simulated)
- [Project status](#project-status)
- [Repository layout](#repository-layout)
- [Documents](#documents)
- [Team](#team-storm-surfers)
- [Data and privacy](#data-and-privacy)

## Focus areas
We focus on three linked problems in Accra:

| Area | Why it matters | The link |
|---|---|---|
| **Flooding** | Drains overflow during heavy rain | Uncollected waste blocks drains → floods |
| **Waste** | Bins overflow, especially in markets | Burned waste → air pollution |
| **Air quality** | PM2.5 is high, worst in Harmattan | |

Traffic, water and energy are future work, because they need data from the Police, Ghana Water and ECG.

**Pilot areas:** East Legon (residential) and Makola Market (dense commerce).

## What the platform does
1. **Sensors measure** drain water level, bin fill, PM2.5 and rain (24 simulated sensors in the two zones).
2. **Gateways forward** readings over a simulated LoRaWAN radio, and keep up to 24 hours of data when the internet is down.
3. **The pipeline stores** every reading (MQTT → ingest service → PostgreSQL) and rejects bad data.
4. **ML models predict** flood risk 2 hours ahead, when each bin will be full, and PM2.5 for the next 48 hours. They also spot faulty sensors and sort citizen reports.
5. **AI agents suggest actions**: a flood alert, a collection route, an air advisory, with the reasons and the confidence.
6. **A person decides.** An AMA officer reviews each suggestion. Nothing is sent without approval. City-wide alerts need two officers, and an unanswered flood alert goes to NADMO.
7. **People are told** by SMS (works on basic phones) and in the apps, in English, Twi and Ga.
8. **Everyone can see the trends** on a public open data page with SDG 11 indicators.

## Screens
Staff sign in and see only their own role's screens. The sign-in page has one-click demo accounts for each role (password `demo1234`); the citizen app, open data and live simulation need no sign-in. See [Accounts and sign-in](#accounts-and-sign-in).

| | |
|---|---|
| **Review screen**: evidence, the ML model's reasons, the message in three languages, who receives it, and the audit log. ![Review screen](docs/screenshots/review-screen.png) | **Live simulation**: every sensor message as it reaches the cloud, during a storm. ![Live simulation](docs/screenshots/live-simulation.png) |
| **NADMO view**: flood alerts and the drains most at risk. ![NADMO view](docs/screenshots/nadmo.png) | **Open data and SDG 11**: zone status, indicators and CSV downloads. ![Open data](docs/screenshots/open-data.png) |
| **Admin**: sensor health, staff accounts, roles and access. ![Admin](docs/screenshots/admin.png) | **Phone apps**: the collector's route, and the citizen app. <br>![Collector app](docs/screenshots/collector-app.png) ![Citizen app](docs/screenshots/citizen-app.png) |

## Architecture
```
 Simulated sensors (24)        drain level · bin fill · PM2.5 · rain
        │  LoRaWAN radio (simulated: collisions, signal loss)
 Edge gateways (2)             check readings · report changes only · storm mode · 24 h offline store
        │  MQTT over TLS
 Message broker                Mosquitto locally  →  AWS IoT Core
        │
 Ingest service                validate · reject bad data · bulk write
        │
 PostgreSQL                    readings, suggestions, alerts, audit log  →  Amazon RDS
        │
 ML worker (every 15 min)      flood · bins · air · faults · reports  →  AI agents  →  route planner
        │
 API (FastAPI)                 logins and roles · approval workflow · SMS · open data
        │
 Web app (Vue)                 AMA · review · NADMO · collector · citizen · admin · live view · open data
```

Locally everything runs in Docker. The cloud version uses the AWS service on the right of each line.

| Design choice | Why |
|---|---|
| Gateways send only changes (plus a 30-minute heartbeat), and every minute in a storm | Saves battery and data, but never misses a flood |
| Store-and-forward at the gateway | Accra's internet drops; no reading is lost (tested: 40-minute outage, 192 messages replayed) |
| Plain PostgreSQL with BRIN indexes | Runs on Amazon RDS; handles thousands of readings a minute |
| Human approval for every alert | AI can be wrong; a person is accountable for what residents receive |
| Audit log that the database will not let anyone edit | Every decision can be checked later |
| Open data one hour late, zone averages only | Live alerts come from the AMA; no personal data is published (Act 843) |

Message formats, API endpoints and ML outputs are defined in [docs/data-contract.md](docs/data-contract.md).
Visual rules and the alert approval workflow are in [docs/design-brief.md](docs/design-brief.md).

## Results
Measured on held-out simulated data (the last 270 days, never used in training). Details are in [ml/README.md](ml/README.md).

| What | Result | Simple baseline |
|---|---|---|
| Flood warning (drain will reach 80% within 2 h) | Precision 0.91, AUC 0.90, about 52 min warning | Rule of thumb: precision 0.46, 15 min warning |
| Bin full time | Average error 2.85 h | 9.35 h |
| PM2.5 forecast, 24 to 48 h | Average error 4.3 µg/m³, right status band 87% of the time | 10.4 µg/m³ |
| Faulty sensor detection | Precision 0.94 | |
| Citizen report sorting | 70% correct category | |
| Pipeline load test | 5,000 readings a minute, none lost, slowest 235 ms | |
| Digital twin, 60 rainy-season days, AI plan vs today's routine | 24% fewer hours of overflowing bins, 51% less burning, 45% more truck km | |

## Run it

### Full system (Docker)
```bash
make up          # broker, database, ingest, API, ML worker, simulator (storm day from 12:00 at 60x), web app
```
Then open http://localhost:5173 and pick a demo account on the sign-in page (password `demo1234`). To switch role, open the menu under your name and choose **Switch demo account**.

| Address | What it shows |
|---|---|
| `#/` | AMA dashboard: map, flood risk (ML), suggestions waiting for approval |
| `#/review/<id>` | Review screen for one suggestion |
| `#/nadmo`, `#/collector`, `#/citizen`, `#/admin` | The other roles |
| `#/live` | Live simulation. Under each zone's map: weather (natural, dry, rain, downpour), bin use (normal, heavy, empty all) and internet (online, cut). A short alarm sounds when something reaches "Act now" (can be muted) |
| `#/open` | Open data portal and SDG 11 indicators |

Other commands (`make help` lists them all):

| Command | What it does |
|---|---|
| `make demo` | Replay the storm day from 14:00 to 19:00 at 60x (5 minutes) |
| `make outage` | The same, but cut Makola's internet from 15:20 to 16:00 |
| `make stress` | Load test with fake sensors, then show the throughput |
| `make data` then `make train` | Make a year of history and retrain every model |
| `make twin` | Compare today's collection routine with the AI plan |
| `make test` | Run all automated tests |
| `make down` / `make reset` | Stop (keep data) / stop and delete all data |

**Demo tip:** the demo runs 60 times faster than real time, so the 10-minute "decide or escalate to NADMO" rule is stretched to 10 real minutes (`SCA_ESCALATE_MINUTES=600`). Use `SCA_ESCALATE_MINUTES=10 make up` to see the real rule.

### Web app only, no Docker
```bash
cd frontend && npm install && npm run dev
```
If the API is not reachable, the screens use built-in storm-day data, so the prototype always opens.

### Recorded demo, no install at all
```bash
cd frontend && VITE_SNAPSHOT=1 npx vite build --base ./ --outDir dist-snapshot
```
This builds a copy that plays back a real recorded run of the whole system (the API's answers and every sensor message). It runs from any static web server, so it is the backup for the presentation. Clicks work in the browser only and are not saved.

## Accounts and sign-in
Follows NIST SP 800-63B for passwords and the OWASP Forgot Password Cheat Sheet for resets.

| Feature | How it works |
|---|---|
| Sign in | Email and password, with **Show password** and **Keep me signed in**. One message for a wrong email or password. Five wrong passwords lock the account for 15 minutes |
| Roles | Each person only sees their own role's screens; the API enforces the same rules |
| My profile | Name, job title, work phone and alert language. Email, role and zone are set by an admin |
| Change password | Asks for the current password; at least 8 characters, common passwords refused, strength meter. Signs out every other device |
| Forgot password | Same answer whether or not the email exists. One-time link, valid 30 minutes, stored only as a hash; at most 3 requests per 15 minutes |
| Invite staff | Admin invites by email; the person sets their own password through a link (valid 3 days). There is no public sign-up |
| Admin reset | Admin sends a reset link (and unlocks a locked account). Admins never see or set passwords |
| Email | **Simulated**: emails are recorded in *Admin › Email outbox* instead of being sent (Amazon SES on AWS) |
| Demo accounts | `ama1@`, `ama2@`, `nadmo1@`, `makola1@`, `admin@demo.sca`, password `demo1234`. On the shared demo they cannot change their password or be locked, so nobody can lock the class out (`SCA_PROTECT_DEMO_ACCOUNTS=false` turns this off) |

On AWS, Amazon Cognito would replace the local sign-in (and add MFA); the screens stay the same.

## Built vs simulated
| Part | Status |
|---|---|
| Sensors (drain level, bin fill, PM2.5, rain) | **Simulated** in software |
| Edge gateway (Raspberry Pi) | **Simulated** in software |
| Radio network (LoRaWAN) | **Simulated** |
| Weather forecast used by the flood model | **Simulated**, with realistic forecast errors |
| AMA, Police, ECG, Ghana Water integrations | **Designed only**, not connected |
| Pipeline, database, API, ML models, AI agents, route planner | **Built**, runs locally with Docker |
| Dashboard, review screen, NADMO, collector, citizen, admin, live view | **Built**, connected to the API |
| Open data portal and SDG 11 panel | **Built**, numbers from simulated data |
| SMS alerts | Simulated; real SMS to test numbers only, if an Arkesel key is set |
| AWS deployment | **Running** on one EC2 server with Docker ([docs/deploy-aws.md](docs/deploy-aws.md)). IoT Core, RDS and Cognito designed, not yet moved |

## Project status
**Done**
- [x] Week 1: sensor and gateway simulator, offline resilience, MQTT pipeline, load test
- [x] Week 2: flood, bin and air models, fault detection, report sorting, model registry with a shadow model for A/B comparison
- [x] Week 3: AI agents, route planner (OR-Tools), digital twin, top reasons shown for every flood prediction
- [x] Week 4: all screens on live data, approval workflow with audit log, open data and SDG 11 panel, recorded demo

**To do**
- [ ] Demo script and backup screen recording
- [ ] Report: where each PROSIT deliverable is met
- [x] Community engagement and sustainability plan: [docs/sustainability.md](docs/sustainability.md) (draft for Isaac)
- [x] Deploy to AWS: demo server on EC2 ([docs/deploy-aws.md](docs/deploy-aws.md))
- [ ] Move to managed AWS services (RDS, IoT Core, S3 + CloudFront, Cognito)
- [ ] Real SMS to test numbers

## Repository layout
```
simulator/   sensors, radio, gateways, weather and storm scenarios (Python)
backend/     ingest service, API, approval workflow, SMS, open data (Python, FastAPI)
ml/          models, AI agents, route planner, digital twin, trained model files (Python)
frontend/    web app: dashboard, review, NADMO, phone apps, admin, live view, open data (Vue)
shared/      registry.json: zones and sensors, used by every part
infra/       broker configuration, AWS deployment scripts (infra/aws)
docs/        CLARIFY, design brief, data contract, ethics, alert templates, screenshots
```
Each folder has its own README with the details.

## Documents
| Document | What it covers |
|---|---|
| [docs/CLARIFY.md](docs/CLARIFY.md) | The problem, users and scope |
| [docs/data-contract.md](docs/data-contract.md) | Message formats, API endpoints, ML outputs, thresholds |
| [docs/design-brief.md](docs/design-brief.md) | Visual rules and the alert approval workflow |
| [docs/ethics.md](docs/ethics.md) | Privacy, fairness and the Data Protection Act |
| [docs/alert-templates.md](docs/alert-templates.md) | Alert wording in English, Twi and Ga |
| [docs/sms-providers.md](docs/sms-providers.md) | SMS options in Ghana |
| [docs/deploy-aws.md](docs/deploy-aws.md) | The AWS demo server: what runs where, scripts, cost |

## Team: Storm Surfers
| Member | Role |
|---|---|
| Alice Iris Kare Acquah | Cloud and infrastructure |
| Henry Kofi Brandoh | Application (dashboard and apps) |
| Clifford Yeboah | Data and ML |
| Isaac Ansah Amoah | Community, ethics and documentation |

## Data and privacy
This repo is public. It contains fake data only: no real names or phone numbers. Sensors collect no personal data. Citizen reports keep only a scrambled (hashed) device ID, and alert screens show recipient counts, never phone numbers (Ghana Data Protection Act, Act 843).
