"""The alert approval workflow (design brief §8, data contract §6.4-6.5).

    suggested ──open──► in-review ──approve (one zone)──────────────► sent
        │                  │  └─approve (all zones)─► waiting-second ─approve (a DIFFERENT officer)─► sent
        │                  └──reject (reason required)──► rejected
        └── "act now" and nobody decides within 10 minutes ──► expired (escalated to NADMO, not the public)

Rules the server enforces, whatever the browser does:

* Only AMA officers act on suggestions.
* Opening a suggestion locks it to that officer for 5 minutes, so two people
  don't edit the same alert at once (409 conflict for the second).
* City-wide alerts need two different officers (the "two-person rule").
* A rejection needs a reason; rejections are the feedback that retrains the models.
* Every step writes an audit entry; the audit table refuses edits and deletes.
* Recipient lists are counts. Phone numbers never leave the SMS service.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from .api.errors import ApiError
from .rules import ESCALATE_AFTER, LOCK_TIMEOUT, sms_parts
from .sms import SmsSender

OPEN_STATES = ("suggested", "in-review", "edited", "waiting-second")
# After a decision, how long before the same problem may be suggested again (same or lower severity).
COOL_DOWN = {"flood": timedelta(hours=2), "waste": timedelta(hours=2), "air": timedelta(hours=4)}


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(5)}"


def audit(conn: psycopg.Connection, at: datetime, subject: str, who: str, role: str, action: str,
          detail: dict[str, Any] | None = None) -> None:
    conn.execute(
        "INSERT INTO audit_log (at, subject, who, role, action, detail) VALUES (%s, %s, %s, %s, %s, %s)",
        (at, subject, who, role, action, Jsonb(detail or {})),
    )


# ------------------------------------------------------------------ creation (used by the AI worker)
def create_suggestion(conn: psycopg.Connection, *, kind: str, zone_id: str, title: str, severity: str,
                      trigger: dict, evidence: str, confidence: float | None, source: str, now: datetime,
                      draft: dict[str, str], audience: dict, top_factors: list[str] | None = None,
                      plan: dict | None = None) -> str | None:
    """Insert a suggestion unless one for the same problem is already open or was just decided.

    * Open "watch" + new "act now": the open one is upgraded in place (and, for floods,
      its 10-minute escalation clock starts).
    * Decided recently (sent, rejected or expired within the cool-down): no new suggestion
      of the same or lower severity, so officers are not asked the same question every
      15 minutes. A higher severity always gets through.
    * Only flood "act now" suggestions escalate to NADMO when nobody decides in time.
    """
    key = f"{kind}:{zone_id}"
    rank = {"watch": 1, "danger": 2}
    recent = conn.execute(
        """SELECT severity, state FROM suggestions WHERE dedupe_key = %s AND state IN ('sent', 'rejected', 'expired')
             AND decided_at > %s ORDER BY decided_at DESC LIMIT 1""",
        (key, now - COOL_DOWN.get(kind, timedelta(hours=1))),
    ).fetchone()
    if recent and rank[severity] <= rank[recent["severity"]]:
        return None
    existing = conn.execute(
        "SELECT id, severity, state FROM suggestions WHERE dedupe_key = %s AND state = ANY(%s)",
        (key, list(OPEN_STATES)),
    ).fetchone()
    expires = now + ESCALATE_AFTER if severity == "danger" and kind == "flood" else None
    if existing:
        if existing["severity"] == "watch" and severity == "danger" and existing["state"] == "suggested":
            conn.execute(
                """UPDATE suggestions SET severity = 'danger', title = %s, trigger = %s, evidence = %s,
                     confidence = %s, top_factors = %s, draft = %s, expires_at = %s, plan = %s WHERE id = %s""",
                (title, Jsonb(trigger), evidence, confidence, Jsonb(top_factors or []), Jsonb(draft),
                 expires, Jsonb(plan) if plan else None, existing["id"]),
            )
            audit(conn, now, existing["id"], "system", "system", "upgraded", {"severity": "danger", "evidence": evidence})
        return None
    sid = new_id("sug")
    conn.execute(
        """INSERT INTO suggestions (id, kind, zone_id, title, severity, trigger, evidence, confidence, top_factors,
             source, created_at, expires_at, draft, audience, plan, dedupe_key)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (sid, kind, zone_id, title, severity, Jsonb(trigger), evidence, confidence, Jsonb(top_factors or []),
         source, now, expires, Jsonb(draft), Jsonb(audience), Jsonb(plan) if plan else None, key),
    )
    audit(conn, now, sid, "system", "system", "suggested", {"source": source, "evidence": evidence})
    return sid


