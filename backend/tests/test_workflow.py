from datetime import UTC, datetime, timedelta

import pytest

from sca_core.workflow import Review, Suggestion, WorkflowError, apply, should_expire

NOW = datetime(2026, 11, 24, 16, 0, tzinfo=UTC)
A, B = "U-01", "U-02"
DRAFT = Review(messages={"en": "AMA FLOOD ALERT: ...", "tw": "", "ga": ""}, severity="danger")


def sug(**kw):
    base = dict(id="sug_1", severity="danger", state="suggested", review=DRAFT, expires_at=NOW + timedelta(minutes=10))
    base.update(kw)
    return Suggestion(**base)


def opened(by=A, **kw):
    return apply(sug(**kw), "open", by, {}, NOW).suggestion


def test_open_locks_to_officer():
    out = apply(sug(), "open", A, {}, NOW)
    assert out.suggestion.state == "in-review" and out.suggestion.locked_by == A
    assert out.audit_action == "open"


def test_second_officer_cannot_open_while_locked():
    with pytest.raises(WorkflowError, match="Being reviewed by U-01") as e:
        apply(opened(), "open", B, {}, NOW + timedelta(minutes=1))
    assert e.value.status == 409


def test_stale_lock_can_be_taken_over():
    out = apply(opened(), "open", B, {}, NOW + timedelta(minutes=16))
    assert out.suggestion.locked_by == B


def test_edit_records_before_and_after():
    out = apply(opened(), "edit", A, {"messages": {"en": "New text"}}, NOW)
    assert out.suggestion.state == "edited"
    assert out.audit_detail["messages"]["before"]["en"] == "AMA FLOOD ALERT: ..."
    assert out.audit_detail["messages"]["after"]["en"] == "New text"


def test_cannot_edit_without_opening():
    with pytest.raises(WorkflowError, match="Open the suggestion first"):
        apply(sug(), "edit", A, {"messages": {"en": "x"}}, NOW)


def test_cannot_act_on_someone_elses_lock():
    with pytest.raises(WorkflowError, match="Being reviewed"):
        apply(opened(), "approve", B, {}, NOW)


def test_approve_zone_alert_sends():
    out = apply(opened(), "approve", A, {}, NOW)
    assert out.suggestion.state == "sent" and out.send
    assert out.suggestion.first_approved_by == A and out.suggestion.locked_by is None


def test_city_wide_needs_a_different_second_officer():
    first = apply(opened(), "approve", A, {"scope": "all"}, NOW)
    assert first.suggestion.state == "waiting-second" and not first.send

    with pytest.raises(WorkflowError, match="different officer") as e:
        apply(first.suggestion, "approve", A, {}, NOW)
    assert e.value.status == 403

    second = apply(first.suggestion, "approve", B, {}, NOW)
    assert second.suggestion.state == "sent" and second.send


def test_second_officer_cannot_change_the_alert():
    first = apply(opened(), "approve", A, {"scope": "all"}, NOW).suggestion
    with pytest.raises(WorkflowError, match="changed after the first approval"):
        apply(first, "approve", B, {"messages": {"en": "Different"}}, NOW)


def test_second_officer_can_reject():
    first = apply(opened(), "approve", A, {"scope": "all"}, NOW).suggestion
    out = apply(first, "reject", B, {"reason": "Wrong zone"}, NOW)
    assert out.suggestion.state == "rejected"


def test_reject_needs_reason():
    with pytest.raises(WorkflowError, match="reason is required") as e:
        apply(opened(), "reject", A, {"reason": "  "}, NOW)
    assert e.value.status == 400
    out = apply(opened(), "reject", A, {"reason": "False reading or faulty sensor", "note": "DL-MK-02 stuck"}, NOW)
    assert out.suggestion.reject_reason == "False reading or faulty sensor"
    assert out.suggestion.reject_note == "DL-MK-02 stuck"


def test_final_states_are_final():
    sent = apply(opened(), "approve", A, {}, NOW).suggestion
    for action in ("open", "edit", "approve", "reject"):
        with pytest.raises(WorkflowError, match="already sent"):
            apply(sent, action, B, {"reason": "x"}, NOW)


@pytest.mark.parametrize(
    "body, msg",
    [
        ({"messages": {"en": ""}}, "English message"),
        ({"messages": {"fr": "Bonjour"}}, "keys en, tw, ga"),
        ({"severity": "extreme"}, "severity"),
        ({"scope": "city"}, "scope"),
        ({"channels": {"sms": False, "app": False}}, "at least one channel"),
        ({"channels": {"sms": True}}, "channels"),
        ({"copyNadmo": "yes"}, "copyNadmo"),
    ],
)
def test_bad_review_bodies(body, msg):
    with pytest.raises(WorkflowError, match=msg) as e:
        apply(opened(), "approve", A, body, NOW)
    assert e.value.status == 400


def test_unknown_action():
    with pytest.raises(WorkflowError, match="Unknown action"):
        apply(sug(), "delete", A, {}, NOW)


def test_expiry_only_for_unopened_act_now():
    late = NOW + timedelta(minutes=10)
    assert should_expire(sug(), late)
    assert not should_expire(sug(), NOW)
    assert not should_expire(sug(severity="watch"), late)
    assert not should_expire(opened(), late)


def test_expired_suggestion_can_still_be_opened_and_sent():
    expired = sug(state="expired", escalated=True)
    out = apply(expired, "open", B, {}, NOW)
    assert out.suggestion.state == "in-review"
    assert apply(out.suggestion, "approve", B, {}, NOW).send
