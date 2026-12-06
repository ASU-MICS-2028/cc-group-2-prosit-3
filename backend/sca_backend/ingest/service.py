"""The ingest service: MQTT broker -> validation -> batched writes to PostgreSQL.

Locally this one process plays the part of three AWS services:

    AWS:    IoT Core rule  ->  Kinesis Data Stream  ->  Lambda (batch)  ->  RDS
    Local:  Mosquitto      ->  in-memory queue       ->  writer thread   ->  PostgreSQL

Reliability, end to end:

* **Persistent MQTT session** (``clean_start=False``): if this service is down,
  the broker keeps QoS 1 messages for it and delivers them when it is back.
* **Manual acknowledgement**: a message is only acknowledged to the broker
  *after* its batch is committed to the database. If we crash in between, the
  broker re-delivers it, and the primary key turns the second copy into a
  no-op. Result: at-least-once delivery, exactly-once storage.
* **Shared subscription** (``$share/ingest/...``): start two or more copies of
  this service and the broker splits the messages between them (scaling out).
"""
from __future__ import annotations

import json
import logging
import queue
import signal
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import paho.mqtt.client as mqtt
import psycopg
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties
from psycopg.rows import dict_row

from ..clock import Clock
from ..config import Settings
from .validate import Invalid, SensorInfo, parse_reading, parse_status
from .writer import Batch, record_metrics, write_batch

log = logging.getLogger(__name__)

SUBSCRIPTIONS = [
    ("$share/ingest/sca/v1/+/+/+/reading", 1),
    ("$share/ingest/sca/v1/+/+/+/status", 1),
    ("$share/ingest/sca/v1/gateway/+/status", 1),
    ("$share/ingest/sca/v1/+/forecast", 1),
    ("sca/v1/sim/clock", 0),
]


@dataclass
class Incoming:
    topic: str
    payload: bytes
    mid: int
    qos: int
    at: float  # time.monotonic() when it arrived