# ------------------------------------------------------------------ housekeeping
def expire_due(conn: psycopg.Connection, now: datetime) -> list[str]:
    """Escalate "act now" suggestions nobody decided in time: NADMO is told, the public is not."""
    rows = conn.execute(
        """UPDATE suggestions SET state = 'expired', decided_at = %s, locked_by = NULL
           WHERE severity = 'danger' AND state IN ('suggested', 'in-review', 'edited')
             AND expires_at IS NOT NULL AND expires_at <= %s
           RETURNING id, kind, zone_id, severity, draft""",
        (now, now),
    ).fetchall()
    for r in rows:
        alert_id = new_id("alt")
        conn.execute(
            """INSERT INTO alerts (id, suggestion_id, kind, severity, zone_ids, is_public, messages, channels,
                 copy_nadmo, escalated, sent_at)
               VALUES (%s, %s, %s, %s, %s, false, %s, %s, true, true, %s)""",
            (alert_id, r["id"], r["kind"], r["severity"], [r["zone_id"]], Jsonb(r["draft"]),
             Jsonb({"sms": False, "app": True}), now),
        )
        audit(conn, now, r["id"], "system", "system", "expired",
              {"reason": f"not reviewed within {int(ESCALATE_AFTER.total_seconds() // 60)} minutes",
               "escalatedTo": "nadmo", "alertId": alert_id})
    conn.execute("UPDATE suggestions SET locked_by = NULL WHERE locked_at < %s AND state = 'in-review'",
                 (now - LOCK_TIMEOUT,))
    return [r["id"] for r in rows]


# ------------------------------------------------------------------ officer actions
def _load(conn: psycopg.Connection, sid: str) -> dict:
    row = conn.execute("SELECT * FROM suggestions WHERE id = %s FOR UPDATE", (sid,)).fetchone()
    if not row:
        raise ApiError(404, "not_found", "No such suggestion.")
    return row


def _check_lock(row: dict, user_id: str, now: datetime) -> None:
    if row["locked_by"] and row["locked_by"] != user_id and row["locked_at"] and now - row["locked_at"] < LOCK_TIMEOUT:
        raise ApiError(409, "conflict", "Another officer is reviewing this suggestion.")


def open_suggestion(conn: psycopg.Connection, sid: str, user, now: datetime) -> None:
    row = _load(conn, sid)
    if row["state"] not in ("suggested", "in-review", "edited", "waiting-second"):
        raise ApiError(409, "conflict", f"This suggestion is already {row['state']}.")
    _check_lock(row, user.user_id, now)
    new_state = "in-review" if row["state"] == "suggested" else row["state"]
    conn.execute("UPDATE suggestions SET state = %s, locked_by = %s, locked_at = %s WHERE id = %s",
                 (new_state, user.user_id, now, sid))
    audit(conn, now, sid, user.user_id, user.role, "opened")


def reject(conn: psycopg.Connection, sid: str, user, now: datetime, reason: str, note: str) -> None:
    row = _load(conn, sid)
    if row["state"] not in ("suggested", "in-review", "edited", "waiting-second"):
        raise ApiError(409, "conflict", f"This suggestion is already {row['state']}.")
    _check_lock(row, user.user_id, now)
    if not reason.strip():
        raise ApiError(400, "bad_request", "A reason is required to reject.")
    conn.execute(
        """UPDATE suggestions SET state = 'rejected', decided_at = %s, locked_by = NULL,
             decision = %s WHERE id = %s""",
        (now, Jsonb({"reason": reason, "note": note, "by": user.user_id}), sid),
    )
    audit(conn, now, sid, user.user_id, user.role, "rejected", {"reason": reason, "note": note})


