"""Sending SMS, behind one small interface so the provider can be swapped
(docs/sms-providers.md: Arkesel first, Hubtel as backup).

* :class:`SimulatedSms` (default) sends nothing and reports believable
  delivery counts. The platform never holds real subscriber numbers.
* :class:`ArkeselSms` sends the *English* text to a short list of **test
  numbers only** (``SMS_TEST_NUMBERS``), as the README promises. Set
  ``ARKESEL_API_KEY`` to enable it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import urllib.request
from dataclasses import dataclass
from typing import Protocol

log = logging.getLogger(__name__)


@dataclass
class Delivery:
    recipients: int
    delivered: int
    failed: int


class SmsSender(Protocol):
    def send(self, alert_id: str, text: str, recipients: int) -> Delivery: ...


class SimulatedSms:
    """Pretend delivery: ~98% delivered (phones off or out of coverage fail), repeatable per alert."""

    def send(self, alert_id: str, text: str, recipients: int) -> Delivery:
        h = int(hashlib.sha256(alert_id.encode()).hexdigest()[:8], 16)
        failed = round(recipients * (0.01 + (h % 20) / 1000))
        log.info("SIMULATED SMS %s to %d recipients: %s", alert_id, recipients, text)
        return Delivery(recipients, recipients - failed, failed)


class ArkeselSms:
    URL = "https://sms.arkesel.com/api/v2/sms/send"

    def __init__(self, api_key: str, sender: str, test_numbers: list[str], sandbox: bool = True):
        self.api_key, self.sender, self.numbers, self.sandbox = api_key, sender, test_numbers, sandbox

    def send(self, alert_id: str, text: str, recipients: int) -> Delivery:
        body = json.dumps({"sender": self.sender, "message": text, "recipients": self.numbers,
                           "sandbox": self.sandbox}).encode()
        req = urllib.request.Request(self.URL, data=body, method="POST",
                                     headers={"api-key": self.api_key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                ok = 200 <= resp.status < 300
        except OSError as e:
            log.error("Arkesel send failed for %s: %s", alert_id, e)
            ok = False
        n = len(self.numbers)
        # Real recipients are the test numbers only; report the zone's audience as simulated on top.
        sim = SimulatedSms().send(alert_id, text, max(recipients - n, 0))
        return Delivery(recipients, sim.delivered + (n if ok else 0), sim.failed + (0 if ok else n))


def sender_from_env() -> SmsSender:
    key = os.environ.get("ARKESEL_API_KEY")
    numbers = [n.strip() for n in os.environ.get("SMS_TEST_NUMBERS", "").split(",") if n.strip()]
    if key and numbers:
        return ArkeselSms(key, os.environ.get("SMS_SENDER_ID", "AMA-Alert"), numbers,
                          sandbox=os.environ.get("ARKESEL_SANDBOX", "true") == "true")
    return SimulatedSms()
