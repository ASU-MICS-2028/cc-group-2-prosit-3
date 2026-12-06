"""How the gateway talks to the cloud ("uplink").

All uplinks share one small interface, so the gateway does not care whether
it is talking to a real MQTT broker, a file, or a test:

* :class:`MqttUplink`  - MQTT to Mosquitto (local) or AWS IoT Core (TLS + certificate)
* :class:`MemoryUplink` - keeps messages in a list (tests)
* :class:`CsvUplink`   - writes readings as CSV rows (fast history generation)
* :class:`OutageUplink` - wraps another uplink and cuts the connection on a schedule,
  to demonstrate store-and-forward
"""
from __future__ import annotations

import csv
import gzip
import json
import logging
import ssl
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import IO, Protocol

log = logging.getLogger(__name__)


class Uplink(Protocol):
    @property
    def connected(self) -> bool: ...

    def publish(self, topic: str, payload: bytes, qos: int = 1, retain: bool = False) -> bool:
        """Send one message. Return False if it could not be sent (caller buffers it)."""
        ...

    def close(self) -> None: ...


class MemoryUplink:
    def __init__(self) -> None:
        self.messages: list[tuple[str, dict]] = []
        self.online = True

    @property
    def connected(self) -> bool:
        return self.online

    def publish(self, topic: str, payload: bytes, qos: int = 1, retain: bool = False) -> bool:
        if not self.online:
            return False
        self.messages.append((topic, json.loads(payload)))
        return True

    def close(self) -> None:
        pass


CSV_COLUMNS = ["sensor_id", "ts", "value", "battery", "seq", "buffered", "simulated", "received_at"]


class CsvUplink:
    """Writes reading messages straight to a CSV (gzip) in the ``readings`` table layout.

    Used for back-filling history: much faster than a broker, same content.
    Status messages are counted but not written.
    """

    def __init__(self, path: str, now: Callable[[], datetime]):
        self._fh: IO[str] = gzip.open(path, "wt", newline="") if path.endswith(".gz") else open(path, "w", newline="")
        self._w = csv.writer(self._fh)
        self._w.writerow(CSV_COLUMNS)
        self._now = now
        self.rows = 0

    @property
    def connected(self) -> bool:
        return True

    def publish(self, topic: str, payload: bytes, qos: int = 1, retain: bool = False) -> bool:
        if not topic.endswith("/reading"):
            return True
        m = json.loads(payload)
        received = self._now().replace(microsecond=0).isoformat().replace("+00:00", "Z")
        self._w.writerow([
            m["sensorId"], m["ts"], "" if m["value"] is None else m["value"], m["battery"],
            m["seq"], m["buffered"], m["simulated"], received,
        ])
        self.rows += 1
        return True

    def close(self) -> None:
        self._fh.close()


@dataclass
class Outage:
    start: datetime
    minutes: float

    @property
    def end(self) -> datetime:
        return self.start + timedelta(minutes=self.minutes)


class OutageUplink:
    """Pretends the internet link is down during given windows (simulated time)."""

    def __init__(self, inner: Uplink, outages: list[Outage], now: Callable[[], datetime]):
        self.inner = inner
        self.outages = outages
        self._now = now

    @property
    def connected(self) -> bool:
        t = self._now()
        if any(o.start <= t < o.end for o in self.outages):
            return False
        return self.inner.connected

    def publish(self, topic: str, payload: bytes, qos: int = 1, retain: bool = False) -> bool:
        return self.connected and self.inner.publish(topic, payload, qos, retain)

    def close(self) -> None:
        self.inner.close()


@dataclass
class TlsConfig:
    """AWS IoT Core needs mutual TLS: its CA, plus this gateway's certificate and private key."""
    ca_file: str
    cert_file: str
    key_file: str


class MqttUplink:
    """MQTT 3.1.1 client (paho). QoS 1 = "at least once": the broker acknowledges
    every message, and paho re-sends unacknowledged ones after a reconnect.

    A *last will* is registered: if this gateway vanishes without saying goodbye,
    the broker itself publishes ``{"online": false}`` on the gateway's status topic.
    """

    def __init__(
        self, client_id: str, host: str, port: int = 1883, tls: TlsConfig | None = None,
        will_topic: str | None = None, will_payload: bytes | None = None,
        on_message: Callable[[str, bytes], None] | None = None, subscribe: list[str] | None = None,
    ):
        import paho.mqtt.client as mqtt

        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, clean_session=False,
        )
        self._client.max_inflight_messages_set(100)
        self._connected = threading.Event()
        self._subscribe = subscribe or []
        self._on_message = on_message
        if will_topic and will_payload:
            self._client.will_set(will_topic, will_payload, qos=1, retain=True)
        if tls:
            self._client.tls_set(
                ca_certs=tls.ca_file, certfile=tls.cert_file, keyfile=tls.key_file,
                tls_version=ssl.PROTOCOL_TLS_CLIENT,
            )
        self._client.on_connect = self._handle_connect
        self._client.on_disconnect = self._handle_disconnect
        self._client.on_message = self._handle_message
        self._client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._client.connect_async(host, port, keepalive=30)
        self._client.loop_start()

    def wait_connected(self, timeout: float = 10.0) -> bool:
        return self._connected.wait(timeout)

    def _handle_connect(self, client, userdata, flags, reason_code, properties) -> None:  # noqa: ANN001
        if reason_code.is_failure:
            log.warning("MQTT connect failed: %s", reason_code)
            return
        log.info("MQTT connected")
        self._connected.set()
        for topic in self._subscribe:
            client.subscribe(topic, qos=1)

    def _handle_disconnect(self, client, userdata, flags, reason_code, properties) -> None:  # noqa: ANN001
        self._connected.clear()
        if reason_code.is_failure:
            log.warning("MQTT connection lost (%s); retrying", reason_code)
        else:
            log.debug("MQTT disconnected cleanly")

    def _handle_message(self, client, userdata, msg) -> None:  # noqa: ANN001
        if self._on_message:
            try:
                self._on_message(msg.topic, msg.payload)
            except Exception:  # never let a bad command kill the network thread
                log.exception("error handling %s", msg.topic)

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    def publish(self, topic: str, payload: bytes, qos: int = 1, retain: bool = False) -> bool:
        if not self.connected:
            return False
        info = self._client.publish(topic, payload, qos=qos, retain=retain)
        return info.rc == 0

    def close(self, flush_timeout: float = 15.0) -> None:
        """Wait for queued messages to be acknowledged, then disconnect cleanly."""
        import time

        deadline = time.monotonic() + flush_timeout
        while self.connected and self._client._out_messages and time.monotonic() < deadline:  # noqa: SLF001
            time.sleep(0.05)
        self._client.disconnect()
        self._client.loop_stop()
