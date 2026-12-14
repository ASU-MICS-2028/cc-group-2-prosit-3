"""Command line: ``sca-sim run | backfill | stress``.

Examples::

    # Live demo: the storm day, 60x speed (1 simulated hour per real minute)
    sca-sim run --scenario storm-day --speed 60 --mqtt-host localhost

    # Same, but cut Makola's internet for 40 minutes at 15:20 to show store-and-forward
    sca-sim run --scenario storm-day --outage GW-MK-01@15:20+40

    # A year of history for training the ML models (no broker needed)
    sca-sim backfill --days 365 --out data/history.csv.gz

    # Load test: 2,000 fake sensors, 1 reading each per minute, for 3 minutes
    sca-sim stress --sensors 2000 --per-minute 1 --minutes 3
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import logging
import queue
import random
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .gateway import GatewayStats
from .messages import (
    CLOCK_TOPIC, COMMAND_TOPIC_FILTER, SIM_CONTROL_TOPIC, SIM_EVENTS_TOPIC, SIM_STATE_TOPIC, encode, iso, reading_message,
    reading_topic,
)
from .registry import load_registry
from .scenarios import SCENARIOS, Scenario, climate
from .uplink import CsvUplink, MqttUplink, Outage, OutageUplink, TlsConfig, Uplink
from .forecast import FORECAST_TOPIC, forecast_mm
from .devices import INTERVAL_MIN
from .weather import WithExtraStorms

WASTE_BOOST = 60.0  # "heavy use": extra bin fill in %/hour (about 1% per simulated minute)

log = logging.getLogger("sca_sim")


def _utc_midnight(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _parse_outages(specs: list[str], day: date) -> dict[str, list[Outage]]:
    """``GW-MK-01@15:20+40`` -> gateway GW-MK-01 offline from 15:20 for 40 minutes."""
    out: dict[str, list[Outage]] = {}
    for spec in specs:
        m = re.fullmatch(r"(GW-[A-Z]{2}-\d{2})@(\d{1,2}):(\d{2})\+(\d+)", spec)
        if not m:
            raise SystemExit(f"bad --outage {spec!r}; expected e.g. GW-MK-01@15:20+40")
        gw, hh, mm, minutes = m.groups()
        start = _utc_midnight(day) + timedelta(hours=int(hh), minutes=int(mm))
        out.setdefault(gw, []).append(Outage(start, float(minutes)))
    return out


# ---------------------------------------------------------------------- run
def cmd_run(a: argparse.Namespace) -> None:
    reg = load_registry(a.registry)
    day = date.fromisoformat(a.date) if a.date else datetime.now(timezone.utc).date()
    tls = TlsConfig(a.tls_ca, a.tls_cert, a.tls_key) if a.tls_ca else None
    cert_dir = getattr(a, "tls_cert_dir", None)

    def tls_for(name: str) -> TlsConfig | None:
        """AWS IoT Core: each gateway uses its own certificate (infra/aws/managed/provision_iot.py)."""
        if cert_dir and a.tls_ca:
            return TlsConfig(a.tls_ca, f"{cert_dir}/{name}.cert.pem", f"{cert_dir}/{name}.private.key")
        return tls

    control_id = "sca-sim-control" if cert_dir else f"sim-control-{random.randint(1000, 9999)}"
    commands: queue.Queue[tuple[str, dict]] = queue.Queue()
    sim_now = {"t": _utc_midnight(day)}

    def on_command(topic: str, payload: bytes) -> None:
        # sca/v1/cmd/bin/BF-MK-02/emptied, sca/v1/cmd/drain/DL-MK-02/cleaned, or sca/v1/sim/control
        parts = topic.split("/")
        if len(parts) == 6 and parts[2] == "cmd":
            commands.put(("cmd", {"action": parts[5], "sensorId": parts[4]}))
        elif topic == SIM_CONTROL_TOPIC:
            try:
                msg = json.loads(payload)
            except ValueError:
                return
            if isinstance(msg, dict):
                commands.put(("control", msg))

    control = MqttUplink(
        control_id, a.mqtt_host, a.mqtt_port, tls_for(control_id),
        on_message=on_command, subscribe=[COMMAND_TOPIC_FILTER, SIM_CONTROL_TOPIC],
    )
    outages = _parse_outages(a.outage or [], day)
    uplinks: dict[str, Uplink] = {}
    for gid in reg.gateways:
        inner = MqttUplink(gid, a.mqtt_host, a.mqtt_port, tls_for(gid),
                           will_topic=f"sca/v1/gateway/{gid}/status",
                           will_payload=encode({"v": 1, "gatewayId": gid, "online": False, "simulated": True}))
        uplinks[gid] = OutageUplink(inner, outages.get(gid, []), lambda: sim_now["t"])
    if not control.wait_connected(15):
        raise SystemExit(f"cannot reach MQTT broker at {a.mqtt_host}:{a.mqtt_port}")

    if a.scenario == "storm-day":
        sc: Scenario = SCENARIOS["storm-day"](reg, day, uplinks, a.seed)
    else:
        sc = climate(reg, _utc_midnight(day), uplinks, a.seed)
    start = sc.start + timedelta(hours=a.from_hour)
    end = start + timedelta(hours=a.hours)
    fleet = sc.fleet
    rain = WithExtraStorms(fleet.world.rain_source)
    fleet.world.rain_source = rain

    # Fast-forward silently to the start hour (no messages) so the world is warmed up.
    t = sc.start
    if start > t:
        log.info("warming up the world from %s to %s", iso(t), iso(start))
        saved = {g: gw.uplink for g, gw in fleet.gateways.items()}
        from .uplink import MemoryUplink
        for gw in fleet.gateways.values():
            gw.uplink = MemoryUplink()
        while t < start:
            sim_now["t"] = t
            sc.fire_events(t)
            fleet.step(t, 1)
            t += timedelta(minutes=1)
        for g, gw in fleet.gateways.items():
            gw.uplink = saved[g]
            gw.stats = GatewayStats()  # count only what happens in the visible run

    log.info("running %s from %s to %s at %sx", a.scenario, iso(start), iso(end), a.speed)
    clock = {"wall0": time.monotonic(), "sim0": t}
    paused = {"on": False}
    dt = 1

    def event(text: str, kind: str = "info", **data: object) -> None:
        log.info("event: %s", text)
        control.publish(SIM_EVENTS_TOPIC, encode({"ts": iso(t), "kind": kind, "text": text, **data}))

    def publish_state() -> None:
        """What is happening inside each gateway, as only the simulator can know it.
        The live view uses this to draw radio traffic and the backlog during an outage."""
        control.publish(SIM_STATE_TOPIC, encode({
            "ts": iso(t),
            "gateways": {
                g: {"zoneId": gw.zone_id, "cloudLink": gw.uplink.connected, "backlog": gw.backlog(),
                    "stormMode": gw.storm_mode, "radioReceived": gw.stats.received,
                    "forwarded": gw.stats.forwarded + gw.stats.replayed, "localAlarms": gw.stats.local_alarms}
                for g, gw in fleet.gateways.items()
            },
            "rain": fleet.world.rain_now,
            "controls": {
                z: {"weather": rain.mode(z), "waste": "heavy" if fleet.world.fill_boost.get(z, 0.0) > 0 else "normal"}
                for z in fleet.world.zone_ids
            },
        }))

    def publish_forecasts() -> None:
        """What the (simulated) Met agency forecasts for the next 2 and 6 hours, per zone."""
        for zone in fleet.world.zone_ids:
            future = [rain.rain(zone, t + timedelta(minutes=k)) for k in range(5, 6 * 60 + 1, 5)]
            mm2, mm6 = sum(future[:24]) * 5 / 60, sum(future) * 5 / 60
            control.publish(FORECAST_TOPIC.format(zone=zone), encode({
                "v": 1, "zoneId": zone, "issuedAt": iso(t),
                "rain2hMm": forecast_mm(mm2, zone, t, a.seed), "rain6hMm": forecast_mm(mm6, zone, t, a.seed),
                "source": "simulated forecast", "simulated": True,
            }), retain=True)

    def handle(kind: str, m: dict) -> None:
        if kind == "cmd":
            sid = m["sensorId"]
            if m["action"] == "emptied" and sid in fleet.world.bin_ids:
                fleet.empty_bin(sid)
                event(f"{sid} was emptied", "action")
            elif m["action"] == "cleaned" and sid in fleet.world.drain_ids:
                fleet.clean_drain(sid)
                event(f"{sid} was de-silted (blockage cleared)", "action")
            return
        action = m.get("action")
        zones = [m["zoneId"]] if m.get("zoneId") in fleet.world.zone_ids else fleet.world.zone_ids
        names = " and ".join(reg.zones[z].name for z in zones)
        if action == "rain":
            peak = float(min(max(m.get("peak", 30), 1), 120))
            hours = float(min(max(m.get("hours", 3), 0.5), 12))
            rain.add(t, hours, {z: peak * (1.1 if z == "makola" else 1.0) for z in zones})
            event(f"Storm started over {names}: peak about {peak:.0f} mm/h within {hours * 0.3 * 60:.0f} min", "weather",
                  action="rain", zones=zones)
        elif action == "weather":
            mode = str(m.get("mode", "natural"))
            labels = {"natural": "back to the day's own weather", "dry": "dry: the rain stops",
                      "rain": "steady rain (about 12 mm/h)", "downpour": "downpour (about 40 mm/h)"}
            if mode not in labels:
                return
            for z in zones:
                rain.set_mode(z, mode)
            event(f"{names}: {labels[mode]}", "weather", action="weather", zones=zones, mode=mode)
        elif action == "waste":
            mode = str(m.get("mode", "normal"))
            for z in zones:
                if mode == "heavy":
                    fleet.world.fill_boost[z] = WASTE_BOOST
                else:
                    fleet.world.fill_boost.pop(z, None)
                for dev in fleet.devices.values():  # report every 5 min while bins fill fast, so it shows
                    if dev.sensor.zone_id == z and dev.sensor.type == "bin":
                        dev.interval_min = 5 if mode == "heavy" else INTERVAL_MIN["bin"]
                        dev.force_sample = True
            event(f"{names}: " + ("heavy use, bins fill about 1% every minute" if mode == "heavy" else "bins back to normal use"),
                  "action", action="waste", zones=zones, mode=mode)
        elif action == "empty_zone":
            emptied = [sid for sid in fleet.world.bin_ids if fleet.world.b_zone[fleet.world._b_index[sid]] in zones]
            for sid in emptied:
                fleet.empty_bin(sid)
            event(f"{names}: all {len(emptied)} bins emptied by the collection crew", "action", action="empty_zone", zones=zones)
        elif action in ("outage", "restore"):
            gid = m.get("gatewayId")
            if gid not in uplinks:
                return
            up = uplinks[gid]
            assert isinstance(up, OutageUplink)
            if action == "outage":
                minutes = float(min(max(m.get("minutes", 40), 1), 24 * 60))
                up.outages.append(Outage(t, minutes))
                event(f"Internet cut at gateway {gid} for {minutes:.0f} simulated minutes", "network",
                      action="outage", gatewayId=gid, minutes=minutes)
            else:
                up.outages = [o for o in up.outages if o.end <= t]
                event(f"Internet restored at gateway {gid}", "network", action="restore", gatewayId=gid)
        elif action in ("pause", "resume"):
            if (action == "pause") == paused["on"]:
                return
            paused["on"] = action == "pause"
            clock["wall0"], clock["sim0"] = time.monotonic(), t
            event("Simulation paused: time, rain, drains and bins are frozen" if paused["on"] else "Simulation resumed",
                  "info", action=action)
        elif action == "speed":
            a.speed = float(min(max(m.get("speed", 60), 1), 600))
            clock["wall0"], clock["sim0"] = time.monotonic(), t
            event(f"Speed set to {a.speed:.0f}x", "info")

    try:
        while t < end:
            if paused["on"]:
                # Frozen: nothing changes by itself, but buttons still work (an emptied bin reports at once).
                acted = False
                while not commands.empty():
                    handle(*commands.get())
                    acted = True
                if acted and paused["on"]:
                    fleet.step(t, 0)
                    publish_state()
                control.publish(CLOCK_TOPIC, encode({"ts": iso(t), "speed": a.speed, "scenario": a.scenario, "paused": True}),
                                retain=True)
                time.sleep(0.25)
                if paused["on"]:
                    continue
            sim_now["t"] = t
            sc.fire_events(t)
            while not commands.empty():
                handle(*commands.get())
            fleet.step(t, dt)
            control.publish(CLOCK_TOPIC, encode({"ts": iso(t), "speed": a.speed, "scenario": a.scenario, "paused": False}),
                            retain=True)
            publish_state()
            if t.minute % 15 == 0:
                publish_forecasts()
            if t.minute < dt:  # once per simulated hour
                rain_text = ", ".join(f"{z} {v:.1f}" for z, v in fleet.world.rain_now.items())
                backlog = {g: gw.backlog() for g, gw in fleet.gateways.items()}
                log.info("%s rain mm/h: %s | backlog %s", iso(t), rain_text, backlog)
            dt = 1 if a.speed <= 120 else fleet.next_dt()
            t += timedelta(minutes=dt)
            # pace: simulated time advances `speed` times faster than real time
            target = clock["wall0"] + (t - clock["sim0"]).total_seconds() / a.speed
            delay = target - time.monotonic()
            if delay > 0:
                time.sleep(delay)
    except KeyboardInterrupt:
        log.info("stopped")
    finally:
        for g, gw in fleet.gateways.items():
            gw.uplink.publish(f"sca/v1/gateway/{g}/status", gw.offline_status(t), retain=True)
        time.sleep(0.5)
        for up in uplinks.values():
            up.close()
        control.close()
        for g, gw in fleet.gateways.items():
            log.info("%s stats: %s", g, json.dumps(gw.stats.as_dict()))


# ---------------------------------------------------------------------- backfill
def cmd_backfill(a: argparse.Namespace) -> None:
    reg = load_registry(a.registry)
    end = _utc_midnight(date.fromisoformat(a.end) if a.end else datetime.now(timezone.utc).date())
    start = end - timedelta(days=a.days)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    clock = {"t": start}
    sink = CsvUplink(str(out), lambda: clock["t"])

    # Random internet outages (about one every 3 weeks per gateway, 30 min - 8 h)
    rng = random.Random(a.seed)
    uplinks: dict[str, Uplink] = {}
    for gid in reg.gateways:
        outages, t = [], start
        while t < end:
            t += timedelta(days=rng.expovariate(1 / 21))
            outages.append(Outage(t, rng.uniform(30, 480)))
        uplinks[gid] = OutageUplink(sink, outages, lambda: clock["t"])

    sc = climate(reg, start, uplinks, a.seed)
    fleet = sc.fleet
    truth_fh = gzip.open(a.truth, "wt", newline="") if a.truth.endswith(".gz") else open(a.truth, "w", newline="")
    tw = csv.writer(truth_fh)
    tw.writerow(["ts", "sensor_id", "true_value", "blockage", "overflow", "burning", "rain_mm_h"])
    actions: list[tuple[str, str, str]] = []
    fleet.on_world_change = lambda kind, sid: actions.append((iso(clock["t"]), sid, kind))

    t0 = time.monotonic()
    last_day = None

    def on_step(t: datetime) -> None:
        nonlocal last_day
        clock["t"] = t
        if t.minute % 15 == 0:
            for r in fleet.world.truth():
                zone = reg.sensors[r.sensor_id].zone_id
                tw.writerow([
                    iso(r.ts), r.sensor_id, round(r.true_value, 2),
                    "" if r.blockage is None else round(r.blockage, 3),
                    "" if r.overflow is None else round(r.overflow, 2),
                    "" if r.burning is None else round(r.burning, 1),
                    fleet.world.rain_now[zone],
                ])
        if t.date() != last_day:
            last_day = t.date()
            if t.day == 1:
                log.info("backfill at %s (%d rows, %.0fs)", t.date(), sink.rows, time.monotonic() - t0)

    fleet.run(start, end, on_step)
    # flush anything still buffered at the end
    for gw in fleet.gateways.values():
        gw.uplink = sink
        gw.tick(end)
    sink.close()
    truth_fh.close()

    faults_path = Path(a.truth).with_name("faults.csv")
    with open(faults_path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["sensor_id", "kind", "start", "end"])
        for f in fleet.faults():
            w.writerow([f.sensor_id, f.kind, iso(f.start), iso(f.end) if f.end else ""])
    actions_path = Path(a.truth).with_name("actions.csv")
    with open(actions_path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["ts", "sensor_id", "action"])
        w.writerows(actions)

    stats = {g: gw.stats.as_dict() for g, gw in fleet.gateways.items()}
    radio = {g: {"sent": r.sent, "lost": r.lost} for g, r in fleet.radios.items()}
    summary = {"start": iso(start), "end": iso(end), "rows": sink.rows, "seconds": round(time.monotonic() - t0, 1),
               "gateways": stats, "radio": radio, "faults": len(fleet.faults())}
    Path(a.out).with_name("backfill-summary.json").write_text(json.dumps(summary, indent=2))
    log.info("done: %s", json.dumps({k: summary[k] for k in ("rows", "seconds", "faults")}))


# ---------------------------------------------------------------------- stress
def cmd_stress(a: argparse.Namespace) -> None:
    """Publish readings for N fake drain sensors as fast as the target rate needs.

    Sensors are named ``DL-ST-0001`` ... in zone ``stress``; the backend must
    have them registered (``make stress`` does this) or it will reject them.
    """
    tls = TlsConfig(a.tls_ca, a.tls_cert, a.tls_key) if a.tls_ca else None
    up = MqttUplink(f"stress-{random.randint(1000, 9999)}", a.mqtt_host, a.mqtt_port, tls)
    if not up.wait_connected(15):
        raise SystemExit("cannot reach broker")
    ids = [f"DL-ST-{i:04d}" for i in range(1, a.sensors + 1)]
    seq = dict.fromkeys(ids, 0)
    per_second = a.sensors * a.per_minute / 60.0
    total = int(per_second * 60 * a.minutes)
    log.info("publishing %d messages (%.0f per minute)", total, per_second * 60)
    t0 = time.monotonic()
    sent = 0
    while sent < total:
        sid = ids[sent % len(ids)]
        seq[sid] += 1
        now = datetime.now(timezone.utc)
        msg = reading_message(sensor_id=sid, sensor_type="drain", zone_id="stress", ts=now,
                              value=random.uniform(10, 60), battery=90, seq=seq[sid], gateway_id="GW-ST-01")
        up.publish(reading_topic("stress", "drain", sid), encode(msg))
        sent += 1
        ahead = sent / per_second - (time.monotonic() - t0)
        if ahead > 0:
            time.sleep(ahead)
    elapsed = time.monotonic() - t0
    time.sleep(2)
    up.close()
    print(json.dumps({"sent": sent, "seconds": round(elapsed, 1), "perMinute": round(sent / elapsed * 60)}))


# ---------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="sca-sim", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--registry", help="path to shared/registry.json")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    def mqtt_args(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--mqtt-host", default="localhost")
        sp.add_argument("--mqtt-port", type=int, default=1883)
        sp.add_argument("--tls-ca", help="CA file (AWS IoT: AmazonRootCA1.pem)")
        sp.add_argument("--tls-cert", help="device certificate")
        sp.add_argument("--tls-key", help="device private key")
        sp.add_argument("--tls-cert-dir", help="folder of per-device <id>.cert.pem and <id>.private.key "
                                               "(AWS IoT Core; used instead of --tls-cert/--tls-key)")

    r = sub.add_parser("run", help="stream live readings over MQTT")
    r.add_argument("--scenario", choices=list(SCENARIOS), default="storm-day")
    r.add_argument("--date", help="simulated day, YYYY-MM-DD (default: today, UTC)")
    r.add_argument("--from-hour", type=float, default=0.0, help="start this many hours into the day")
    r.add_argument("--hours", type=float, default=24.0)
    r.add_argument("--speed", type=float, default=60.0, help="60 = one simulated hour per real minute")
    r.add_argument("--outage", action="append", help="GW-MK-01@15:20+40 (repeatable)")
    r.add_argument("--seed", type=int, default=7)
    mqtt_args(r)
    r.set_defaults(func=cmd_run)

    b = sub.add_parser("backfill", help="generate months of history to CSV (for ML training)")
    b.add_argument("--days", type=int, default=365)
    b.add_argument("--end", help="last day (exclusive), YYYY-MM-DD (default: today)")
    b.add_argument("--out", default="data/history.csv.gz")
    b.add_argument("--truth", default="data/truth.csv.gz")
    b.add_argument("--seed", type=int, default=7)
    b.set_defaults(func=cmd_backfill)

    s = sub.add_parser("stress", help="load test the pipeline")
    s.add_argument("--sensors", type=int, default=2000)
    s.add_argument("--per-minute", type=float, default=1.0)
    s.add_argument("--minutes", type=float, default=3.0)
    mqtt_args(s)
    s.set_defaults(func=cmd_stress)

    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    a.func(a)


if __name__ == "__main__":
    main()
