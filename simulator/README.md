# simulator/

Simulated sensors and edge gateways for SmartCity Accra. Owners: Alice, Clifford.

> **Everything here is simulated.** No physical devices are used.

Two gateways (`GW-EL-01`, `GW-MK-01`), one per pilot zone, each with the zone's drain, bin, air and rain sensors
(the same 24 as the dashboard and `backend/db/seed.sql`). Values follow the same storm-day model as the dashboard
mock: rain peaks at 15:00, drains rise about an hour later, market bins fill fastest, PM2.5 peaks at rush hours.
Every message meets the data contract (§3); the tests check this with the backend's own validator.

## What the edge gateway does

| Behaviour | Why (PROSIT 3 brief, week 1) |
|---|---|
| **Storm mode**: reads the zone rain gauge; above 10 mm/h, drains report every minute instead of every 5 | Edge decision: more data only when it matters (contract §3.3) |
| **Sanity check**: an impossible value (e.g. 130% full) is sent as `null` | Bad data never reaches the models |
| **Store and forward**: while the uplink is down, keeps up to 24 h of readings, then sends them oldest first with `buffered: true` | Offline-resilient architecture (contract §3.4) |
| **Local alarm**: a drain at act-now level while the uplink is down raises a local alarm | A flood warning must not depend on the cloud being reachable |

## Run it

```bash
cd simulator
uv sync

# Print messages (JSON lines), one simulated hour
uv run sca-sim --start 2026-11-24T14:00Z --hours 1

# A storm day into a local database through the backend's real ingest code,
# with a Makola uplink outage during the storm and one dead bin sensor
uv run sca-sim --transport direct --db postgresql://localhost/sca \
  --start 2026-11-24T00:00Z --hours 16 --outage makola@14:30-15:30 --silent BF-EL-04

# Live, 60 times faster than real time, until Ctrl+C
uv run sca-sim --speed 60

# To AWS IoT Core (untested until the IoT things and certificates exist)
uv sync --extra mqtt
uv run sca-sim --transport mqtt --endpoint <id>-ats.iot.<region>.amazonaws.com \
  --ca AmazonRootCA1.pem --certs ./certs --speed 1
```

For MQTT, each gateway connects with its own certificate (`certs/GW-MK-01.cert.pem`, `certs/GW-MK-01.private.key`;
never commit these, `.gitignore` blocks `*.pem` and `*.key`). Client ID = gateway ID = IoT thing name.

## Tests

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```
