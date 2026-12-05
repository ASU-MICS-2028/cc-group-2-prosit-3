"""Creating suggestions, drafting messages and counting who an alert reaches.

Used by the scheduled job that turns model outputs and rules into suggestions
(stage 8) and by the workflow API when an alert is sent.
"""

import json
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .workflow import ESCALATE_AFTER, PENDING, Review, Suggestion, should_expire


def new_id(prefix: str, now: datetime) -> str:
    """Short IDs that sort by time, e.g. sug_67430a2c9f1e3b."""
    return f"{prefix}_{int(now.timestamp()):08x}{secrets.token_hex(3)}"


def draft_message(kind: str, severity: str, zone_name: str, evidence: str, value: float | None) -> str:
    """English draft. Same wording as frontend/src/data/messages.ts. Twi and Ga are written by people."""
    if kind == "flood":
        if severity == "danger":
            return (
                f"AMA FLOOD ALERT: High flood risk in {zone_name} now. Drains are nearly full. "
                "Avoid low roads and drains. Move goods off the ground."
            )
        return (
            f"AMA FLOOD WATCH: Drains in {zone_name} are rising after heavy rain. "
            "Avoid walking near drains. We will update you."
        )
    if kind == "waste":
        return f"AMA TASK: {evidence} in {zone_name}. Please collect before 18:00. Route is in the app."
    pm = "" if value is None else f" (PM2.5 {round(value)})"
    return (
        f"AMA AIR ADVISORY: Air in {zone_name} is unhealthy{pm}. Limit time outdoors, "
        "do not burn waste, wear a mask if you can."
    )


@dataclass(frozen=True)
class Audience:
    label: str
    count: int
    is_public: bool

    def as_dict(self) -> dict[str, Any]:
        return {"label": self.label, "count": self.count, "isPublic": self.is_public}


def audience(conn: psycopg.Connection, kind: str, zone_id: str, scope: str) -> Audience:
    """Who an alert reaches. Counts only: the API never returns phone numbers."""
    zones = None if scope == "all" else [zone_id]
    cur = conn.cursor(row_factory=dict_row)
    if kind == "waste":
        n = cur.execute(
            "SELECT count(*) AS n FROM users WHERE role = 'collector' AND status = 'active'"
            " AND (%(z)s::text[] IS NULL OR zone_id = ANY(%(z)s))",
            {"z": zones},
        ).fetchone()["n"]
        return Audience("Waste collectors", n, False)
    n = cur.execute(
        "SELECT coalesce(sum(subscriber_count), 0) AS n FROM zones WHERE %(z)s::text[] IS NULL OR zone_id = ANY(%(z)s)",
        {"z": zones},
    ).fetchone()["n"]
    return Audience("Residents and traders", int(n), True)


def create_suggestion(
    conn: psycopg.Connection,
    *,
    kind: str,
    zone_id: str,
    title: str,
    severity: str,
    trigger: dict[str, Any],
    evidence: str,
    source: str,
    now: datetime,
    confidence: float | None = None,
    top_factors: list[str] | None = None,
) -> tuple[str, bool]:
    """Create a suggestion, or refresh the open one for the same zone and kind.

    Returns (id, created). An open suggestion nobody has opened yet gets the new
    evidence (and is raised to 'danger' if needed). One an officer is already
    working on is left alone so their edits are not overwritten.
    """
    cur = conn.cursor(row_factory=dict_row)
    zone_name = cur.execute("SELECT name FROM zones WHERE zone_id = %s", (zone_id,)).fetchone()["name"]
    draft = {"en": draft_message(kind, severity, zone_name, evidence, trigger.get("value")), "tw": "", "ga": ""}

    existing = cur.execute(
        "SELECT id, state, severity FROM suggestions WHERE zone_id = %s AND kind = %s AND state = ANY(%s) FOR UPDATE",
        (zone_id, kind, list(PENDING)),
    ).fetchone()
    if existing:
        if existing["state"] == "suggested":
            raised = severity == "danger" and existing["severity"] != "danger"
            cur.execute(
                """UPDATE suggestions SET title = %s, severity = %s, trigger = %s, evidence = %s,
                       confidence = %s, top_factors = %s, source = %s, draft = %s, updated_at = %s,
                       expires_at = CASE WHEN %s THEN %s ELSE expires_at END
                   WHERE id = %s""",
                (
                    title,
                    "danger" if raised else existing["severity"],
                    json.dumps(trigger),
                    evidence,
                    confidence,
                    top_factors or [],
                    source,
                    json.dumps(draft),
                    now,
                    raised,
                    now + ESCALATE_AFTER,
                    existing["id"],
                ),
            )
        return existing["id"], False

    sid = new_id("sug", now)
    cur.execute(
        """INSERT INTO suggestions (id, kind, zone_id, title, severity, trigger, evidence, confidence,
                                    top_factors, source, created_at, expires_at, draft, updated_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (
            sid,
            kind,
            zone_id,
            title,
            severity,
            json.dumps(trigger),
            evidence,
            confidence,
            top_factors or [],
            source,
            now,
            now + ESCALATE_AFTER,
            json.dumps(draft),
            now,
        ),
    )
    cur.execute(
        "INSERT INTO audit (at, subject, who, role, action, detail) VALUES (%s, %s, 'system', 'system', 'suggest', %s)",
        (now, sid, json.dumps({"source": source, "evidence": evidence})),
    )
    return sid, True


# ------------------------------------------------- rows <-> workflow ----


def review_of(row: dict[str, Any]) -> Review:
    return Review(
        messages=row["messages"] or row["draft"],
        severity=row["review_severity"] or row["severity"],
        scope=row["scope"] or "zone",
        channels=row["channels"] or {"sms": True, "app": True},
        copy_nadmo=row["copy_nadmo"] if row["copy_nadmo"] is not None else row["kind"] == "flood",
    )


def suggestion_of(row: dict[str, Any]) -> Suggestion:
    return Suggestion(
        id=row["id"],
        severity=row["severity"],
        state=row["state"],
        review=review_of(row),
        expires_at=row["expires_at"],
        locked_by=row["locked_by"],
        locked_at=row["locked_at"],
        first_approved_by=row["first_approved_by"],
        reject_reason=row["reject_reason"],
        reject_note=row["reject_note"],
        escalated=row["escalated"],
    )


def expire_due(conn: psycopg.Connection, now: datetime) -> list[str]:
    """Escalate act-now suggestions nobody opened in time. Also run by a scheduled job."""
    rows = (
        conn.cursor(row_factory=dict_row)
        .execute(
            "SELECT * FROM suggestions WHERE state = 'suggested' AND severity = 'danger'"
            " AND expires_at <= %s FOR UPDATE",
            (now,),
        )
        .fetchall()
    )
    expired = []
    for row in rows:
        if should_expire(suggestion_of(row), now):
            conn.execute(
                "UPDATE suggestions SET state = 'expired', escalated = true, updated_at = %s WHERE id = %s",
                (now, row["id"]),
            )
            conn.execute(
                "INSERT INTO audit (at, subject, who, role, action, detail)"
                " VALUES (%s, %s, 'system', 'system', 'expire', %s)",
                (now, row["id"], json.dumps({"escalatedTo": ["second officer", "nadmo"]})),
            )
            expired.append(row["id"])
    return expired
