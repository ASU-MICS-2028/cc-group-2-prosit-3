"""The edge gateway (a Raspberry Pi with a LoRa radio, in a real deployment).

It sits in each pilot zone, hears every sensor there over LoRaWAN, and
forwards readings to the cloud over MQTT. It does useful work *at the edge*
so the system copes with Accra's real constraints (patchy internet, data costs,
power cuts):

1. **Validation** - drops physically impossible values (a drain at 140%).
2. **Duplicate filter** - the same packet heard twice is sent once (by ``seq``).
3. **Report by exception** - slow-changing readings (bins, drains in dry
   weather) are only forwarded when they change, plus a heartbeat. This cuts
   bandwidth a lot when nothing is happening.
4. **Storm mode** - when its rain gauge passes 10 mm/h, the gateway tells drain
   sensors to measure every minute instead of every 5. It switches back only
   after the rain stays below 5 mm/h for 30 minutes (hysteresis, so it does
   not flip on and off in a patchy storm).
5. **Store and forward** - if the internet drops, messages go into a local
   SQLite buffer (up to 24 hours) and are replayed when it returns, marked
   ``"buffered": true``. Live messages go first; the backlog trickles out after.
6. **Local alarm** - if a drain reaches the "act now" level while the cloud is
   unreachable, the gateway raises an alarm on its own (in reality: a siren or
   a GSM text to the ward officer), because waiting for the internet during a
   flood is not acceptable.
"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .devices import Packet
from .messages import (
    VALID_RANGE, encode, gateway_status_topic, iso, reading_message, reading_topic,
    status_message, status_topic,
)
from .uplink import Uplink

log = logging.getLogger(__name__)

STORM_ON_MM_H = 10.0
STORM_OFF_MM_H = 5.0
STORM_OFF_AFTER = timedelta(minutes=30)
DRAIN_ACT_NOW = 80.0
BUFFER_MAX_AGE = timedelta(hours=24)
REPLAY_PER_TICK = 500  # backlog messages sent per simulated minute once back online
STATUS_EVERY = timedelta(minutes=5)

# Report-by-exception: forward when the value moved at least this much, or the
# heartbeat is due. Drains in storm mode and air (noisy, health-relevant) are
# always forwarded. A dry rain gauge reading 0.0 all day sends one message per
# heartbeat instead of one every 5 minutes.
DEADBAND = {"bin": 2.0, "drain": 2.0, "rain": 0.2}
HEARTBEAT = timedelta(minutes=30)


@dataclass
class GatewayStats:
    received: int = 0
    forwarded: int = 0
    suppressed: int = 0
    invalid: int = 0
    duplicates: int = 0
    buffered: int = 0
    replayed: int = 0
    dropped_old: int = 0
    bytes_in: int = 0
    bytes_out: int = 0
    local_alarms: int = 0
    radio_lost: int = 0  # packets missing from sensors' frame counters (seq gaps on the radio)

    def as_dict(self) -> dict[str, int]:
        return dict(self.__dict__)


@dataclass
class _Last:
    value: float | None
    at: datetime


@dataclass
class EdgeGateway:
    gateway_id: str
    zone_id: str
    uplink: Uplink
    downlink: Callable[[str, int], None]  # (sensor_id, interval_min): send a command to a sensor
    buffer_path: str = ":memory:"
    report_by_exception: bool = True
    stats: GatewayStats = field(default_factory=GatewayStats)
    storm_mode: bool = False
    alarms: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._db = sqlite3.connect(self.buffer_path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY, ts TEXT, topic TEXT, payload BLOB)"
        )
        self._last_sent: dict[str, _Last] = {}
        self._last_seq: dict[str, int] = {}
        self._calm_since: datetime | None = None
        self._last_status: datetime | None = None
        self._was_connected = True
        self._drain_sensors: set[str] = set()

    # ------------------------------------------------------------------ radio in
    def on_packet(self, pk: Packet, now: datetime) -> None:
        s = pk.sensor
        self.stats.received += 1
        self.stats.bytes_in += 24  # a LoRa payload is ~24 bytes of binary
        if s.type == "drain":
            self._drain_sensors.add(s.id)

        last = self._last_seq.get(s.id)
        if last == pk.seq:
            self.stats.duplicates += 1
            return
        if last is not None and 0 < pk.seq - last - 1 < 1000:
            # Every packet (reading or status) bumps the counter, so a jump means
            # packets were lost on the radio. Measured here because the gateway
            # sees every frame; the cloud only sees what the gateway forwards.
            self.stats.radio_lost += pk.seq - last - 1
        self._last_seq[s.id] = pk.seq

        if pk.kind == "status":
            msg = status_message(
                sensor_id=s.id, sensor_type=s.type, zone_id=s.zone_id, ts=pk.ts, battery=pk.battery,
                rssi=pk.rssi, interval_min=pk.interval_min, gateway_id=self.gateway_id,
            )
            self._send(status_topic(s.zone_id, s.type, s.id), msg, now)
            return

        lo, hi = VALID_RANGE[s.type]
        if pk.value is None or not (lo <= pk.value <= hi):
            self.stats.invalid += 1
            return

        if s.type == "rain":
            self._update_storm_mode(pk.value, now)
        if s.type == "drain" and pk.value >= DRAIN_ACT_NOW and not self.uplink.connected:
            self._local_alarm(pk, now)

        if self._suppress(pk):
            self.stats.suppressed += 1
            return
        self._last_sent[s.id] = _Last(pk.value, pk.ts)
        msg = reading_message(
            sensor_id=s.id, sensor_type=s.type, zone_id=s.zone_id, ts=pk.ts, value=pk.value,
            battery=pk.battery, seq=pk.seq, gateway_id=self.gateway_id,
        )
        self._send(reading_topic(s.zone_id, s.type, s.id), msg, now)

    def _suppress(self, pk: Packet) -> bool:
        if not self.report_by_exception:
            return False
        band = DEADBAND.get(pk.sensor.type)
        if band is None or (pk.sensor.type == "drain" and self.storm_mode):
            return False
        last = self._last_sent.get(pk.sensor.id)
        if last is None or last.value is None or pk.ts - last.at >= HEARTBEAT:
            return False
        return abs(pk.value - last.value) < band  # type: ignore[operator]

    # ------------------------------------------------------------------ edge logic
    def _update_storm_mode(self, rain_mm_h: float, now: datetime) -> None:
        if not self.storm_mode and rain_mm_h >= STORM_ON_MM_H:
            self.storm_mode, self._calm_since = True, None
            log.info("%s storm mode ON (rain %.1f mm/h)", self.gateway_id, rain_mm_h)
            for sid in self._drain_sensors:
                self.downlink(sid, 1)
        elif self.storm_mode:
            if rain_mm_h < STORM_OFF_MM_H:
                self._calm_since = self._calm_since or now
                if now - self._calm_since >= STORM_OFF_AFTER:
                    self.storm_mode = False
                    log.info("%s storm mode OFF", self.gateway_id)
                    for sid in self._drain_sensors:
                        self.downlink(sid, 5)
            else:
                self._calm_since = None

    def _local_alarm(self, pk: Packet, now: datetime) -> None:
        recent = [a for a in self.alarms if a["sensorId"] == pk.sensor.id and a["at"] > now - timedelta(minutes=30)]
        if recent:
            return
        alarm = {"sensorId": pk.sensor.id, "value": round(pk.value or 0, 1), "at": now}
        self.alarms.append(alarm)
        self.stats.local_alarms += 1
        log.warning("%s LOCAL ALARM (cloud unreachable): %s at %.0f%%", self.gateway_id, pk.sensor.id, pk.value)

    # ------------------------------------------------------------------ uplink out
    def _send(self, topic: str, msg: dict, now: datetime) -> None:
        payload = encode(msg)
        if self.uplink.publish(topic, payload):
            self.stats.forwarded += 1
            self.stats.bytes_out += len(payload)
            return
        msg["buffered"] = True if "value" in msg else msg.get("buffered", False)
        self._db.execute(
            "INSERT INTO outbox (ts, topic, payload) VALUES (?, ?, ?)", (iso(now), topic, encode(msg))
        )
        self.stats.buffered += 1

    def tick(self, now: datetime) -> None:
        """Called once per simulated minute: replay backlog, expire old data, send status."""
        connected = self.uplink.connected
        if connected and not self._was_connected:
            log.info("%s back online, %d messages waiting", self.gateway_id, self.backlog())
        self._was_connected = connected

        self._db.execute("DELETE FROM outbox WHERE ts < ?", (iso(now - BUFFER_MAX_AGE),))
        self.stats.dropped_old += self._db.execute("SELECT changes()").fetchone()[0]

        if connected:
            rows = self._db.execute(
                "SELECT id, topic, payload FROM outbox ORDER BY id LIMIT ?", (REPLAY_PER_TICK,)
            ).fetchall()
            sent = []
            for row_id, topic, payload in rows:
                if not self.uplink.publish(topic, payload):
                    break
                sent.append((row_id,))
                self.stats.replayed += 1
                self.stats.bytes_out += len(payload)
            self._db.executemany("DELETE FROM outbox WHERE id = ?", sent)

        if self._last_status is None or now - self._last_status >= STATUS_EVERY:
            self._last_status = now
            self.uplink.publish(gateway_status_topic(self.gateway_id), encode(self.status(now)), retain=True)

    def backlog(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def status(self, now: datetime) -> dict:
        return {
            "v": 1,
            "gatewayId": self.gateway_id,
            "zoneId": self.zone_id,
            "ts": iso(now),
            "online": True,
            "stormMode": self.storm_mode,
            "backlog": self.backlog(),
            "localAlarms": [
                {"sensorId": a["sensorId"], "value": a["value"], "at": iso(a["at"])} for a in self.alarms[-5:]
            ],
            "stats": self.stats.as_dict(),
            "simulated": True,
        }

    def offline_status(self, now: datetime) -> bytes:
        """Payload used as the MQTT last will and on clean shutdown."""
        return encode({"v": 1, "gatewayId": self.gateway_id, "zoneId": self.zone_id, "ts": iso(now),
                       "online": False, "simulated": True})
