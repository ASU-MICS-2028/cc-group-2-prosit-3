# simulator/

Simulated sensors and edge gateways for SmartCity Accra. **All data is simulated** (`"simulated": true`).

```
world.py     cause-and-effect model: rain → drains, overflowing bins → blocked drains,
             overflowing bins → burning → PM2.5, rain washes the air, Harmattan dust
weather.py   Accra seasons; random storms (ClimateRain) or the fixed demo storm (StormDayRain)
devices.py   sensors: sampling timers, noise, battery, faults (stuck, spike, drift, dropout, dead)
radio.py     LoRaWAN link with ALOHA collisions (loss grows with traffic)
gateway.py   edge gateway: validation, duplicate filter, report-by-exception, storm mode,
             store-and-forward (SQLite, 24 h), local alarm when the cloud is unreachable
uplink.py    MQTT (Mosquitto or AWS IoT Core with TLS certificates), CSV, in-memory, outages
fleet.py     wires it together; Schedule = today's bin collection and drain cleaning practice
scenarios.py storm-day (repeatable demo) and climate (random, for training data)
cli.py       sca-sim run | backfill | stress
```

Sensor IDs, places and coordinates come from [`../shared/registry.json`](../shared/registry.json), the same file the backend uses.

## Run

```bash
pip install -e ".[dev]"
pytest                                    # 16 tests, < 1 s

# Live demo over MQTT (needs a broker; `docker compose up` at the repo root starts one)
sca-sim run --scenario storm-day --speed 60          # 1 simulated hour per real minute
sca-sim run --from-hour 14 --hours 4 --outage GW-MK-01@15:20+40   # cut Makola's internet

# A year of history for the ML models (~90 s, no broker needed)
sca-sim backfill --days 365 --out data/history.csv.gz

# Load test the pipeline
sca-sim stress --sensors 2000 --per-minute 1 --minutes 3
```

## The demo storm day

| Time | What happens |
|---|---|
| 04:00 | Light drizzle |
| 06:00 | Makola bins emptied (daily schedule) |
| 14:00–17:00 | Storm, peak ~27 mm/h (Makola ×1.1) at 15:00. Gateways switch drains to 1-minute readings |
| 15:08 | BF-EL-04's battery dies (offline in the dashboard) |
| 16:00–17:30 | Makola drains overflow (DL-MK-02 ≈ 105%, reported as 100). East Legon reaches "watch" only |
| 18:00–21:00 | Makola bins overflowing; evening burning sends PM2.5 at the market above 150 µg/m³ |

## Commands from the platform

The simulator listens on `sca/v1/cmd/#`, so actions in the apps change the simulated world:

| Topic | Effect |
|---|---|
| `sca/v1/cmd/bin/{sensorId}/emptied` | The bin is emptied (collector pressed "Mark as emptied") |
| `sca/v1/cmd/drain/{sensorId}/cleaned` | The drain is de-silted (blockage reset) |

It also publishes its clock (retained) on `sca/v1/sim/clock`, so the backend can follow simulated time.

## Demo controls (live view buttons)

The dashboard's **Live simulation** page (`#/live`) sends JSON to `sca/v1/sim/control`; the simulator
reports what it did on `sca/v1/sim/events`, and the current weather and bin setting per zone in
`sca/v1/sim/state` (`controls`), so every open page shows the same state. Demo only: a real deployment has no simulator.

| Message | Effect |
|---|---|
| `{"action":"weather","zoneId":"makola","mode":"downpour"}` | Holds a zone's weather: `natural` (the scenario's own), `dry` (no rain), `rain` (about 12 mm/h) or `downpour` (about 40 mm/h) |
| `{"action":"waste","zoneId":"makola","mode":"heavy"}` | `heavy`: that zone's bins fill 5 times faster; `normal`: back to the usual rate |
| `{"action":"empty_zone","zoneId":"makola"}` | The collection crew empties every bin in the zone; the bins report their new level at once |
| `{"action":"rain","zoneId":"makola","peak":40,"hours":3}` | Starts an extra storm now (`zoneId` null = both zones) |
| `{"action":"outage","gatewayId":"GW-MK-01","minutes":40}` | Cuts that gateway's internet (store-and-forward, local alarms) |
| `{"action":"restore","gatewayId":"GW-MK-01"}` | Ends the outage now |
| `{"action":"pause"}` / `{"action":"resume"}` | Freezes time (rain, drains, bins stop changing; buttons still work) / starts it again |
| `{"action":"speed","speed":120}` | Changes simulation speed (1-600x) |
