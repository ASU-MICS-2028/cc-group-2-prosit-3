from datetime import date, datetime, timedelta, timezone

import numpy as np
import pytest

from sca_sim.devices import Device, Packet
from sca_sim.gateway import EdgeGateway
from sca_sim.messages import parse_iso
from sca_sim.radio import LoRaLink
from sca_sim.registry import load_registry
from sca_sim.scenarios import storm_day
from sca_sim.uplink import MemoryUplink
from sca_sim.weather import ClimateRain, StormDayRain
from sca_sim.world import World

T0 = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
REG = load_registry()


def gateway(uplink=None, rbe=True):
    commands = []
    gw = EdgeGateway("GW-MK-01", "makola", uplink or MemoryUplink(),
                     downlink=lambda sid, m: commands.append((sid, m)), report_by_exception=rbe)
    return gw, commands


def pk(sensor_id, value, t, seq, kind="reading"):
    return Packet(REG.sensors[sensor_id], t, value, 80.0, seq, kind)


# ------------------------------------------------------------------ message contract
def test_reading_message_follows_data_contract():
    up = MemoryUplink()
    gw, _ = gateway(up)
    gw.on_packet(pk("DL-MK-02", 89.04, T0, 1), T0)
    topic, msg = up.messages[0]
    assert topic == "sca/v1/makola/drain/DL-MK-02/reading"
    assert set(msg) == {"v", "sensorId", "type", "zoneId", "ts", "value", "unit", "battery", "seq",
                        "gatewayId", "buffered", "simulated"}
    assert msg["ts"] == "2026-12-05T12:00:00Z" and msg["value"] == 89.0 and msg["unit"] == "percent"
    assert msg["simulated"] is True and msg["buffered"] is False


# ------------------------------------------------------------------ edge processing
def test_invalid_and_duplicate_packets_are_dropped():
    up = MemoryUplink()
    gw, _ = gateway(up)
    gw.on_packet(pk("DL-MK-02", 140.0, T0, 1), T0)  # impossible
    gw.on_packet(pk("DL-MK-02", 40.0, T0, 2), T0)
    gw.on_packet(pk("DL-MK-02", 40.0, T0, 2), T0)  # same seq heard twice
    assert len(up.messages) == 1
    assert gw.stats.invalid == 1 and gw.stats.duplicates == 1


def test_report_by_exception_suppresses_unchanged_bins_until_heartbeat():
    up = MemoryUplink()
    gw, _ = gateway(up)
    gw.on_packet(pk("BF-MK-01", 40.0, T0, 1), T0)
    gw.on_packet(pk("BF-MK-01", 40.5, T0 + timedelta(minutes=15), 2), T0)  # tiny change
    gw.on_packet(pk("BF-MK-01", 45.0, T0 + timedelta(minutes=30), 3), T0)  # real change
    gw.on_packet(pk("BF-MK-01", 45.0, T0 + timedelta(minutes=60), 4), T0)  # heartbeat due
    assert [m["value"] for _, m in up.messages] == [40.0, 45.0, 45.0]
    assert gw.stats.suppressed == 1


def test_storm_mode_has_hysteresis():
    gw, commands = gateway()
    gw.on_packet(pk("DL-MK-02", 30.0, T0, 1), T0)  # gateway learns which sensors are drains
    gw.on_packet(pk("RG-MK-01", 12.0, T0, 2), T0)
    assert gw.storm_mode and ("DL-MK-02", 1) in commands
    gw.on_packet(pk("RG-MK-01", 7.0, T0 + timedelta(minutes=5), 3), T0)  # between thresholds: stay on
    gw.on_packet(pk("RG-MK-01", 3.0, T0 + timedelta(minutes=10), 4), T0 + timedelta(minutes=10))
    assert gw.storm_mode  # calm, but not for 30 minutes yet
    gw.on_packet(pk("RG-MK-01", 2.0, T0 + timedelta(minutes=45), 5), T0 + timedelta(minutes=45))
    assert not gw.storm_mode and ("DL-MK-02", 5) in commands


