"""Approval workflow: suggestions, actions, alerts, NADMO acknowledgement, audit."""

import json
import logging
from datetime import datetime
from typing import Any, Literal

import psycopg
from fastapi import APIRouter, BackgroundTasks, Body, FastAPI, Query, Request

from sca_core.access import Principal, check_zone, require_role
from sca_core.sms import dispatch_pending
from sca_core.suggest import audience, expire_due, new_id, review_of, suggestion_of
from sca_core.workflow import PENDING, WorkflowError, apply

from ..deps import Caller, Conn, Now
from ..errors import ApiError, bad_request, not_found
from ..jsonutil import z

router = APIRouter(tags=["workflow"])
log = logging.getLogger("sca.api")

ZoneParam = Literal["east-legon", "makola"]
KindParam = Literal["flood", "waste", "air"]


# ------------------------------------------------------------ mapping ----


def _names(conn: psycopg.Connection) -> dict[str, str]:
    return {r["user_id"]: r["name"] for r in conn.execute("SELECT user_id, name FROM users").fetchall()}


def _out(conn: psycopg.Connection, row: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    """Contract §6.4 shape, plus the review details the review screen needs."""
    r = review_of(row)
    who = lambda uid: None if uid is None else {"id": uid, "name": names.get(uid, uid)}  # noqa: E731
    return {
        "id": row["id"],
        "kind": row["kind"],
        "zoneId": row["zone_id"],
        "title": row["title"],
        "severity": row["severity"],
        "trigger": row["trigger"],
        "evidence": row["evidence"],
        "confidence": row["confidence"],
        "topFactors": row["top_factors"],
        "source": row["source"],
        "createdAt": row["created_at"],
        "expiresAt": row["expires_at"],
        "draft": row["draft"],
        "audience": audience(conn, row["kind"], row["zone_id"], r.scope).as_dict(),
        "review": {
            "state": row["state"],
            **r.as_dict(),
            "lockedBy": who(row["locked_by"]),
            "firstApprovedBy": who(row["first_approved_by"]),
            "rejectReason": row["reject_reason"],
            "rejectNote": row["reject_note"],
            "escalated": row["escalated"],
        },
    }


def _audit(
    conn: psycopg.Connection, at: datetime, subject: str, who: Principal | None, action: str, detail: dict[str, Any]
) -> None:
    conn.execute(
        "INSERT INTO audit (at, subject, who, role, action, detail) VALUES (%s, %s, %s, %s, %s, %s)",
        (
            at,
            subject,
            who.user_id if who else "system",
            who.role if who else "system",
            action,
            json.dumps(detail, default=str),
        ),
    )


# -------------------------------------------------------- suggestions ----


@router.get("/suggestions")
def list_suggestions(
    conn: Conn,
    who: Caller,
    now: Now,
    status: str = Query("pending", description="pending, all, or one state"),
    zone: ZoneParam | None = None,
):
    """AI suggestions for review, act-now first. NADMO sees escalated flood suggestions only."""
    require_role(who, "ama", "nadmo")
    expire_due(conn, now)
    if who.role == "nadmo":
        states, kinds = ["expired"], ["flood"]
    else:
        kinds = ["flood", "waste", "air"]
        if status == "pending":
            states = list(PENDING)
        elif status == "all":
            states = ["suggested", "in-review", "edited", "waiting-second", "sent", "rejected", "expired"]
        elif status in ("suggested", "in-review", "edited", "waiting-second", "sent", "rejected", "expired"):
            states = [status]
        else:
            raise bad_request("status must be pending, all, or a review state.")
    if zone:
        check_zone(who, zone)
    zones = [zone] if zone else ([who.zone_id] if who.zone_id else None)
    rows = conn.execute(
        """SELECT * FROM suggestions
           WHERE state = ANY(%(s)s) AND kind = ANY(%(k)s) AND (%(z)s::text[] IS NULL OR zone_id = ANY(%(z)s))
           ORDER BY (severity = 'danger') DESC, created_at DESC LIMIT 200""",
        {"s": states, "k": kinds, "z": zones},
    ).fetchall()
    names = _names(conn)
    return z([_out(conn, r, names) for r in rows])


def _load(conn: psycopg.Connection, who: Principal, sid: str, lock: bool = False) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM suggestions WHERE id = %s" + (" FOR UPDATE" if lock else ""), (sid,)).fetchone()
    if row is None:
        raise not_found(f"No suggestion {sid}.")
    check_zone(who, row["zone_id"])
    return row


def _detail(conn: psycopg.Connection, row: dict[str, Any]) -> dict[str, Any]:
    names = _names(conn)
    out = _out(conn, row, names)
    out["log"] = [
        {
            "at": a["at"],
            "who": a["who"],
            "name": names.get(a["who"], a["who"]),
            "role": a["role"],
            "action": a["action"],
            "detail": a["detail"],
        }
        for a in conn.execute("SELECT * FROM audit WHERE subject = %s ORDER BY id", (row["id"],)).fetchall()
    ]
    alert = conn.execute("SELECT id, sent_at, delivery FROM alerts WHERE suggestion_id = %s", (row["id"],)).fetchone()
    out["alert"] = (
        None if alert is None else {"id": alert["id"], "sentAt": alert["sent_at"], "delivery": alert["delivery"]}
    )
    return out


@router.get("/suggestions/{sid}")
def get_suggestion(sid: str, conn: Conn, who: Caller, now: Now):
    """One suggestion with its review, audit log and (once sent) the alert."""
    require_role(who, "ama")
    expire_due(conn, now)
    return z(_detail(conn, _load(conn, who, sid)))


def _send_sms(app: FastAPI, alert_id: str, now: datetime) -> None:
    """Sends one approved alert's SMS. Failures are left for the tick to retry."""
    try:
        with app.state.pool.connection() as conn:
            dispatch_pending(conn, app.state.settings.sms, now, alert_id=alert_id)
    except Exception:  # noqa: BLE001 - the officer already has their answer; the tick retries
        log.exception("SMS dispatch for %s failed; the scheduled tick will retry", alert_id)


@router.post("/suggestions/{sid}/actions")
def act(
    sid: str,
    conn: Conn,
    who: Caller,
    now: Now,
    request: Request,
    tasks: BackgroundTasks,
    body: dict[str, Any] = Body(...),
):
    """Workflow action: open, edit, approve or reject (contract §6.5)."""
    require_role(who, "ama")
    expire_due(conn, now)
    row = _load(conn, who, sid, lock=True)
    action = body.get("action")
    if not isinstance(action, str):
        raise bad_request('Send {"action": "open" | "edit" | "approve" | "reject", ...}.')
    fields = {k: v for k, v in body.items() if k != "action"}
    try:
        out = apply(suggestion_of(row), action, who.user_id, fields, now)
    except WorkflowError as e:
        raise ApiError(e.status, str(e)) from e

    s, r = out.suggestion, out.suggestion.review
    conn.execute(
        """UPDATE suggestions SET state = %s, locked_by = %s, locked_at = %s, messages = %s,
               review_severity = %s, scope = %s, channels = %s, copy_nadmo = %s, first_approved_by = %s,
               reject_reason = %s, reject_note = %s, updated_at = %s
           WHERE id = %s""",
        (
            s.state,
            s.locked_by,
            s.locked_at,
            json.dumps(r.messages),
            r.severity,
            r.scope,
            json.dumps(r.channels),
            r.copy_nadmo,
            s.first_approved_by,
            s.reject_reason,
            s.reject_note,
            now,
            sid,
        ),
    )
    _audit(conn, now, sid, who, out.audit_action, out.audit_detail)

    if out.send:
        aud = audience(conn, row["kind"], row["zone_id"], r.scope)
        alert_id = new_id("alt", now)
        conn.execute(
            """INSERT INTO alerts (id, suggestion_id, kind, zone_id, scope, severity, title, messages, channels,
                                   is_public, copy_nadmo, sent_at, sent_by, delivery, sms_state)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                alert_id,
                sid,
                row["kind"],
                row["zone_id"],
                r.scope,
                r.severity,
                row["title"],
                json.dumps(r.messages),
                json.dumps(r.channels),
                aud.is_public,
                r.copy_nadmo,
                now,
                who.user_id,
                json.dumps({"total": aud.count, "delivered": 0, "failed": 0}),
                "pending" if r.channels.get("sms") else "none",
            ),
        )
        _audit(
            conn,
            now,
            sid,
            None,
            "send",
            {"alert": alert_id, "recipients": aud.count, "channels": r.channels, "copyNadmo": r.copy_nadmo},
        )
        if r.channels.get("sms"):
            # Commit first so the sender sees the alert. It runs as a background task
            # (on Lambda, Mangum waits for it before returning).
            # If this fails, the scheduled tick sends it within 5 minutes.
            conn.commit()
            tasks.add_task(_send_sms, request.app, alert_id, now)

    return z(_detail(conn, _load(conn, who, sid)))


# ------------------------------------------------------------- alerts ----


@router.get("/alerts")
def list_alerts(
    conn: Conn,
    who: Caller,
    zone: ZoneParam | None = None,
    kind: KindParam | None = None,
    limit: int = Query(50, ge=1, le=200),
):
    """Sent alerts. NADMO: flood alerts copied to them. Citizens: public alerts for one zone."""
    require_role(who, "ama", "nadmo", "citizen")
    where, args = ["true"], {"limit": limit}
    if who.role == "nadmo":
        if kind not in (None, "flood"):
            raise ApiError(403, "NADMO officers can only see flood alerts.")
        where.append("kind = 'flood' AND copy_nadmo")
    if who.role == "citizen":
        if zone is None:
            raise bad_request("Choose a zone.")
        where.append("is_public")
    if zone:
        if who.is_staff:
            check_zone(who, zone)
        where.append("(zone_id = %(zone)s OR scope = 'all')")
        args["zone"] = zone
    if kind:
        where.append("kind = %(kind)s")
        args["kind"] = kind
    rows = conn.execute(
        f"SELECT * FROM alerts WHERE {' AND '.join(where)} ORDER BY sent_at DESC LIMIT %(limit)s", args
    ).fetchall()

    out = []
    for a in rows:
        item = {
            "id": a["id"],
            "kind": a["kind"],
            "zoneId": a["zone_id"],
            "scope": a["scope"],
            "severity": a["severity"],
            "title": a["title"],
            "messages": a["messages"],
            "sentAt": a["sent_at"],
        }
        if who.is_staff:
            acks = conn.execute(
                "SELECT user_id, at FROM alert_acks WHERE alert_id = %s ORDER BY at", (a["id"],)
            ).fetchall()
            item.update(
                {
                    "suggestionId": a["suggestion_id"],
                    "channels": a["channels"],
                    "isPublic": a["is_public"],
                    "copyNadmo": a["copy_nadmo"],
                    "sentBy": a["sent_by"],
                    "delivery": a["delivery"],
                    "acknowledgements": [{"userId": k["user_id"], "at": k["at"]} for k in acks],
                }
            )
        out.append(item)
    return z(out)


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge(alert_id: str, conn: Conn, who: Caller, now: Now):
    """NADMO records that they saw a flood alert. Repeating it is harmless."""
    require_role(who, "nadmo")
    a = conn.execute("SELECT kind, copy_nadmo, zone_id FROM alerts WHERE id = %s", (alert_id,)).fetchone()
    if a is None or a["kind"] != "flood" or not a["copy_nadmo"]:
        raise not_found(f"No flood alert {alert_id} copied to NADMO.")
    check_zone(who, a["zone_id"])
    added = conn.execute(
        "INSERT INTO alert_acks (alert_id, user_id, at) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
        (alert_id, who.user_id, now),
    ).rowcount
    if added:
        _audit(conn, now, alert_id, who, "acknowledge", {})
    at = conn.execute(
        "SELECT at FROM alert_acks WHERE alert_id = %s AND user_id = %s", (alert_id, who.user_id)
    ).fetchone()["at"]
    return z({"alertId": alert_id, "userId": who.user_id, "at": at})


# -------------------------------------------------------------- audit ----


@router.get("/audit")
def audit(conn: Conn, who: Caller, subject: str | None = None, limit: int = Query(100, ge=1, le=500)):
    """Audit entries, newest first. They can never be edited."""
    require_role(who, "ama", "admin")
    rows = conn.execute(
        "SELECT * FROM audit WHERE %(s)s::text IS NULL OR subject = %(s)s ORDER BY id DESC LIMIT %(l)s",
        {"s": subject, "l": limit},
    ).fetchall()
    return z(
        [
            {
                "at": r["at"],
                "subject": r["subject"],
                "who": r["who"],
                "role": r["role"],
                "action": r["action"],
                "detail": r["detail"],
            }
            for r in rows
        ]
    )
