"""Sending SMS, behind one small interface so the provider can be swapped
(docs/sms-providers.md: Arkesel first, Hubtel as backup; Amazon SNS on AWS).

Pick the provider with ``SMS_PROVIDER``:

* ``simulated`` (default): sends nothing and reports believable delivery
  counts. The platform never holds real subscriber numbers.
* ``arkesel``: sends the *English* text to a short list of **test numbers
  only** (``SMS_TEST_NUMBERS``). Needs ``ARKESEL_API_KEY``.
  ``ARKESEL_SANDBOX=true`` (the default) asks Arkesel not to deliver.
* ``sns``: Amazon SNS direct-to-phone SMS, transactional, to the same test
  numbers. In the SNS SMS sandbox it can only reach verified numbers, which
  suits "test numbers only". Needs AWS credentials (the server's IAM role).

If ``SMS_PROVIDER`` is not set but ``ARKESEL_API_KEY`` and ``SMS_TEST_NUMBERS``
are, Arkesel is used (the older setting still works).

Test numbers are checked to be in international form (+233...) at start-up,
and only a masked form (``+233…567``) is ever written to the logs.

The SNS sender, the number checks and the masking come from Alice's
``backend/initial`` branch (sca_core/sms.py), adapted to this interface.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import urllib.request
from dataclasses import dataclass
from typing import Protocol

log = logging.getLogger(__name__)

E164 = re.compile(r"^\+[1-9]\d{7,14}$")
PROVIDERS = ("simulated", "arkesel", "sns")


@dataclass
class Delivery:
    recipients: int
    delivered: int
    failed: int


class SmsSender(Protocol):
    def send(self, alert_id: str, text: str, recipients: int) -> Delivery: ...


def mask(number: str) -> str:
    """For logs: enough to tell test phones apart, not enough to dial."""
    return f"{number[:4]}…{number[-3:]}"


def parse_numbers(spec: str) -> list[str]:
    """``"+233200000001, +233200000002"`` -> a checked list. Raises on a bad number."""
    out = []
    for n in filter(None, (s.strip() for s in spec.split(","))):
        if not E164.match(n):
            raise ValueError(f"SMS test number must be in +233... form: {mask(n)}")
        out.append(n)
    return out


class SimulatedSms:
    """Pretend delivery: ~98% delivered (phones off or out of coverage fail), repeatable per alert."""

    def send(self, alert_id: str, text: str, recipients: int) -> Delivery:
        h = int(hashlib.sha256(alert_id.encode()).hexdigest()[:8], 16)
        failed = round(recipients * (0.01 + (h % 20) / 1000))
        log.info("SIMULATED SMS %s to %d recipients: %s", alert_id, recipients, text)
        return Delivery(recipients, recipients - failed, failed)


class _TestNumbers:
    """Shared part of the real providers: send to each test number, simulate the rest of the zone."""

    name = "base"

    def __init__(self, test_numbers: list[str]):
        self.numbers = test_numbers

    def _send_one(self, number: str, text: str) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def send(self, alert_id: str, text: str, recipients: int) -> Delivery:
        ok = 0
        for n in self.numbers:
            try:
                self._send_one(n, text)
                ok += 1
            except Exception as e:  # noqa: BLE001 - one refused number must not stop the rest
                log.warning(json.dumps({"event": "sms-failed", "provider": self.name, "alert": alert_id,
                                        "to": mask(n), "error": str(e)[:200]}))
        bad = len(self.numbers) - ok
        log.info(json.dumps({"event": "sms-sent", "provider": self.name, "alert": alert_id,
                             "testPhones": len(self.numbers), "delivered": ok, "failed": bad}))
        # Real recipients are the test numbers only; the rest of the zone's audience is simulated.
        sim = SimulatedSms().send(alert_id, text, max(recipients - len(self.numbers), 0))
        return Delivery(recipients, sim.delivered + ok, sim.failed + bad)


class ArkeselSms(_TestNumbers):
    name = "arkesel"
    URL = "https://sms.arkesel.com/api/v2/sms/send"

    def __init__(self, api_key: str, sender: str, test_numbers: list[str], sandbox: bool = True):
        super().__init__(test_numbers)
        self.api_key, self.sender, self.sandbox = api_key, sender, sandbox

    def _send_one(self, number: str, text: str) -> None:
        body = json.dumps({"sender": self.sender, "message": text, "recipients": [number.lstrip("+")],
                           "sandbox": self.sandbox}).encode()
        req = urllib.request.Request(self.URL, data=body, method="POST",
                                     headers={"api-key": self.api_key, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 - fixed https URL
            reply = json.loads(resp.read() or b"{}")
        if reply.get("status") not in (None, "success"):
            raise RuntimeError(f"Arkesel refused: {reply.get('message', reply.get('status'))}")


class SnsSms(_TestNumbers):  # pragma: no cover - needs AWS
    name = "sns"

    def __init__(self, test_numbers: list[str], sender_id: str = "", region: str | None = None):
        super().__init__(test_numbers)
        import boto3  # only needed on AWS: pip install boto3

        self.sns = boto3.client("sns", region_name=region)
        self.attrs = {"AWS.SNS.SMS.SMSType": {"DataType": "String", "StringValue": "Transactional"}}
        if sender_id:
            self.attrs["AWS.SNS.SMS.SenderID"] = {"DataType": "String", "StringValue": sender_id}

    def _send_one(self, number: str, text: str) -> None:
        self.sns.publish(PhoneNumber=number, Message=text, MessageAttributes=self.attrs)


def sender_from_env() -> SmsSender:
    env = os.environ
    numbers = parse_numbers(env.get("SMS_TEST_NUMBERS", ""))
    provider = env.get("SMS_PROVIDER") or ("arkesel" if env.get("ARKESEL_API_KEY") and numbers else "simulated")
    if provider not in PROVIDERS:
        raise ValueError(f"SMS_PROVIDER must be one of {', '.join(PROVIDERS)}, not {provider!r}")
    if provider == "simulated":
        return SimulatedSms()
    if not numbers:
        raise ValueError(f"SMS_PROVIDER={provider} needs SMS_TEST_NUMBERS (comma-separated, +233... form)")
    sender_id = env.get("SMS_SENDER_ID", "AMA-Alert")
    if provider == "arkesel":
        key = env.get("ARKESEL_API_KEY")
        if not key:
            raise ValueError("SMS_PROVIDER=arkesel needs ARKESEL_API_KEY")
        return ArkeselSms(key, sender_id, numbers, sandbox=env.get("ARKESEL_SANDBOX", "true") == "true")
    return SnsSms(numbers, sender_id, env.get("AWS_REGION"))
