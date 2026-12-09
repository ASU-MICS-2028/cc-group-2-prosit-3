"""Sending approved alerts by SMS (plan stage 10).

**Test numbers only.** Phone numbers never go in the database or the API
(schema: `zones.subscriber_count` is a count). For the pilot the alert goes to
a fixed list of team test phones, `SMS_TEST_NUMBERS`; the real subscriber list
would live with the SMS provider. `delivery.total` keeps the audience size the
officer approved; `delivered` and `failed` count what the provider accepted or
refused for the test phones, and `smsMode: "test"` says so.

Providers (`SMS_PROVIDER`):
* `log` (default): writes each message to the log. Local development and tests.
* `sns`: Amazon SNS direct-to-phone SMS, transactional. In the SNS SMS sandbox
  it can only reach verified numbers, which suits "test numbers only".
A Ghanaian aggregator with a registered sender ID can be added as another
`Sender` without changing anything else (decisions.md D10).

How it runs: approving an alert marks it `sms_state = 'pending'`. The API sends
it as soon as the approval is committed (as a background task: on Lambda the
reply waits for it, about a second for a few test phones), and the 5-minute
tick sends anything left over, for example after a crash. A claim that is not finished within `RECLAIM_AFTER` is
taken again, so an alert is sent at least once; a rare repeat is better than a
flood warning that never goes out.
"""

import json
import logging
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol

import psycopg
from psycopg.rows import dict_row

log = logging.getLogger("sca.sms")

E164 = re.compile(r"^\+[1-9]\d{7,14}$")
LANGS = ("en", "tw", "ga")
RECLAIM_AFTER = timedelta(minutes=15)


class Sender(Protocol):
    name: str

    def send(self, number: str, text: str) -> None:
        """Hand one message to the provider. Raises if the provider refuses it."""


def mask(number: str) -> str:
    """For logs: enough to tell test phones apart, not enough to dial."""
    return f"{number[:4]}…{number[-3:]}"


class LogSender:
    name = "log"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, number: str, text: str) -> None:
        self.sent.append((number, text))
        log.info(json.dumps({"event": "sms", "provider": "log", "to": mask(number), "text": text}))


class SnsSender:  # pragma: no cover - needs AWS
    name = "sns"

    def __init__(self, sender_id: str = "", region: str | None = None):
        import boto3  # provided by the Lambda runtime

        self.sns = boto3.client("sns", region_name=region)
        self.attrs: dict[str, Any] = {"AWS.SNS.SMS.SMSType": {"DataType": "String", "StringValue": "Transactional"}}
        if sender_id:
            self.attrs["AWS.SNS.SMS.SenderID"] = {"DataType": "String", "StringValue": sender_id}

    def send(self, number: str, text: str) -> None:
        self.sns.publish(PhoneNumber=number, Message=text, MessageAttributes=self.attrs)


@dataclass(frozen=True)
class Recipient:
    number: str
    lang: str = "en"


def parse_recipients(spec: str) -> list[Recipient]:
    """`"+233200000001, +233200000002:tw"` -> recipients. Language defaults to English."""
    out = []
    for item in filter(None, (s.strip() for s in spec.split(","))):
        number, _, lang = item.partition(":")
        lang = lang or "en"
        if not E164.match(number):
            raise ValueError(f"SMS test number must be in +233... form: {mask(number)}")
        if lang not in LANGS:
            raise ValueError(f"SMS language must be one of {', '.join(LANGS)}, not {lang!r}")
        out.append(Recipient(number, lang))
    return out


@dataclass
class SmsConfig:
    sender: Sender = field(default_factory=LogSender)
    recipients: Sequence[Recipient] = ()

    @classmethod
    def from_env(cls) -> "SmsConfig":
        provider = os.environ.get("SMS_PROVIDER", "log")
        if provider == "log":
            sender: Sender = LogSender()
        elif provider == "sns":
            sender = SnsSender(os.environ.get("SMS_SENDER_ID", ""))
        else:
            raise ValueError(f"SMS_PROVIDER must be 'log' or 'sns', not {provider!r}")
        return cls(sender, parse_recipients(os.environ.get("SMS_TEST_NUMBERS", "")))


def text_for(messages: dict[str, str], lang: str) -> str:
    """The message in the recipient's language, or English if that one is empty."""
    return (messages.get(lang) or "").strip() or messages.get("en", "")


def _claim(conn: psycopg.Connection, now: datetime, alert_id: str | None, limit: int) -> list[dict[str, Any]]:
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            """UPDATE alerts SET sms_state = 'sending', sms_claimed_at = %(now)s
               WHERE id IN (
                 SELECT id FROM alerts
                 WHERE (sms_state = 'pending' OR (sms_state = 'sending' AND sms_claimed_at < %(stale)s))
                   AND (%(id)s::text IS NULL OR id = %(id)s)
                 ORDER BY sent_at
                 LIMIT %(limit)s
                 FOR UPDATE SKIP LOCKED)
               RETURNING id, suggestion_id, messages, sent_at""",
            {"now": now, "stale": now - RECLAIM_AFTER, "id": alert_id, "limit": limit},
        ).fetchall()
    return sorted(rows, key=lambda r: (r["sent_at"], r["id"]))  # RETURNING has no order: oldest first


def dispatch_pending(
    conn: psycopg.Connection, sms: SmsConfig, now: datetime, alert_id: str | None = None, limit: int = 20
) -> list[str]:
    """Send waiting alerts to the test numbers. Returns the alert ids handled.

    Call it outside any open transaction: each claim and each result is
    committed on its own, so a crash mid-way loses at most one alert's counts.
    """
    if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        raise RuntimeError("dispatch_pending must run outside a transaction")
    done = []
    for alert in _claim(conn, now, alert_id, limit):
        delivered = failed = 0
        for r in sms.recipients:
            try:
                sms.sender.send(r.number, text_for(alert["messages"], r.lang))
                delivered += 1
            except Exception as err:  # noqa: BLE001 - one refused number must not stop the rest
                failed += 1
                log.warning(json.dumps({"event": "sms-failed", "alert": alert["id"], "to": mask(r.number),
                                        "error": str(err)[:200]}))  # fmt: skip
        if not sms.recipients:
            log.warning(json.dumps({"event": "sms-skipped", "alert": alert["id"], "reason": "no SMS_TEST_NUMBERS"}))
        counts = {"delivered": delivered, "failed": failed, "smsMode": "test"}
        with conn.transaction():
            conn.execute(
                "UPDATE alerts SET sms_state = 'done', delivery = delivery || %s::jsonb WHERE id = %s",
                (json.dumps(counts), alert["id"]),
            )
            conn.execute(
                """INSERT INTO audit (at, subject, who, role, action, detail)
                   VALUES (%s, %s, 'system', 'system', 'sms', %s)""",
                (
                    now,
                    alert["suggestion_id"] or alert["id"],
                    json.dumps({"alert": alert["id"], "provider": sms.sender.name, **counts}),
                ),
            )
        log.info(json.dumps({"event": "sms-sent", "alert": alert["id"], "provider": sms.sender.name, **counts}))
        done.append(alert["id"])
    return done
