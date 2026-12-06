"""A simple LoRaWAN radio link between sensors and their gateway.

LoRaWAN sensors send short packets over long-range, low-power radio. They do
not wait for each other, so two packets sent at the same moment on the same
channel collide and both are lost. This is the "pure ALOHA" model:

    P(packet survives) = exp(-2 * G)

where ``G`` is the channel load: packets per second x time on air per packet,
spread over the gateway's channels. With 24 sensors the load is tiny and
almost nothing is lost; with thousands of sensors on one gateway, collisions
become the main loss, which is why real networks add gateways.

Sub-GHz radio is barely affected by rain, so weather does not change loss here.
Lost packets show up in the cloud as gaps in each sensor's ``seq`` numbers.
"""
from __future__ import annotations

import math
from collections import deque
from datetime import datetime, timedelta

import numpy as np

from .devices import Packet

AIRTIME_S = 0.1  # ~50-byte packet at spreading factor 7-9
CHANNELS = 8  # an EU868/AS923-style gateway listens on 8 channels


class LoRaLink:
    def __init__(self, rng: np.random.Generator, base_loss: float = 0.01):
        self.rng = rng
        self.base_loss = base_loss
        self._recent: deque[datetime] = deque()
        self.sent = 0
        self.lost = 0

    def survival_probability(self) -> float:
        per_second = len(self._recent) / 60.0
        load = per_second * AIRTIME_S / CHANNELS
        return (1.0 - self.base_loss) * math.exp(-2.0 * load)

    def transmit(self, packets: list[Packet], t: datetime) -> list[Packet]:
        """Send packets over the air; return the ones the gateway hears."""
        cutoff = t - timedelta(minutes=1)
        while self._recent and self._recent[0] < cutoff:
            self._recent.popleft()
        self._recent.extend(t for _ in packets)
        p = self.survival_probability()
        delivered = [pk for pk in packets if self.rng.random() < p]
        self.sent += len(packets)
        self.lost += len(packets) - len(delivered)
        return delivered
