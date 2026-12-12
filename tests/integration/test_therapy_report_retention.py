# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy report lifecycle
"""Verify the two authenticated therapy APIs against the same consent record."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine

from fluctara.db.engine import get_session
from fluctara.db.models import AuditEntry, GenericStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app
from fluctara.therapy.suite import TherapySuite

_V1 = "/api/v1/therapy"
_V3 = "/api/v3/therapy"
_CHOICE = "/api/v1/privacy/consent"
_WITHDRAW = _CHOICE + "/withdraw/PUR-BIOMETRIC"
_MEASURE = "/assessments/phq9"
_ANSWERS = {"responses": [1] * 9}
_REPORTS = {
    _V1 + "/mood/entry": {"score": 6, "energy": 7, "anxiety": 2, "sleep_hours": 7.5},
    _V3 + "/mood/entry": {
        "mood_rating": 6,
        "notes": "private-note",
        "activities": ["private-activity"],
    },
    _V1 + _MEASURE + "/score": _ANSWERS,
    _V3 + _MEASURE + "/score": _ANSWERS,
}


def _auth(user: str) -> dict[str, str]:
    """Send requests as a synthetic account using the regular token verifier."""
    return {"Authorization": f"Bearer {create_token(user, get_auth_secret())}"}


def _denied(client: TestClient, user: str) -> None:
    """Exercise every direct read and write and the profile projections."""
    headers = _auth(user)
    for path, body in _REPORTS.items():
        reply = client.post(path, headers=headers, json=body)
        assert reply.status_code == 403, path
        assert reply.json()["detail"]["purpose"] == "PUR-BIOMETRIC"
        assert "private-note" not in reply.text
    for base, suffix in [(_V1, ""), (_V3, "/other")]:
        for read in ("/mood/entries", "/mood/summary", _MEASURE + "/progress"):
            reply = client.get(base + read + suffix, headers=headers)
            assert reply.status_code == 403
            assert reply.json()["detail"]["code"] == "privacy_choice_required"
        for public in ("/assessments", "/crisis-resources"):
            assert client.get(base + public, headers=headers).status_code == 200
    profile = _V1 + "/profile"
    assert client.get(profile, headers=headers).json()["mood_entries"] == []
    updated = client.patch(profile, headers=headers, json={"preferred_framework": "act"})
    assert updated.json()["mood_entries"] == []


def _history(client: TestClient, user: str, expected: int) -> None:
    """The compatibility URL cannot select a different subject."""
    headers = _auth(user)
    for base, suffix, key, count in [
        (_V1, "", "entries", "entries"),
        (_V3, "/other", "history", "entries_count"),
    ]:
        entries = client.get(base + "/mood/entries" + suffix, headers=headers).json()
        assert len(entries["entries"]) == expected
        summary = client.get(base + "/mood/summary" + suffix, headers=headers).json()
        assert summary[count] == expected
        results = client.get(base + _MEASURE + "/progress" + suffix, headers=headers).json()
        assert len(results[key]) == expected
    profile = client.get(_V1 + "/profile", headers=headers).json()
    assert len(profile["mood_entries"]) == expected
    listed = client.get("/api/v1/health-data/observations", headers=headers).json()
    assert listed["count"] == 4 * expected


@pytest.mark.parametrize("withdraw", [False, True])
def test_therapy_reports_follow_choice(
    client: TestClient,
    grant_biometrics: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    withdraw: bool,
) -> None:
    """Purge both stores on refusal or withdrawal, preserving other data after restart."""
    user, other = f"reports-{withdraw}", f"neighbour-{withdraw}"
    if withdraw:
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "unit-therapy-sealing-key")
    headers = _auth(user)
    _denied(client, user)
    for subject in (user, other):
        grant_biometrics(subject)
        for path, body in _REPORTS.items():
            reply = client.post(path, headers=_auth(subject), json=body)
            assert reply.status_code == 200
        _history(client, subject, 1)
    session = client.post(_V1 + "/session/start", headers=headers, json={}).json()["id"]
    opened = client.post(_V3 + "/session/start", headers=headers, json={})
    assert opened.status_code == 200
    sid = opened.json()["session_id"]
    conversation = _V3 + "/session/" + sid
    message = client.post(
        conversation + "/message", headers=headers, json={"message": "Checking in"}
    )
    assert message.status_code == 200
    assert client.post(conversation + "/end", headers=headers, json={}).status_code == 200
    compat = _V3 + "/profile/other"
    assert client.put(compat, headers=headers, json={"goals": ["routine"]}).status_code == 200
    if withdraw:
        assert client.post(_WITHDRAW, headers=headers).json() == {"withdrawn": True}
    else:
        denial = client.post(
            _CHOICE, headers=headers, json={"purpose": "PUR-BIOMETRIC", "granted": False}
        )
        assert denial.status_code == 200
    revived = TestClient(create_app())
    _denied(revived, user)
    profile = revived.get(compat, headers=headers).json()
    assert profile["goals"] == ["routine"] and profile["session_count"] == 1
    assert "mood_entries" not in profile and "assessment_history" not in profile
    assert revived.get(_V1 + "/session/" + session, headers=headers).status_code == 200
    with get_session() as db:
        audit = db.query(AuditEntry).filter_by(user_id=user, resource_type="therapy_session").all()
        assert {row.action for row in audit} == {
            "therapy.session.start",
            "therapy.session.message",
            "therapy.session.end",
        }
        assert all(f"sess_{row.resource_id}" == sid for row in audit)
        rows = db.query(GenericStore).filter_by(user_id=user)
        assert rows.filter_by(engine="therapy", entity_type="outcome").count() == 0
        for engine in ("therapy", "therapy_compat"):
            row = rows.filter_by(engine=engine, entity_type="profile").one()
            assert "private-note" not in row.data_json
            assert "private-activity" not in row.data_json
            assert row.data_json.startswith("{") != withdraw
    grant_biometrics(user)
    _history(revived, user, 0)
    _history(revived, other, 1)
    assert revived.post(_WITHDRAW, headers=headers).json() == {"withdrawn": True}
    assert revived.post(_WITHDRAW, headers=_auth(other)).json() == {"withdrawn": True}


def test_pre_choice_diary_is_hidden_until_purged(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Even an existing legacy diary must stay out of GET and PATCH responses."""
    user = "legacy-diary"
    with get_session() as db:
        TherapySuite(db).log_mood(user, 7, 7, 4, 8)
    _denied(client, user)
    tracker = "/api/v1/health-data/"
    for path, count in [
        ("observations", "count"),
        ("today?time_zone=UTC", "count"),
        ("trends/mood", "projected_entries"),
    ]:
        assert client.get(tracker + path, headers=_auth(user)).json()[count] == 0
    reply = client.post(
        _CHOICE, headers=_auth(user), json={"purpose": "PUR-BIOMETRIC", "granted": False}
    )
    assert reply.status_code == 200
    grant_biometrics(user)
    _history(client, user, 0)


