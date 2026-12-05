"""Alert approval workflow (design brief §8, data contract §6.5).

    suggested ──open──► in-review ──edit──► edited
        │                  │  │               │
        │                  │  └──approve──────┴──► sent              (one zone)
        │                  │                   └─► waiting-second    (all zones)
        │                  │                          └─approve by a DIFFERENT officer─► sent
        │                  └──reject (reason required)──► rejected
        └── act-now suggestion not opened in time ──► expired (escalated; can still be opened)

Pure functions: no database. The API loads a suggestion, calls `apply`, and
stores the result and the audit entry in one transaction.
"""

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Literal

State = Literal["suggested", "in-review", "edited", "waiting-second", "sent", "rejected", "expired"]
Action = Literal["open", "edit", "approve", "reject"]

PENDING: tuple[State, ...] = ("suggested", "in-review", "edited", "waiting-second", "expired")
FINAL: tuple[State, ...] = ("sent", "rejected")
# An officer who opened a suggestion and walked away does not block it forever.
LOCK_TIMEOUT = timedelta(minutes=15)
# Act-now suggestions not opened within this time escalate (design brief §8.1).
ESCALATE_AFTER = timedelta(minutes=10)
LANGUAGES = ("en", "tw", "ga")


class WorkflowError(Exception):
    """The action is not allowed now. `status` is the HTTP status to return."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Review:
    """What the officer will send. Starts as the generated draft."""

    messages: dict[str, str]
    severity: str
    scope: str = "zone"
    channels: dict[str, bool] = field(default_factory=lambda: {"sms": True, "app": True})
    copy_nadmo: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "messages": self.messages,
            "severity": self.severity,
            "scope": self.scope,
            "channels": self.channels,
            "copyNadmo": self.copy_nadmo,
        }


@dataclass(frozen=True)
class Suggestion:
    id: str
    severity: str
    state: State
    review: Review
    expires_at: datetime
    locked_by: str | None = None
    locked_at: datetime | None = None
    first_approved_by: str | None = None
    reject_reason: str | None = None
    reject_note: str | None = None
    escalated: bool = False


@dataclass(frozen=True)
class Outcome:
    suggestion: Suggestion
    audit_action: str
    audit_detail: dict[str, Any]
    send: bool = False  # true when the alert should go out now


def parse_review(body: dict[str, Any], current: Review) -> Review:
    """Validate the review fields of an `edit` or `approve` body. Missing fields keep their value."""
    messages = body.get("messages", current.messages)
    if not isinstance(messages, dict) or set(messages) - set(LANGUAGES):
        raise WorkflowError("messages must be an object with keys en, tw, ga.", 400)
    if not all(isinstance(v, str) for v in messages.values()):
        raise WorkflowError("Each message must be text.", 400)
    messages = {lang: messages.get(lang, "").strip() for lang in LANGUAGES}
    if not messages["en"]:
        raise WorkflowError("The English message cannot be empty.", 400)

    severity = body.get("severity", current.severity)
    if severity not in ("watch", "danger"):
        raise WorkflowError("severity must be 'watch' or 'danger'.", 400)
    scope = body.get("scope", current.scope)
    if scope not in ("zone", "all"):
        raise WorkflowError("scope must be 'zone' or 'all'.", 400)
    channels = body.get("channels", current.channels)
    if (
        not isinstance(channels, dict)
        or set(channels) != {"sms", "app"}
        or not all(isinstance(v, bool) for v in channels.values())
    ):
        raise WorkflowError('channels must be {"sms": true|false, "app": true|false}.', 400)
    if not any(channels.values()):
        raise WorkflowError("Choose at least one channel.", 400)
    copy_nadmo = body.get("copyNadmo", current.copy_nadmo)
    if not isinstance(copy_nadmo, bool):
        raise WorkflowError("copyNadmo must be true or false.", 400)
    return Review(messages, severity, scope, dict(channels), copy_nadmo)


def _diff(before: Review, after: Review) -> dict[str, Any]:
    b, a = before.as_dict(), after.as_dict()
    return {k: {"before": b[k], "after": a[k]} for k in a if a[k] != b[k]}


def _lock_is_live(s: Suggestion, now: datetime) -> bool:
    return s.locked_by is not None and s.locked_at is not None and now - s.locked_at < LOCK_TIMEOUT


def _require_lock(s: Suggestion, officer: str, now: datetime) -> None:
    if s.state not in ("in-review", "edited"):
        raise WorkflowError(f"Open the suggestion first (it is '{s.state}').")
    if s.locked_by != officer:
        if _lock_is_live(s, now):
            raise WorkflowError(f"Being reviewed by {s.locked_by}.")
        raise WorkflowError("Your review lock ran out. Open the suggestion again.")


def apply(s: Suggestion, action: str, officer: str, body: dict[str, Any], now: datetime) -> Outcome:
    """Apply one workflow action by an AMA officer."""
    if s.state in FINAL:
        raise WorkflowError(f"This suggestion is already {s.state}.")

    if action == "open":
        if s.state == "waiting-second":
            # Second officer looks at it; nothing changes until they approve or reject.
            return Outcome(s, "open", {"state": s.state})
        if s.locked_by not in (None, officer) and _lock_is_live(s, now) and s.state in ("in-review", "edited"):
            raise WorkflowError(f"Being reviewed by {s.locked_by}.")
        state: State = "edited" if s.state == "edited" else "in-review"
        new = replace(s, state=state, locked_by=officer, locked_at=now)
        return Outcome(new, "open", {"from": s.state})

    if action == "edit":
        _require_lock(s, officer, now)
        review = parse_review(body, s.review)
        changes = _diff(s.review, review)
        if not changes:
            return Outcome(replace(s, locked_at=now), "edit", {})
        return Outcome(replace(s, state="edited", review=review, locked_at=now), "edit", changes)

    if action == "approve":
        if s.state == "waiting-second":
            if officer == s.first_approved_by:
                raise WorkflowError("A different officer must give the second approval.", 403)
            if body and parse_review(body, s.review) != s.review:
                raise WorkflowError("The alert changed after the first approval. Reject it, or approve it as it is.")
            new = replace(s, state="sent", locked_by=None, locked_at=None)
            return Outcome(new, "approve", {"second": True, "firstApprovedBy": s.first_approved_by}, send=True)

        _require_lock(s, officer, now)
        review = parse_review(body, s.review)
        detail: dict[str, Any] = {"changes": _diff(s.review, review)} if review != s.review else {}
        if review.scope == "all":
            new = replace(
                s, state="waiting-second", review=review, first_approved_by=officer, locked_by=None, locked_at=None
            )
            return Outcome(new, "approve", {**detail, "waitingForSecond": True})
        new = replace(s, state="sent", review=review, first_approved_by=officer, locked_by=None, locked_at=None)
        return Outcome(new, "approve", detail, send=True)

    if action == "reject":
        reason = (body.get("reason") or "").strip()
        note = (body.get("note") or "").strip()
        if not reason:
            raise WorkflowError("A reason is required to reject.", 400)
        if s.state != "waiting-second":
            _require_lock(s, officer, now)
        new = replace(
            s, state="rejected", reject_reason=reason, reject_note=note or None, locked_by=None, locked_at=None
        )
        return Outcome(new, "reject", {"reason": reason, "note": note})

    raise WorkflowError(f"Unknown action {action!r}. Use open, edit, approve or reject.", 400)


def should_expire(s: Suggestion, now: datetime) -> bool:
    """Act-now suggestions nobody has opened by `expires_at` escalate."""
    return s.state == "suggested" and s.severity == "danger" and now >= s.expires_at