def test_store_and_forward_replays_backlog_marked_buffered():
    up = MemoryUplink()
    gw, _ = gateway(up)
    up.online = False
    for i in range(5):
        gw.on_packet(pk("DL-MK-02", 30.0 + 5 * i, T0 + timedelta(minutes=i), i + 1), T0 + timedelta(minutes=i))
    assert gw.backlog() == 5 and not up.messages
    up.online = True
    gw.tick(T0 + timedelta(minutes=10))
    readings = [m for t, m in up.messages if t.endswith("/reading")]
    assert [m["value"] for m in readings] == [30.0, 35.0, 40.0, 45.0, 50.0]  # in order
    assert all(m["buffered"] for m in readings)
    assert gw.backlog() == 0


def test_local_alarm_only_when_cloud_unreachable():
    up = MemoryUplink()
    gw, _ = gateway(up)
    gw.on_packet(pk("DL-MK-02", 85.0, T0, 1), T0)
    assert gw.stats.local_alarms == 0  # the cloud will handle it
    up.online = False
    gw.on_packet(pk("DL-MK-02", 86.0, T0, 2), T0)
    gw.on_packet(pk("DL-MK-02", 87.0, T0 + timedelta(minutes=1), 3), T0)  # no repeat within 30 min
    assert gw.stats.local_alarms == 1


def test_buffer_drops_messages_older_than_24_hours():
    up = MemoryUplink()
    gw, _ = gateway(up)
    up.online = False
    gw.on_packet(pk("DL-MK-02", 50.0, T0, 1), T0)
    gw.tick(T0 + timedelta(hours=25))
    assert gw.backlog() == 0 and gw.stats.dropped_old == 1


# ------------------------------------------------------------------ radio
def test_collisions_grow_with_traffic():
    link = LoRaLink(np.random.default_rng(1), base_loss=0.0)
    few = [pk("DL-MK-02", 1.0, T0, i) for i in range(20)]
    link.transmit(few, T0)
    assert link.survival_probability() > 0.99
    many = [pk("DL-MK-02", 1.0, T0, i) for i in range(5000)]
    link.transmit(many, T0)
    assert link.survival_probability() < 0.5


# ------------------------------------------------------------------ world: cause and effect
def run_world(world, hours, start=T0):
    t = start
    for _ in range(int(hours * 60)):
        world.step(t, 1)
        t += timedelta(minutes=1)
    return t


def test_blocked_drains_flood_higher_in_the_same_storm():
    day = T0.date()
    clear = World(REG, StormDayRain(day), initial_blockage={"makola": 0.05, "east-legon": 0.05}, burning_enabled=False)
    blocked = World(REG, StormDayRain(day), initial_blockage={"makola": 0.8, "east-legon": 0.8}, burning_enabled=False)
    peak = {}
    for name, w in (("clear", clear), ("blocked", blocked)):
        t, best = datetime(2026, 12, 5, 13, tzinfo=timezone.utc), 0.0
        for _ in range(5 * 60):
            w.step(t, 1)
            best = max(best, w.true_value("DL-MK-02"))
            t += timedelta(minutes=1)
        peak[name] = best
    assert peak["blocked"] > peak["clear"] + 15


def test_rain_washes_the_air():
    day = T0.date()
    w = World(REG, StormDayRain(day), seed=3, burning_enabled=False)
    run_world(w, 1, datetime(2026, 12, 5, 12, tzinfo=timezone.utc))
    before = w.true_value("AQ-EL-01")
    run_world(w, 3.5, datetime(2026, 12, 5, 13, tzinfo=timezone.utc))
    assert w.true_value("AQ-EL-01") < before


def test_storm_day_floods_makola_but_not_east_legon():
    ups = {g: MemoryUplink() for g in REG.gateways}
    sc = storm_day(REG, date(2026, 12, 5), ups)
    t, peak = sc.start, {}
    for _ in range(24 * 60):
        sc.fire_events(t)
        sc.fleet.step(t, 1)
        for d in sc.fleet.world.drain_ids:
            peak[d] = max(peak.get(d, 0), sc.fleet.world.true_value(d))
        t += timedelta(minutes=1)
    assert peak["DL-MK-02"] >= 100  # overflowing
    assert max(v for k, v in peak.items() if "-EL-" in k) < 80
    # BF-EL-04's battery dies at 15:08: no readings after that
    last = [parse_iso(m["ts"]) for tp, m in ups["GW-EL-01"].messages if "BF-EL-04/reading" in tp][-1]
    assert last < datetime(2026, 12, 5, 15, 8, tzinfo=timezone.utc)
    # storm mode made drains report every minute at the peak
    peak_hour = [m for tp, m in ups["GW-MK-01"].messages
                 if "DL-MK-02/reading" in tp and m["ts"].startswith("2026-12-05T15:")]
    assert len(peak_hour) >= 50


