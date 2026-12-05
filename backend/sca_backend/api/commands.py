"""Platform -> field commands over MQTT (e.g. "bin BF-MK-02 was emptied").

In the demo the simulator listens and resets the bin. With real smart bins
nothing would be needed (the sensor would see the bin empty); with AWS IoT
Core this would be a message to the device's topic or a "device shadow" update.
"""
from __future__ import annotations

import logging
import random

import paho.mqtt.client as mqtt

from ..config import Settings

log = logging.getLogger(__name__)


class CommandPublisher:
    def __init__(self, s: Settings):
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"api-{random.randint(1000, 9999)}")
        if s.mqtt_tls_ca:
            self._client.tls_set(ca_certs=s.mqtt_tls_ca, certfile=s.mqtt_tls_cert, keyfile=s.mqtt_tls_key)
        self._client.reconnect_delay_set(1, 30)
        try:
            self._client.connect_async(s.mqtt_host, s.mqtt_port, keepalive=30)
            self._client.loop_start()
        except OSError as e:  # broker not up yet; paho keeps retrying
            log.warning("MQTT not reachable yet: %s", e)

    def bin_emptied(self, sensor_id: str) -> bool:
        return self._publish(f"sca/v1/cmd/bin/{sensor_id}/emptied")

    def drain_cleaned(self, sensor_id: str) -> bool:
        return self._publish(f"sca/v1/cmd/drain/{sensor_id}/cleaned")

    def _publish(self, topic: str) -> bool:
        if not self._client.is_connected():
            log.warning("MQTT offline; command %s not sent", topic)
            return False
        return self._client.publish(topic, b"{}", qos=1).rc == mqtt.MQTT_ERR_SUCCESS

    def close(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()
