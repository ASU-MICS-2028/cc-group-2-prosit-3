"""Accounts: profile, password change, forgot/reset links, invitations, lockout."""
from __future__ import annotations

import re

import psycopg

from test_api import api, login  # noqa: F401  (fixture and helper)

V = "/api/v1"


def _outbox(api, admin):
    return api.get(f"{V}/outbox", headers=admin).json()


def _token(link: str) -> str:
    return re.search(r"token=([\w-]+)", link).group(1)


def _invite(api, admin, email="ama.new@example.org", role="ama"):
    r = api.post(f"{V}/users", json={"name": "New Officer", "email": email, "role": role, "zone": "all"}, headers=admin)
    assert r.status_code == 201
    mail = _outbox(api, admin)[0]
    assert mail["to"] == email and "invited" in mail["subject"].lower()
    return r.json()["id"], _token(mail["link"])


def _activate(api, admin, email="ama.new@example.org", password="green lagoon morning"):
    uid, tok = _invite(api, admin, email)
    assert api.get(f"{V}/auth/reset/{tok}").json()["purpose"] == "invite"
    assert api.post(f"{V}/auth/reset", json={"token": tok, "newPassword": password}).status_code == 200
    return uid


def test_invite_link_activates_account_once(api):
    admin = login(api, "admin@demo.sca")
    uid, tok = _invite(api, admin)
    # invited accounts cannot sign in yet
    assert api.post(f"{V}/auth/login", json={"email": "ama.new@example.org", "password": "x" * 10}).status_code == 401
    weak = api.post(f"{V}/auth/reset", json={"token": tok, "newPassword": "password123"})
    assert weak.status_code == 400 and "common" in weak.json()["error"]["message"]
    assert api.post(f"{V}/auth/reset", json={"token": tok, "newPassword": "green lagoon morning"}).status_code == 200
    # single use
    assert api.post(f"{V}/auth/reset", json={"token": tok, "newPassword": "another long phrase"}).status_code == 400
    r = api.post(f"{V}/auth/login", json={"email": "AMA.NEW@example.org", "password": "green lagoon morning"})
    assert r.status_code == 200 and r.json()["user"]["status"] == "active"


def test_profile_edit_and_validation(api):
    h = login(api, "ama1@demo.sca")
    r = api.patch(f"{V}/me", json={"name": "  Ama   Mensah ", "phone": "+233 24 123 4567", "jobTitle": "Flood desk", "language": "tw"}, headers=h)
    assert r.status_code == 200
    me = r.json()
    assert (me["name"], me["phone"], me["jobTitle"], me["language"]) == ("Ama Mensah", "+233 24 123 4567", "Flood desk", "tw")
    assert api.patch(f"{V}/me", json={"phone": "call me"}, headers=h).status_code == 400
    assert api.patch(f"{V}/me", json={"language": "fr"}, headers=h).status_code == 400
    # role cannot be changed through the profile
    api.patch(f"{V}/me", json={"role": "admin", "name": "Ama Mensah"}, headers=h)
    assert api.get(f"{V}/me", headers=h).json()["role"] == "ama"


def test_change_password_signs_out_other_sessions(api):
    admin = login(api, "admin@demo.sca")
    _activate(api, admin)
    a = api.post(f"{V}/auth/login", json={"email": "ama.new@example.org", "password": "green lagoon morning"}).json()["token"]
    b = api.post(f"{V}/auth/login", json={"email": "ama.new@example.org", "password": "green lagoon morning"}).json()["token"]
    ha, hb = {"Authorization": f"Bearer {a}"}, {"Authorization": f"Bearer {b}"}
    wrong = api.post(f"{V}/me/password", json={"currentPassword": "nope", "newPassword": "blue harbour evening"}, headers=ha)
    assert wrong.status_code == 400
    r = api.post(f"{V}/me/password", json={"currentPassword": "green lagoon morning", "newPassword": "blue harbour evening"}, headers=ha)
    assert r.status_code == 200
    assert api.get(f"{V}/me", headers=hb).status_code == 401  # other session signed out
    assert api.get(f"{V}/me", headers={"Authorization": f"Bearer {r.json()['token']}"}).status_code == 200
    assert api.post(f"{V}/auth/login", json={"email": "ama.new@example.org", "password": "blue harbour evening"}).status_code == 200