def test_climate_rain_is_repeatable_and_seasonal():
    a, b = ClimateRain(["makola"], seed=11), ClimateRain(["makola"], seed=11)
    june = [a.storms_on(date(2026, 6, d)) for d in range(1, 31)]
    jan = [a.storms_on(date(2026, 1, d)) for d in range(1, 31)]
    assert [len(x) for x in june] == [len(b.storms_on(date(2026, 6, d))) for d in range(1, 31)]
    assert sum(map(len, june)) > sum(map(len, jan))


# ------------------------------------------------------------------ devices
def test_stuck_sensor_repeats_its_value():
    w = World(REG, StormDayRain(T0.date()), burning_enabled=False)
    w.step(T0, 1)
    dev = Device(REG.sensors["DL-MK-02"], np.random.default_rng(0))
    dev.start_fault("stuck", T0, 10, w)
    values = []
    t = T0
    for _ in range(60):
        w.step(t, 1)
        values += [p.value for p in dev.tick(t, w, 1) if p.kind == "reading"]
        t += timedelta(minutes=1)
    assert len(set(values)) == 1


@pytest.mark.parametrize("kind", ["spike", "dropout", "drift"])
def test_faults_are_logged_for_ground_truth(kind):
    w = World(REG, StormDayRain(T0.date()))
    dev = Device(REG.sensors["DL-MK-02"], np.random.default_rng(0))
    dev.start_fault(kind, T0, 2 if kind != "spike" else 0, w)
    assert dev.faults_log[-1].kind == kind


# ------------------------------------------------------------------ demo controls
def test_weather_modes_hold_and_release_the_rain():
    from sca_sim.weather import WithExtraStorms

    day = T0.date()
    src = WithExtraStorms(StormDayRain(day))
    t = datetime(2026, 12, 5, 15, 30, tzinfo=timezone.utc)  # inside the scripted storm
    natural = src.rain("makola", t)
    src.set_mode("makola", "dry")
    assert src.rain("makola", t) == 0.0 and src.mode("makola") == "dry"
    src.set_mode("makola", "downpour")
    assert src.rain("makola", t) > 30
    src.set_mode("east-legon", "rain")
    assert 5 < src.rain("east-legon", t) < 20
    src.set_mode("makola", "natural")
    assert src.rain("makola", t) == natural and src.mode("makola") == "natural"


def test_heavy_use_fills_bins_faster_in_that_zone_only():
    def fill_after(boost):
        w = World(REG, StormDayRain(T0.date()), burning_enabled=False)
        if boost:
            w.fill_boost["makola"] = 60.0
        t = T0
        for _ in range(60):
            w.step(t, 1)
            t += timedelta(minutes=1)
        return w.true_value("BF-MK-01"), w.true_value("BF-EL-02")

    (mk_normal, el_normal), (mk_heavy, el_heavy) = fill_after(False), fill_after(True)
    assert mk_heavy > mk_normal + 50
    assert el_heavy == pytest.approx(el_normal)


def test_emptied_bin_reports_its_new_level_on_the_next_tick():
    from sca_sim.fleet import Fleet

    w = World(REG, StormDayRain(T0.date()), burning_enabled=False)
    up = {g: MemoryUplink() for g in REG.gateways}
    fleet = Fleet(REG, w, up, seed=3, random_faults=False)
    t = T0
    for _ in range(20):  # let every device take its first reading
        fleet.step(t, 1)
        t += timedelta(minutes=1)
    w.b_fill[w._b_index["BF-MK-01"]] = 100.0
    fleet.devices["BF-MK-01"].next_sample = t + timedelta(minutes=14)  # next timed reading is far away
    n = len(up["GW-MK-01"].messages)
    fleet.empty_bin("BF-MK-01")
    fleet.step(t, 1)
    new = [m for topic, m in up["GW-MK-01"].messages[n:] if topic.endswith("BF-MK-01/reading")]
    assert new and new[-1]["value"] < 10