def test_each_submission_appends_once_on_a_new_account(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A fresh profile and outcome each get one append even with unknown row counts."""
    user = "first-reports"
    grant_biometrics(user)
    for expected in (1, 2):
        for path, body in _REPORTS.items():
            assert client.post(path, headers=_auth(user), json=body).status_code == 200
        _history(client, user, expected)
    assert client.post(_WITHDRAW, headers=_auth(user)).json() == {"withdrawn": True}


@pytest.mark.parametrize("path", list(_REPORTS))
def test_withdrawal_orders_first_report(
    client: TestClient, grant_biometrics: Callable[[str], None], path: str
) -> None:
    """Suspend an admitted insert until the rights store shows withdrawal."""
    user = f"race-{list(_REPORTS).index(path)}"
    headers = _auth(user)
    grant_biometrics(user)
    reached, proceed = Event(), Event()

    def pause_insert(
        connection: object,
        cursor: object,
        statement: str,
        parameters: Any,
        context: object,
        executemany: bool,
    ) -> None:
        """Stop only this account's first SQL insert, without replacing the database."""
        values = parameters.values() if isinstance(parameters, dict) else parameters
        if "INSERT INTO generic_store" in statement and user in values and not reached.is_set():
            reached.set()
            assert proceed.wait(timeout=15)

    event.listen(Engine, "before_cursor_execute", pause_insert)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            writer = pool.submit(client.post, path, headers=headers, json=_REPORTS[path])
            try:
                assert reached.wait(timeout=10)
                withdrawal = pool.submit(client.post, _WITHDRAW, headers=headers)
                deadline = monotonic() + 10
                while True:
                    choice = client.post(
                        "/api/v1/privacy/processing/check",
                        headers=headers,
                        json={"purpose": "PUR-BIOMETRIC", "action": "collect"},
                    )
                    if choice.json()["reason"] == "withdrawn":
                        break
                    assert monotonic() < deadline, "Withdrawal never reached the rights store"
            finally:
                proceed.set()
            assert writer.result(timeout=10).status_code == 200
            assert withdrawal.result(timeout=10).json() == {"withdrawn": True}
    finally:
        event.remove(Engine, "before_cursor_execute", pause_insert)
    grant_biometrics(user)
    _history(client, user, 0)
