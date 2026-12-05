"""Where the gateway's messages go.

* `print`  - JSON lines on stdout: `{"topic": ..., "payload": ...}`. For a quick look or piping.
* `direct` - straight into a database through the backend's real ingest code. For local demos.
* `mqtt`   - AWS IoT Core over MQTT with TLS and the gateway's X.509 certificate.
             Needs `uv sync --extra mqtt` and the IoT endpoint and certificate files.
"""

import json
import sys
from datetime import datetime
from typing import Any, Protocol, TextIO

Message = tuple[str, dict[str, Any]]


class Transport(Protocol):
    def send(self, gateway_id: str, messages: list[Message], now: datetime) -> None: ...
    def close(self) -> None: ...


class PrintTransport:
    def __init__(self, out: TextIO = sys.stdout):
        self.out = out

    def send(self, gateway_id: str, messages: list[Message], now: datetime) -> None:
        for topic, payload in messages:
            self.out.write(json.dumps({"topic": topic, "payload": payload}) + "\n")

    def close(self) -> None:
        self.out.flush()


class DirectTransport:
    """Calls the backend's ingest code. `received_at` is the simulated time."""

    def __init__(self, database_url: str):
        import psycopg
        from sca_core.store import ingest_batch

        self.conn = psycopg.connect(database_url)
        self.ingest = ingest_batch
        self.stored = self.rejected = 0

    def send(self, gateway_id: str, messages: list[Message], now: datetime) -> None:
        if not messages:
            return
        r = self.ingest(self.conn, messages, received_at=now)
        self.stored += r.stored
        self.rejected += len(r.rejected)
        for rej in r.rejected[:3]:
            print(f"rejected: {rej.reason}", file=sys.stderr)

    def close(self) -> None:
        self.conn.close()


class MqttTransport:  # pragma: no cover - needs AWS IoT Core
    """One MQTT connection per gateway, client ID = gateway ID (its IoT thing name)."""

    def __init__(self, endpoint: str, ca: str, certs_dir: str, port: int = 8883):
        import paho.mqtt.client as mqtt

        self.mqtt, self.endpoint, self.ca, self.certs_dir, self.port = mqtt, endpoint, ca, certs_dir, port
        self.clients: dict[str, Any] = {}

    def _client(self, gateway_id: str):
        if gateway_id not in self.clients:
            c = self.mqtt.Client(self.mqtt.CallbackAPIVersion.VERSION2, client_id=gateway_id)
            c.tls_set(ca_certs=self.ca, certfile=f"{self.certs_dir}/{gateway_id}.cert.pem",
                      keyfile=f"{self.certs_dir}/{gateway_id}.private.key")  # fmt: skip
            c.connect(self.endpoint, self.port)
            c.loop_start()
            self.clients[gateway_id] = c
        return self.clients[gateway_id]

    def send(self, gateway_id: str, messages: list[Message], now: datetime) -> None:
        c = self._client(gateway_id)
        for topic, payload in messages:
            c.publish(topic, json.dumps(payload), qos=1).wait_for_publish(timeout=10)

    def close(self) -> None:
        for c in self.clients.values():
            c.loop_stop()
            c.disconnect()
