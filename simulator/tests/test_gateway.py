import io
import json
from datetime import UTC, datetime, timedelta

from sca_core.messages import parse_reading

from sca_sim.gateway import Gateway
from sca_sim.run import Outage, simulate
from sca_sim.transports import PrintTransport

DAY = datetime(2026, 11, 24, 0, 0, tzinfo=UTC)


class Collect:
    def __init__(self):
        self.sent = []

    def send(self, gateway_id, messages, now):
        self.sent.extend(messages)

    def close(self):
        pass


def run(hours, **kw):
    c = Collect()
    gws = simulate(c, DAY, DAY + timedelta(hours=hours), log=lambda m: None, **kw)
    return c.sent, gws


def by_sensor(sent, sid):
    return [p for _, p in sent if p["sensorId"] == sid]


def test_every_message_meets_the_contract():
    sent, _ = run(3)
    assert sent
    for topic, payload in sent:
        parse_reading(topic, payload)


def test_normal_cadence():
    sent, _ = run(1)
    assert len(by_sensor(sent, "DL-MK-02")) == 13  # 00:00 to 01:00 every 5 min
    assert len(by_sensor(sent, "BF-MK-02")) == 5  # every 15 min
    assert len(by_sensor(sent, "AQ-MK-02")) == 7  # every 10 min


def test_seq_counts_up_without_gaps():
    sent, _ = run(2)
    seqs = [p["seq"] for p in by_sensor(sent, "DL-EL-01")]
    assert seqs == list(range(1, len(seqs) + 1))


def test_storm_mode_from_the_rain_gauge():
    sent, _ = run(16)
    times = [p["ts"] for p in by_sensor(sent, "DL-MK-02")]
    assert "2026-11-24T15:01:00Z" in times and "2026-11-24T15:02:00Z" in times  # storm: every minute
    assert "2026-11-24T08:01:00Z" not in times  # dry: every 5 minutes


def test_outage_buffers_then_sends_in_order():
    outage = Outage.parse("makola@14:30-15:10")
    sent, gws = run(16, outages=[outage])
    mk = by_sensor(sent, "DL-MK-02")
    during = [p for p in mk if "2026-11-24T14:30:00Z" <= p["ts"] < "2026-11-24T15:10:00Z"]
    assert during and all(p["buffered"] for p in during)
    # They arrive after the outage, oldest first, and seq still has no gaps.
    assert [p["ts"] for p in during] == sorted(p["ts"] for p in during)
    assert [p["seq"] for p in mk] == list(range(1, len(mk) + 1))
    # East Legon is not affected.
    assert not any(p["buffered"] for p in by_sensor(sent, "DL-EL-01"))
    makola = next(g for g in gws if g.zone_id == "makola")
    assert len(makola.buffer) == 0


def test_local_alarm_when_cloud_is_unreachable():
    logs = []
    c = Collect()
    simulate(c, DAY, DAY + timedelta(hours=17), outages=[Outage.parse("makola@15:00-17:00")], log=logs.append)
    alarms = [m for m in logs if "LOCAL ALARM" in m]
    assert alarms and all("uplink down" in m for m in alarms)
    assert len(alarms) == len({m.split()[3] for m in alarms})  # once per sensor per outage


def test_buffer_keeps_24_hours():
    g = Gateway.for_zone("makola", DAY)
    g.set_uplink(False)
    for minute in range(0, 26 * 60, 5):
        g.step(DAY + timedelta(minutes=minute))
    assert g.dropped > 0
    oldest = datetime.fromisoformat(g.buffer[0][1]["ts"])
    assert DAY + timedelta(hours=26) - oldest <= timedelta(hours=24, minutes=5)


def test_impossible_values_become_null():
    g = Gateway.for_zone("makola", DAY, value_fn=lambda s, t: 130.0)
    msgs = g.step(DAY)
    drains = [p for _, p in msgs if p["type"] == "drain"]
    assert drains and all(p["value"] is None for p in drains)


def test_silent_sensor_sends_nothing():
    sent, _ = run(1, silent=("BF-EL-04",))
    assert by_sensor(sent, "BF-EL-04") == []


def test_print_transport_writes_json_lines():
    out = io.StringIO()
    PrintTransport(out).send("GW-MK-01", [("t", {"a": 1})], DAY)
    assert json.loads(out.getvalue()) == {"topic": "t", "payload": {"a": 1}}