class IngestService:
    def __init__(self, settings: Settings, clock: Clock | None = None, client_id: str = "ingest-1"):
        self.s = settings
        self.clock = clock or Clock(settings.clock)
        self.q: queue.Queue[Incoming] = queue.Queue(maxsize=100_000)
        self._stop = threading.Event()
        self._sensors: dict[str, SensorInfo] = {}
        self._sensors_loaded = float("-inf")
        self.totals = {"received": 0, "inserted": 0, "duplicates": 0, "rejected": 0}
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=client_id,
            protocol=mqtt.MQTTv5, manual_ack=True,
        )
        if settings.mqtt_tls_ca:
            self.client.tls_set(ca_certs=settings.mqtt_tls_ca, certfile=settings.mqtt_tls_cert,
                                keyfile=settings.mqtt_tls_key)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_disconnect = lambda *a: log.warning("MQTT disconnected; reconnecting")
        self.client.reconnect_delay_set(1, 30)

    # ------------------------------------------------------------------ MQTT side
    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:  # noqa: ANN001
        if reason_code.is_failure:
            log.error("MQTT connect failed: %s", reason_code)
            return
        log.info("connected to MQTT %s:%s", self.s.mqtt_host, self.s.mqtt_port)
        client.subscribe(SUBSCRIPTIONS)

    def _on_message(self, client, userdata, msg) -> None:  # noqa: ANN001
        # Runs on the network thread: do nothing slow here, just hand over.
        self.q.put(Incoming(msg.topic, msg.payload, msg.mid, msg.qos, time.monotonic()))

    # ------------------------------------------------------------------ registry
    def _refresh_sensors(self, conn: psycopg.Connection, force: bool = False) -> None:
        age = time.monotonic() - self._sensors_loaded
        if age < (5 if force else 60):  # forced refreshes are rate-limited too
            return
        rows = conn.execute("SELECT sensor_id, type, zone_id, gateway_id FROM sensors").fetchall()
        self._sensors = {r["sensor_id"]: SensorInfo(r["sensor_id"], r["type"], r["zone_id"], r["gateway_id"])
                         for r in rows}
        self._sensors_loaded = time.monotonic()

    # ------------------------------------------------------------------ batching
    def _collect(self) -> list[Incoming]:
        """Wait for the first message, then gather more until the batch is full or time is up."""
        try:
            first = self.q.get(timeout=0.5)
        except queue.Empty:
            return []
        items = [first]
        deadline = time.monotonic() + self.s.batch_wait_ms / 1000
        while len(items) < self.s.batch_size:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            try:
                items.append(self.q.get(timeout=left))
            except queue.Empty:
                break
        return items

    def classify(self, items: list[Incoming], now: datetime | tuple[datetime, ...]) -> Batch:
        b = Batch(received=len(items))
        for it in items:
            t = it.topic
            try:
                if t == "sca/v1/sim/clock":
                    msg = json.loads(it.payload)
                    ts = datetime.fromisoformat(msg["ts"].replace("Z", "+00:00"))
                    b.clock = {"ts": ts, "speed": float(msg.get("speed", 1.0)), "scenario": msg.get("scenario")}
                    self.clock.set_sim(ts, b.clock["speed"])
                elif t.endswith("/forecast") and len(t.split("/")) == 4:
                    f = json.loads(it.payload)
                    if f.get("zoneId") != t.split("/")[2]:
                        raise Invalid("payload does not match topic")
                    b.forecasts.append({
                        "zone_id": f["zoneId"],
                        "issued_at": datetime.fromisoformat(f["issuedAt"].replace("Z", "+00:00")),
                        "rain_2h_mm": float(f["rain2hMm"]), "rain_6h_mm": float(f["rain6hMm"]),
                        "source": str(f.get("source", "unknown"))[:60],
                    })
                elif t.startswith("sca/v1/gateway/"):
                    g = json.loads(it.payload)
                    if g.get("gatewayId") != t.split("/")[3]:
                        raise Invalid("payload does not match topic")
                    b.gateways.append(g)
                elif t.endswith("/reading"):
                    b.readings.append(parse_reading(t, it.payload, self._sensors, now))
                elif t.endswith("/status"):
                    b.statuses.append(parse_status(t, it.payload, self._sensors, now))
            except (Invalid, ValueError, KeyError, TypeError) as e:
                b.rejected.append((t, str(e)[:200], it.payload.decode(errors="replace")[:2000]))
        return b

    def process(self, conn: psycopg.Connection, items: list[Incoming]) -> None:
        self._refresh_sensors(conn)
        # if a reading names a sensor we have never seen, re-read the registry once
        if any(it.topic.endswith(("/reading", "/status")) and len(it.topic.split("/")) == 6
               and it.topic.split("/")[4] not in self._sensors for it in items):
            self._refresh_sensors(conn, force=True)
        b = self.classify(items, self.clock.plausible_times())
        res = write_batch(conn, b, self.clock.now())
        lag_ms = int((time.monotonic() - min(it.at for it in items)) * 1000)
        minute = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        with conn.transaction():
            record_metrics(conn, minute, b.received, res, len(b.rejected), lag_ms)
        for k, v in (("received", b.received), ("inserted", res.inserted),
                     ("duplicates", res.duplicates), ("rejected", len(b.rejected))):
            self.totals[k] += v
        # Only now is it safe to tell the broker we have these messages.
        for it in items:
            if it.qos > 0:
                self.client.ack(it.mid, it.qos)

    # ------------------------------------------------------------------ main loop
    def run(self) -> None:
        props = Properties(PacketTypes.CONNECT)
        props.SessionExpiryInterval = 3600  # broker keeps our queue for an hour if we're down
        self.client.connect_async(self.s.mqtt_host, self.s.mqtt_port, keepalive=30,
                                  clean_start=False, properties=props)
        self.client.loop_start()
        signal.signal(signal.SIGTERM, lambda *_: self._stop.set())
        last_log = time.monotonic()
        conn: psycopg.Connection | None = None
        try:
            while not self._stop.is_set():
                items = self._collect()
                if not items:
                    continue
                while not self._stop.is_set():
                    try:
                        if conn is None or conn.closed:
                            conn = psycopg.connect(self.s.database_url, row_factory=dict_row, autocommit=True)
                        self.process(conn, items)
                        break
                    except psycopg.OperationalError as e:  # database down: keep trying, never ack
                        log.error("database unavailable (%s); retrying in 2 s", e)
                        conn = None
                        time.sleep(2)
                    except psycopg.DatabaseError as e:
                        # A batch the database refuses (a bug, not an outage). Park it in the
                        # dead-letter table and move on, rather than retrying it forever.
                        log.exception("batch refused by the database; moving it to rejected_messages")
                        self._dead_letter(conn, items, f"database error: {e}"[:200])
                        break
                if time.monotonic() - last_log > 30:
                    last_log = time.monotonic()
                    log.info("totals %s, queue %d", self.totals, self.q.qsize())
        except KeyboardInterrupt:
            pass
        finally:
            self.client.loop_stop()
            self.client.disconnect()
            if conn is not None:
                conn.close()
            log.info("stopped; totals %s", self.totals)

    def _dead_letter(self, conn: psycopg.Connection | None, items: list[Incoming], reason: str) -> None:
        if conn is not None and not conn.closed:
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO rejected_messages (topic, reason, payload) VALUES (%s, %s, %s)",
                    [(it.topic, reason, it.payload.decode(errors="replace")[:2000]) for it in items],
                )
        self.totals["rejected"] += len(items)
        for it in items:
            if it.qos > 0:
                self.client.ack(it.mid, it.qos)

    def stop(self) -> None:
        self._stop.set()


def load_history(database_url: str, csv_path: str) -> int:
    """Bulk-load a back-filled history CSV (from ``sca-sim backfill``) into readings."""
    import gzip

    opener = gzip.open if csv_path.endswith(".gz") else open
    with psycopg.connect(database_url) as conn, conn.transaction():
        conn.execute("CREATE TEMP TABLE tmp_hist (LIKE readings INCLUDING DEFAULTS) ON COMMIT DROP")
        with conn.cursor() as cur, opener(csv_path, "rb") as fh:
            with cur.copy("COPY tmp_hist (sensor_id, ts, value, battery, seq, buffered, simulated, received_at) "
                          "FROM STDIN WITH (FORMAT csv, HEADER true)") as cp:
                while chunk := fh.read(1 << 20):
                    cp.write(chunk)
        n = conn.execute(
            "INSERT INTO readings SELECT * FROM tmp_hist ON CONFLICT (sensor_id, ts) DO NOTHING"
        ).rowcount
        conn.execute(
            """INSERT INTO latest_readings (sensor_id, ts, value, received_at)
               SELECT DISTINCT ON (sensor_id) sensor_id, ts, value, received_at FROM readings
               ORDER BY sensor_id, ts DESC
               ON CONFLICT (sensor_id) DO UPDATE SET ts = EXCLUDED.ts, value = EXCLUDED.value,
                 received_at = EXCLUDED.received_at WHERE latest_readings.ts < EXCLUDED.ts""")
        conn.execute(
            """UPDATE sensors s SET last_seen_at = l.ts, battery = r.battery, last_seq = r.seq
               FROM latest_readings l JOIN readings r ON r.sensor_id = l.sensor_id AND r.ts = l.ts
               WHERE s.sensor_id = l.sensor_id AND (s.last_seen_at IS NULL OR s.last_seen_at < l.ts)""")
    conn.close()
    return n