def approve(conn: psycopg.Connection, sid: str, user, now: datetime, decision: dict, sms: SmsSender) -> dict:
    """Approve; returns the suggestion's new state (and the alert if one was sent)."""
    row = _load(conn, sid)
    if row["state"] not in ("suggested", "in-review", "edited", "waiting-second"):
        raise ApiError(409, "conflict", f"This suggestion is already {row['state']}.")
    _check_lock(row, user.user_id, now)
    messages = decision["messages"]
    if not messages.get("en", "").strip():
        raise ApiError(400, "bad_request", "The English message cannot be empty.")
    edited = messages != row["draft"]

    if row["state"] == "waiting-second":
        if row["first_approver"] == user.user_id:
            raise ApiError(409, "conflict", "City-wide alerts need a second, different officer.")
        decision = row["decision"] | {"secondApprover": user.user_id}
        audit(conn, now, sid, user.user_id, user.role, "approved (second)")
        return _send(conn, row, decision, [row["first_approver"], user.user_id], now, sms)

    if edited:
        audit(conn, now, sid, user.user_id, user.role, "edited",
              {"before": row["draft"].get("en"), "after": messages.get("en")})
    if decision["scope"] == "all":
        conn.execute(
            """UPDATE suggestions SET state = 'waiting-second', first_approver = %s, decision = %s,
                 locked_by = NULL WHERE id = %s""",
            (user.user_id, Jsonb(decision), sid),
        )
        audit(conn, now, sid, user.user_id, user.role, "approved (first of two)", {"scope": "all"})
        return {"state": "waiting-second"}
    audit(conn, now, sid, user.user_id, user.role, "approved", {"scope": "zone", "edited": edited})
    return _send(conn, row, decision, [user.user_id], now, sms)


def _send(conn: psycopg.Connection, row: dict, decision: dict, approvers: list[str], now: datetime,
          sms: SmsSender) -> dict:
    zones = [r["zone_id"] for r in conn.execute("SELECT zone_id FROM zones WHERE zone_id <> 'stress'")] \
        if decision["scope"] == "all" else [row["zone_id"]]
    counts = conn.execute(
        "SELECT COALESCE(sum(subscribers), 0) AS subs, COALESCE(sum(collectors), 0) AS cols FROM zones WHERE zone_id = ANY(%s)",
        (zones,),
    ).fetchone()
    is_public = row["kind"] != "waste"
    recipients = int(counts["subs"] if is_public else counts["cols"])
    alert_id = new_id("alt")
    delivery = sms.send(alert_id, decision["messages"]["en"], recipients) if decision["channels"].get("sms") \
        else None
    conn.execute(
        """INSERT INTO alerts (id, suggestion_id, kind, severity, zone_ids, is_public, messages, channels,
             copy_nadmo, sent_at, approved_by, recipients, delivered, failed)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (alert_id, row["id"], row["kind"], decision.get("severity", row["severity"]), zones, is_public,
         Jsonb(decision["messages"]), Jsonb(decision["channels"]), bool(decision.get("copyNadmo")), now,
         approvers, recipients, delivery.delivered if delivery else 0, delivery.failed if delivery else 0),
    )
    conn.execute(
        """UPDATE suggestions SET state = 'sent', decided_at = %s, decision = %s, locked_by = NULL WHERE id = %s""",
        (now, Jsonb(decision | {"alertId": alert_id}), row["id"]),
    )
    audit(conn, now, row["id"], "system", "system", "sent",
          {"alertId": alert_id, "recipients": recipients, "smsParts": sms_parts(decision["messages"]["en"]),
           "delivered": delivery.delivered if delivery else None})
    task_id = None
    if row["kind"] == "waste":
        bins = (row["plan"] or {}).get("route") or [row["trigger"]["sensorId"]]
        task_id = new_id("tsk")
        conn.execute(
            """INSERT INTO tasks (id, zone_id, suggestion_id, sensor_ids, message, due_at, created_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (task_id, row["zone_id"], row["id"], bins, decision["messages"]["en"],
             (row["plan"] or {}).get("dueAt") or now + timedelta(hours=3), now),
        )
        audit(conn, now, task_id, "system", "system", "task created", {"bins": bins})
    return {"state": "sent", "alertId": alert_id, "taskId": task_id,
            "delivery": {"total": delivery.recipients, "delivered": delivery.delivered, "failed": delivery.failed}
            if delivery else None}
