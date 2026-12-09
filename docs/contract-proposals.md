# Proposed changes to the data contract

**Status:** for team review. The backend already implements these, but [data-contract.md](data-contract.md) is unchanged: per its rule, each change goes in through a pull request on that file once the team agrees.
**Who needs to look:** Henry (frontend: items marked **FE**), Clifford (ML: **ML**), Isaac (privacy and wording: **P**).

## Additions

| # | Change | Why | Who |
|---|---|---|---|
| 1 | Workflow action **`edit`** on `POST /suggestions/{id}/actions`, with the same optional fields as `approve` (`messages`, `severity`, `scope`, `channels`, `copyNadmo`). Moves the state to `edited` and writes the before/after text to the audit log | The design brief has an "Edited" state and requires "before and after text" in the audit, but §6.5 has no action that edits without sending | FE |
| 2 | **NADMO can call `GET /suggestions`** and gets only flood suggestions that **escalated** (`expired`), read-only | Design brief §8.1: unopened act-now suggestions go "to NADMO's view". The frontend NADMO screen already shows them | FE |
| 3 | **`PATCH /reports/{ref}`** (AMA): `{ "status": "assigned" \| "fixed", "assignedTo": "Drain crew" }`. Assigning without a team uses the usual team for that kind of report | The contract has report statuses but no way to change them | FE |
| 4 | **`POST /alerts/{id}/feedback`** (citizen): `{ "useful": true, "comment": "" }`, one answer per phone per alert (`409` on a repeat) | Brief week 4: citizen input into AI decisions. Feeds the "found useful" measure | FE, P |
| 5 | **Open data, no login**: `GET /open/hourly?zone=&type=&from=&to=&format=json\|csv` returns hourly zone averages, with no sensor IDs, at most 31 days per request | Brief week 4: open data portal | P |
| 6 | **Impact measures**: `GET /metrics` (AMA, admin) and `GET /open/metrics` (public, same counts and rates): sensor uptime against the 99.5% target, alerts sent and rejected, median minutes to send and to NADMO acknowledgement, people reached, citizen feedback, reports fixed, bins emptied | Brief week 4: SDG 11 impact dashboard and success measures | FE, P |
| 6b | Reports gain **`category`** (e.g. "blocked by rubbish", "flooding now") and **`urgent`**, set from the note when the report arrives; `GET /reports` lists urgent open reports first. A keyword baseline (`triage-rule-0`) knows local terms ("gutter", "choked", "borla") until a text model replaces it | Brief week 2: NLP for citizen complaints. Officers see "water in houses" first | FE, ML |
| 7 | Error code **`rate_limited` (429)**: a phone may send at most 10 reports an hour | Limits spam without asking citizens who they are | FE |
| 8 | Rain gauge ID prefix **`RG`** in the §2 table (`RG-MK-01`) | §4 already uses these IDs; §2 does not list the prefix | — |
| 9 | **Model outputs go in through one entry point**: `{ "floodRisk": [...], "binForecasts": [...], "airForecasts": [...] }` (each list optional, §5 shapes). Valid items are stored and invalid ones reported back. Re-sending the same zone and time replaces the earlier row | Gives the ML jobs one clear, safe-to-retry way in | ML |
| 9b | **`flags` on each sensor** in `GET /sensors`: `[{ "code": "stuck" \| "spike" \| "disagrees" \| "battery-soon", "message": "..." }]`, set every 5 minutes by simple fault checks. A lone act-now drain that **disagrees** with its neighbours on a dry day makes a **watch** suggestion (not act-now) whose evidence says "check DL-..: it may be faulty" | Brief week 2: anomaly detection and predictive maintenance. Design brief §8.2: "nearby sensors agreeing or not" | FE, ML |
| 9c | **SMS results**: once the SMS is sent, `delivery` gains `"smsMode": "test"` and `delivered`/`failed` count the team's test phones (`total` stays the audience size). The suggestion's `log` gains a `system` entry with action **`sms`** after `send` | Stage 10. Shows honestly that only test phones got the message | FE |

