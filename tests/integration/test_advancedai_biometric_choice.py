# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced AI requests with readings need the biometric choice
"""Readings sent to the advanced AI routes need ``PUR-BIOMETRIC``; requests without them do not.

A recommendation or protocol from current readings, a real-time adjustment and a session
outcome recorded with readings are refused without the choice. Withdrawing the choice removes
the readings from the caller's recorded outcomes and keeps the outcomes.
"""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.advancedaicompat import state
from fluctara.api.v1.privacy import get_rights_store, require_biometric_choice, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from tests.overtaking_support import held_after_check, withdraw_beside

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_V3 = "/api/v3/advanced-ai"
_READINGS = {"heart_rate": 64.0, "hrv_rmssd": 45.0, "stress_index": 30.0}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Empty account stores, a fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    state._birth_dates.clear()
    state._user_patterns.clear()
    state._session_outcomes.clear()
    yield
    state._birth_dates.clear()
    state._user_patterns.clear()
    state._session_outcomes.clear()
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _outcome(user_id: str, biometrics: dict[str, float] | None) -> dict[str, object]:
    return {
        "user_id": user_id,
        "goal": "focus",
        "protocol": "deep_focus",
        "effectiveness": 70.0,
        "duration": 600,
        "biometrics": biometrics,
    }


def test_readings_are_refused_and_plain_requests_stay_open() -> None:
    """Every request with readings answers 403; the same requests without them work."""
    user = "advai-consent"
    alice = _as(user)
    for response in (
        alice.post("/api/v1/advancedai/recommend", json={"biometrics": {"hrv_rmssd": 40.0}}),
        alice.post(f"{_V3}/recommend", json={"user_id": user, "current_biometrics": _READINGS}),
        alice.post(
            f"{_V3}/protocol/generate",
            json={"goal": "focus", "user_id": user, "current_state": _READINGS},
        ),
        alice.post(
            f"{_V3}/protocol/real-time-adjust",
            json={
                "session_id": "s1",
                "current_protocol": {"session_duration": 900},
                "current_biometrics": _READINGS,
                "elapsed_seconds": 60,
            },
        ),
        alice.post(f"{_V3}/learn/session", json=_outcome(user, _READINGS)),
    ):
        assert response.status_code == 403, response.request.url
        detail = response.json()["detail"]
        assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assert alice.post("/api/v1/advancedai/recommend", json={}).status_code == 200
    assert alice.post(f"{_V3}/recommend", json={"user_id": user}).status_code == 200
    generate = alice.post(f"{_V3}/protocol/generate", json={"goal": "focus", "user_id": user})
    assert generate.status_code == 200
    assert alice.post(f"{_V3}/learn/session", json=_outcome(user, None)).status_code == 200