def test_demo_accounts_keep_their_password(api):
    h = login(api, "ama1@demo.sca")
    r = api.post(f"{V}/me/password", json={"currentPassword": "demo1234", "newPassword": "blue harbour evening"}, headers=h)
    assert r.status_code == 409
    api.post(f"{V}/auth/forgot", json={"email": "ama1@demo.sca"})
    admin = login(api, "admin@demo.sca")
    assert not [m for m in _outbox(api, admin) if m["to"] == "ama1@demo.sca"]


def test_forgot_password_same_answer_and_single_use_link(api):
    admin = login(api, "admin@demo.sca")
    _activate(api, admin)
    known = api.post(f"{V}/auth/forgot", json={"email": "ama.new@example.org"})
    unknown = api.post(f"{V}/auth/forgot", json={"email": "nobody@example.org"})
    assert known.status_code == unknown.status_code == 200 and known.json() == unknown.json()
    mail = _outbox(api, admin)[0]
    assert mail["to"] == "ama.new@example.org" and "reset" in mail["subject"].lower()
    assert mail["link"].startswith("http://localhost:5173/#/reset?token=")
    tok = _token(mail["link"])
    with psycopg.connect(api.db) as conn:  # only a hash is stored
        assert conn.execute("SELECT count(*) FROM password_tokens WHERE token_hash = %s", (tok,)).fetchone()[0] == 0
    assert api.post(f"{V}/auth/reset", json={"token": tok, "newPassword": "red sunset over osu"}).status_code == 200
    assert api.get(f"{V}/auth/reset/{tok}").status_code == 400
    assert api.post(f"{V}/auth/login", json={"email": "ama.new@example.org", "password": "red sunset over osu"}).status_code == 200


def test_newer_link_replaces_older_and_requests_are_limited(api):
    admin = login(api, "admin@demo.sca")
    _activate(api, admin)
    for _ in range(5):
        api.post(f"{V}/auth/forgot", json={"email": "ama.new@example.org"})
    links = [m["link"] for m in _outbox(api, admin) if m["to"] == "ama.new@example.org" and "Reset" in m["subject"]]
    assert len(links) == 3  # at most 3 per 15 minutes
    assert api.get(f"{V}/auth/reset/{_token(links[-1])}").status_code == 400  # oldest no longer works
    assert api.get(f"{V}/auth/reset/{_token(links[0])}").status_code == 200


def test_lockout_after_five_wrong_passwords_and_admin_unlock(api):
    admin = login(api, "admin@demo.sca")
    uid = _activate(api, admin)
    for _ in range(5):
        api.post(f"{V}/auth/login", json={"email": "ama.new@example.org", "password": "wrong password here"})
    r = api.post(f"{V}/auth/login", json={"email": "ama.new@example.org", "password": "green lagoon morning"})
    assert r.status_code == 423 and r.json()["error"]["code"] == "locked"
    assert [u for u in api.get(f"{V}/users", headers=admin).json() if u["id"] == uid][0]["locked"] is True
    assert api.post(f"{V}/users/{uid}/reset-password", headers=admin).status_code == 200
    assert api.post(f"{V}/auth/login", json={"email": "ama.new@example.org", "password": "green lagoon morning"}).status_code == 200
    # demo accounts are never locked
    for _ in range(6):
        api.post(f"{V}/auth/login", json={"email": "ama1@demo.sca", "password": "wrong"})
    assert api.post(f"{V}/auth/login", json={"email": "ama1@demo.sca", "password": "demo1234"}).status_code == 200


def test_outbox_is_admin_only(api):
    assert api.get(f"{V}/outbox", headers=login(api, "ama1@demo.sca")).status_code == 403