## Clarifications (the contract is silent or ambiguous)

| # | Decision taken in code | Who |
|---|---|---|
| 10 | **`lastSeenAt` is the newest measurement time** (`ts`), not when the cloud received it. A sensor whose gateway is buffering shows as offline until fresh data arrives. This matches the §6.3 example | FE |
| 11 | `GET /sensors` and `/readings/latest` **leave out rain gauges unless `type=rain`** is asked for; rain has its own endpoint. For rain, `latest.status` is `null` (no thresholds) | FE |
| 12 | **Time series shape**: `{ sensorId, unit, step, from, to, points: [{ ts, value, min, max, count }] }`. `value` is the average over the step. `step` is one of `1m, 5m, 15m, 1h, 1d`. Default range: the last 24 hours. At most 2,000 points | FE |
| 13 | `GET /zones/{id}/flood-risk` also returns **`status`** (safe/watch/danger from §7), so screens do not compute it | FE |
| 14 | **Suggestion responses** carry the full `review` object (`state, messages, severity, scope, channels, copyNadmo, lockedBy {id,name}, firstApprovedBy, rejectReason, rejectNote, escalated`) and `topFactors`. `GET /suggestions/{id}` adds `log` (audit) and `alert` (with `delivery` once sent) | FE |
| 15 | **At most one open suggestion per zone and kind.** New evidence updates an unopened one; one being reviewed is left alone. After a reject, the same suggestion is not raised again for 1 hour, or 3 hours after a send, **unless it gets worse** | ML, FE |
| 16 | **Review lock** runs out after 15 minutes without activity, so an officer who walks away does not block a suggestion | FE |
| 17 | **Role, zone and status come from the backend's `users` table**; the Cognito **ID token** only proves who someone is. A suspended account is refused on its next request, even with an unexpired token. On first login a Cognito user is linked to their invited account by **verified** email | FE |
| 18 | `GET /alerts` shape: citizens get `id, kind, zoneId, scope, severity, title, messages, sentAt`; staff also get `suggestionId, channels, isPublic, copyNadmo, sentBy, delivery, acknowledgements`. City-wide alerts (`scope: all`) appear in every zone. Citizens must pass `zone` | FE |
| 19 | **Collector route** (`GET /collector/route`): `{ zoneId, generatedAt, stops: [...], later: [...], tasks: [...] }`. Stops are in visiting order (most urgent first, then nearest next); each has `fill, status, reason ("full", "filling", "full soon", "offline: check"), predictedFullAt, emptiedAt`. A bin marked emptied counts as empty until its sensor reports again | FE |
| 20 | Audit entries by the system use `who: "system", role: "system"` | — |

## Still open

| # | Question | Who |
|---|---|---|
| 21 | **Sensor and gateway status messages** (§3.1 `.../status` topics) have no payload defined. Ingest currently stores readings only; health is worked out from readings. Proposed payload: `{ v, sensorId, ts, battery, rssi, firmware }` and `{ v, gatewayId, ts, state: "online" \| "buffering", bufferedCount }` | Alice, Clifford |
| 22 | **Photo upload** for reports: the API accepts `photo: null` only for now. Proposal: the app asks for an upload link (S3 presigned URL) and sends the object key | Henry, Alice |
| 23 | Free text in reports (`note`) may contain names or numbers people type in. Should AMA see it as written, or should the backend mask phone numbers? | Isaac |
| 24 | Open data licence (CC BY 4.0 proposed) and whether bin fill levels count as non-sensitive | Isaac |
| 25 | **Sensor IDs allow only 99 sensors per type per zone** (`DL-MK-NN`). The brief's scale target is 100,000+ devices. Proposal: allow 2 to 5 digits (`DL-MK-0042`), and longer zone codes as zones are added. The schema and validation are one line each to change | Alice |
