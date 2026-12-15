# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Autonomic metrics need the biometric choice and leave with it
"""LF/HF power, RMSSD, coherence, heart rate and breathing rate are biometric.

A session started with initial metrics, a session update, a recommendation from current
metrics and the state classifier need ``PUR-BIOMETRIC``; a session without metrics and a
goal-only recommendation do not. Withdrawing the choice drops the caller's sessions.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.ans as ans_module
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_BASE = "/api/v1/ans"
_CLASSIFY = {"lf_hf_ratio": 1.2, "rmssd": 40, "heart_rate": 70}
_METRICS = {
    "lf_power": 0.4,
    "hf_power": 0.6,
    "lf_hf_ratio": 0.9,
    "rmssd": 42.0,
    "coherence": 0.6,
    "heart_rate": 64.0,
    "respiratory_rate": 6.0,
}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """An empty session store, a fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    ans_module._SESSIONS.clear()
    yield
    ans_module._SESSIONS.clear()
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _grant(user_id: str) -> None:
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def test_metrics_are_refused_without_the_choice_and_plain_requests_stay_open() -> None:
    """Every request that carries metrics answers 403; goal-only requests still work."""
    alice = _as("ans-consent")
    plain = alice.post(f"{_BASE}/session/start", json={"protocol_type": "balanced"})
    assert plain.status_code == 200
    session_id = plain.json()["session_id"]
    assert alice.post(f"{_BASE}/recommend", json={"goal": "calm"}).status_code == 200
    refused = [
        alice.post(
            f"{_BASE}/session/start",
            json={"protocol_type": "balanced", "initial_metrics": _METRICS},
        ),
        alice.post(
            f"{_BASE}/session/update",
            json={"session_id": session_id, "metrics": _METRICS, "elapsed_seconds": 30.0},
        ),
        alice.post(f"{_BASE}/recommend", json={"goal": "calm", "current_metrics": _METRICS}),
        alice.post(f"{_BASE}/classify", json=_CLASSIFY),
    ]
    for response in refused:
        assert response.status_code == 403
        detail = response.json()["detail"]
        assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    status = alice.get(f"{_BASE}/session/{session_id}/status").json()
    assert status["latest_metrics"] is None
    assert len(ans_module._SESSIONS) == 1


def test_withdrawal_drops_the_sessions_and_spares_other_accounts() -> None:
    """After a withdrawal the caller's sessions and their metrics are gone."""
    for user_id in ("ans-withdraw", "ans-other"):
        _grant(user_id)
    alice = _as("ans-withdraw")
    bob = _as("ans-other")
    started = alice.post(
        f"{_BASE}/session/start",
        json={"protocol_type": "balanced", "initial_metrics": _METRICS},
    )
    assert started.status_code == 200
    session_id = started.json()["session_id"]
    updated = alice.post(
        f"{_BASE}/session/update",
        json={"session_id": session_id, "metrics": _METRICS, "elapsed_seconds": 30.0},
    )
    assert updated.json()["latest_metrics"]["rmssd"] == 42.0
    assert alice.post(f"{_BASE}/classify", json=_CLASSIFY).status_code == 200
    guided = alice.post(f"{_BASE}/recommend", json={"goal": "calm", "current_metrics": _METRICS})
    assert guided.json()["selection_mode"] == "hrv-guided"
    bob_session = bob.post(
        f"{_BASE}/session/start",
        json={"protocol_type": "balanced", "initial_metrics": _METRICS},
    ).json()["session_id"]

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    assert alice.get(f"{_BASE}/session/{session_id}/status").status_code == 404
    assert bob.get(f"{_BASE}/session/{bob_session}/status").status_code == 200
    assert alice.post(f"{_BASE}/classify", json=_CLASSIFY).status_code == 403


def test_forgetting_counts_only_the_owners_sessions() -> None:
    """The forgetter removes the owner's sessions and reports how many."""
    ans_module._SESSIONS.update(
        {
            "ans_a": {"session_id": "ans_a", "user_id": "ans-mine"},
            "ans_b": {"session_id": "ans_b", "user_id": "ans-mine"},
            "ans_c": {"session_id": "ans_c", "user_id": "ans-else"},
        }
    )
    assert ans_module.forget_ans_sessions("ans-mine", cast("Session", None)) == 2
    assert list(ans_module._SESSIONS) == ["ans_c"]
    assert ans_module.forget_ans_sessions("ans-mine", cast("Session", None)) == 0