def test_withdrawal_removes_readings_from_recorded_outcomes() -> None:
    """The outcome stays; the readings recorded with it go."""
    user = "advai-withdraw"
    get_rights_store().record_grant(
        user,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    alice = _as(user)
    assert alice.post(f"{_V3}/learn/session", json=_outcome(user, _READINGS)).status_code == 200
    assert alice.post(f"{_V3}/learn/session", json=_outcome(user, None)).status_code == 200

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    outcomes = state._session_outcomes[user]
    assert [entry["biometrics"] for entry in outcomes] == [None, None]
    assert [entry["effectiveness"] for entry in outcomes] == [70.0, 70.0]


def test_status_and_outcomes_when_withdrawal_overtakes_learning() -> None:
    """Keep profile flags and ratings while erasing both old and late readings."""
    user = "advai-late"
    client = _as(user)
    consent = "/api/v1/privacy/consent"
    grant = {"purpose": "PUR-BIOMETRIC", "granted": True}
    learn = f"{_V3}/learn/session"
    patterns = f"{_V3}/learn/patterns/{user}"
    status = f"{_V3}/status"
    birth = {"user_id": user, "birth_date": "1990-05-15"}
    assert client.post(consent, json=grant).is_success
    assert client.post(f"{_V3}/biorhythm/set-birthdate", json=birth).is_success
    outcome = _outcome(user, _READINGS)
    assert client.post(learn, json=outcome).is_success
    before = client.get(status).json()
    assert before["users_with_biorhythm"] == before["users_with_patterns"] == 1
    assert state._session_outcomes[user][0]["biometrics"] == _READINGS

    with ThreadPoolExecutor(2) as pool:
        with held_after_check(require_biometric_choice.__code__) as (checked, resume):
            late = pool.submit(client.post, learn, json={**outcome, "effectiveness": 85.0})
            assert checked.wait(60)
            withdrawal = withdraw_beside(
                pool, lambda: client.post(f"{consent}/withdraw/PUR-BIOMETRIC")
            )
            assert not withdrawal.done()
            assert state._session_outcomes[user][0]["biometrics"] is None
            pending = client.get(patterns)
            assert pending.status_code == 503
            assert pending.json()["detail"]["code"] == "consent_cleanup_pending"
            assert client.get(status).json() == before
            resume.set()
            assert late.result(60).is_success
        assert withdrawal.result(60).json() == {"withdrawn": True}

    assert client.get(status).json() == before
    ratings = client.get(patterns).json()["patterns"]["goal_effectiveness"]
    assert ratings == {"focus": [70.0, 85.0]}
    assert [row["biometrics"] for row in state._session_outcomes[user]] == [None, None]
    assert client.post(learn, json=outcome).status_code == 403
    assert client.post(consent, json=grant).is_success
    assert client.post(learn, json=outcome).is_success
    assert [row["biometrics"] for row in state._session_outcomes[user]] == [None, None, _READINGS]


def test_forgetting_counts_only_outcomes_with_readings() -> None:
    """An account without outcomes, or without readings in them, reports nothing."""
    nobody = cast("Session", None)
    assert state.forget_outcome_biometrics("advai-nobody", nobody) == 0
    plain, learn = _as("advai-plain"), f"{_V3}/learn/session"
    assert plain.post(learn, json=_outcome("advai-plain", None)).is_success
    assert plain.post(learn, json=_outcome("advai-plain", {})).is_success
    assert len(state._session_outcomes["advai-plain"]) == 2
    assert state.forget_outcome_biometrics("advai-plain", nobody) == 0


def test_status_requires_an_account() -> None:
    """A request without a bearer token cannot read account state."""
    assert TestClient(create_app()).get(f"{_V3}/status").status_code == 401


def test_status_counts_only_the_callers_birth_date_and_patterns() -> None:
    """Independent account changes leave the other caller's status unchanged."""
    alice, bob = _as("status-alice"), _as("status-bob")
    path = f"{_V3}/status"
    initial = bob.get(path)
    assert initial.status_code == 200
    empty = initial.json()
    assert empty["features"]["biorhythm_calculation"] is True
    assert empty["users_with_biorhythm"] == empty["users_with_patterns"] == 0

    birth = {"user_id": "status-alice", "birth_date": "1990-05-15"}
    assert alice.post(f"{_V3}/biorhythm/set-birthdate", json=birth).status_code == 200
    assert bob.get(path, params={"user_id": "status-alice"}).json() == empty

    learn = f"{_V3}/learn/session"
    assert bob.post(learn, json=_outcome("status-bob", None)).status_code == 200
    for client, expected in ((alice, (1, 0)), (bob, (0, 1))):
        body = client.get(path).json()
        counts = body["users_with_biorhythm"], body["users_with_patterns"]
        assert counts == expected
        assert all(type(value) is int for value in counts)
        assert body["features"] == empty["features"]
        assert body["ai_provider"] == empty["ai_provider"]

    assert alice.post(learn, json=_outcome("status-alice", None)).status_code == 200
    birth["user_id"] = "status-bob"
    assert bob.post(f"{_V3}/biorhythm/set-birthdate", json=birth).status_code == 200
    for client in (alice, bob):
        body = client.get(path).json()
        assert body["users_with_biorhythm"] == body["users_with_patterns"] == 1
