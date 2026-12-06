"""AI suggestions, the approval workflow, sent alerts, NADMO acknowledgement, the audit log."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from .. import workflow as wf
from ..db import connection
from .auth import User, require
from .common import iso, optional_user, rt
from .errors import ApiError

router = APIRouter(tags=["workflow"])


def suggestion_json(r: dict, audit_rows: list[dict] | None = None) -> dict:
    out = {
        "id": r["id"], "kind": r["kind"], "zoneId": r["zone_id"], "title": r["title"], "severity": r["severity"],
        "trigger": r["trigger"], "evidence": r["evidence"], "confidence": r["confidence"],
        "topFactors": r["top_factors"], "source": r["source"], "createdAt": iso(r["created_at"]),
        "expiresAt": iso(r["expires_at"]), "draft": r["draft"], "audience": r["audience"], "plan": r["plan"],
        "review": {"state": r["state"], "lockedBy": r["locked_by"], "firstApprover": r["first_approver"],
                   "decision": r["decision"], "decidedAt": iso(r["decided_at"])},
    }
    if audit_rows is not None:
        out["audit"] = [audit_json(a) for a in audit_rows]
    return out


def audit_json(a: dict) -> dict:
    return {"at": iso(a["at"]), "subject": a["subject"], "who": a["who"], "role": a["role"],
            "action": a["action"], "detail": a["detail"]}


@router.get("/suggestions")
def list_suggestions(request: Request, status: Literal["pending", "all"] = "pending",
                     user: User = Depends(require("ama"))) -> list[dict]:
    now = rt(request).now()
    with connection() as conn:
        wf.expire_due(conn, now)
        conn.commit()
        if status == "pending":
            rows = conn.execute(
                """SELECT * FROM suggestions WHERE state = ANY(%s)
                   ORDER BY (severity = 'danger') DESC, created_at DESC""", (list(wf.OPEN_STATES),)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM suggestions ORDER BY created_at DESC LIMIT 200").fetchall()
    return [suggestion_json(r) for r in rows]


@router.get("/suggestions/{sid}")
def get_suggestion(sid: str, request: Request, user: User = Depends(require("ama"))) -> dict:
    now = rt(request).now()
    with connection() as conn:
        wf.expire_due(conn, now)
        conn.commit()
        r = conn.execute("SELECT * FROM suggestions WHERE id = %s", (sid,)).fetchone()
        if not r:
            raise ApiError(404, "not_found", "No such suggestion.")
        audit_rows = conn.execute("SELECT * FROM audit_log WHERE subject = %s ORDER BY id", (sid,)).fetchall()
    return suggestion_json(r, audit_rows)


class Channels(BaseModel):
    sms: bool = True
    app: bool = True


class Messages(BaseModel):
    en: str = Field(max_length=480)
    tw: str = Field(default="", max_length=480)
    ga: str = Field(default="", max_length=480)


class Action(BaseModel):
    action: Literal["open", "approve", "reject"]
    messages: Messages | None = None
    severity: Literal["watch", "danger"] | None = None
    scope: Literal["zone", "all"] = "zone"
    channels: Channels = Channels()
    copyNadmo: bool = False
    reason: str | None = Field(default=None, max_length=200)
    note: str = Field(default="", max_length=1000)


@router.post("/suggestions/{sid}/actions")
def act(sid: str, body: Action, request: Request, user: User = Depends(require("ama"))) -> dict:
    r = rt(request)
    now = r.now()
    with connection() as conn:
        wf.expire_due(conn, now)
        conn.commit()
        with conn.transaction():
            if body.action == "open":
                wf.open_suggestion(conn, sid, user, now)
                result = {"state": "in-review"}
            elif body.action == "reject":
                wf.reject(conn, sid, user, now, body.reason or "", body.note)
                result = {"state": "rejected"}
            else:
                row = conn.execute("SELECT draft, severity FROM suggestions WHERE id = %s", (sid,)).fetchone()
                if not row:
                    raise ApiError(404, "not_found", "No such suggestion.")
                decision = {
                    "messages": body.messages.model_dump() if body.messages else row["draft"],
                    "severity": body.severity or row["severity"], "scope": body.scope,
                    "channels": body.channels.model_dump(), "copyNadmo": body.copyNadmo,
                }
                result = wf.approve(conn, sid, user, now, decision, r.sms)
        conn.execute("UPDATE users SET last_active_at = %s WHERE user_id = %s", (now, user.user_id))
    return result


def alert_json(a: dict) -> dict:
    return {"id": a["id"], "suggestionId": a["suggestion_id"], "kind": a["kind"], "severity": a["severity"],
            "zoneIds": a["zone_ids"], "isPublic": a["is_public"], "messages": a["messages"],
            "channels": a["channels"], "copyNadmo": a["copy_nadmo"], "escalated": a["escalated"],
            "sentAt": iso(a["sent_at"]), "approvedBy": a["approved_by"],
            "delivery": {"total": a["recipients"], "delivered": a["delivered"], "failed": a["failed"]},
            "acknowledgedAt": iso(a["acknowledged_at"]), "acknowledgedBy": a["acknowledged_by"]}


@router.get("/alerts")
def alerts(request: Request, zone: str | None = None, kind: str | None = None,
           user: User | None = Depends(optional_user)) -> list[dict]:
    """Sent alerts. AMA: all. NADMO: flood alerts copied to NADMO or escalated.
    Citizens (no login): public alerts for one zone."""
    now = rt(request).now()
    where, params = ["sent_at <= %(now)s"], {"now": now, "zone": zone, "kind": kind}
    if user is None:
        if not zone:
            raise ApiError(400, "bad_request", "Citizens must choose a zone.")
        where.append("is_public AND NOT escalated")
    elif user.role == "nadmo":
        where.append("kind = 'flood' AND (copy_nadmo OR escalated)")
    elif user.role != "ama":
        raise ApiError(403, "forbidden", "Your role cannot see alerts.")
    if zone:
        where.append("%(zone)s = ANY(zone_ids)")
    if kind:
        where.append("kind = %(kind)s")
    with connection() as conn:
        rows = conn.execute(f"SELECT * FROM alerts WHERE {' AND '.join(where)} ORDER BY sent_at DESC LIMIT 100",
                            params).fetchall()
    out = [alert_json(a) for a in rows]
    if user is None:  # citizens only need the message
        out = [{k: a[k] for k in ("id", "kind", "severity", "zoneIds", "messages", "sentAt")} for a in out]
    return out


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge(alert_id: str, request: Request, user: User = Depends(require("nadmo"))) -> dict:
    now = rt(request).now()
    with connection() as conn, conn.transaction():
        a = conn.execute("SELECT * FROM alerts WHERE id = %s FOR UPDATE", (alert_id,)).fetchone()
        if not a or a["kind"] != "flood" or not (a["copy_nadmo"] or a["escalated"]):
            raise ApiError(404, "not_found", "No such flood alert for NADMO.")
        if a["acknowledged_at"] is None:
            conn.execute("UPDATE alerts SET acknowledged_at = %s, acknowledged_by = %s WHERE id = %s",
                         (now, user.user_id, alert_id))
            wf.audit(conn, now, a["suggestion_id"] or alert_id, user.user_id, user.role, "acknowledged",
                     {"alertId": alert_id})
    return {"acknowledgedAt": iso(a["acknowledged_at"] or now)}


@router.get("/audit")
def audit(subject: str | None = None, user: User = Depends(require("ama", "admin"))) -> list[dict]:
    with connection() as conn:
        if subject:
            rows = conn.execute("SELECT * FROM audit_log WHERE subject = %s ORDER BY id", (subject,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 200").fetchall()
    return [audit_json(a) for a in rows]
