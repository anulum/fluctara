# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reported biometric states need the biometric choice and leave with it
"""The optimiser's states and the monitor's samples are biometric.

Real-time adaptation, an outcome that reports states, and monitoring need ``PUR-BIOMETRIC``;
an outcome with only a reward does not. Withdrawing the choice drops the Q-table learned from
the states and the monitoring sessions with their samples.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.intelligence as intel
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.intelligence.monitor import ContinuousMonitor
from fluctara.intelligence.optimizer import ProtocolOptimizer
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_BASE = "/api/v1/intelligence"
_STATES = {"biometric_state": [0.5, 0.5, 0.5, 0.5], "next_biometric_state": [0.6, 0.6, 0.6, 0.6]}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fresh services, a fresh rights store and a private database for every test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    for attr in ("_recommender", "_optimizer", "_monitor"):
        setattr(intel, attr, None)
    intel._hydrated.clear()
    yield
    for attr in ("_recommender", "_optimizer", "_monitor"):
        setattr(intel, attr, None)
    intel._hydrated.clear()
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


def test_biometric_routes_refuse_without_the_choice_and_rewards_stay_open() -> None:
    """States and samples need the choice; a reward alone does not."""
    alice = _as("intel-consent")
    adapt = alice.post(f"{_BASE}/optimize/adapt", json={"biometric_state": [0.5, 0.5, 0.5, 0.5]})
    assert adapt.status_code == 403
    assert adapt.json()["detail"]["purpose"] == "PUR-BIOMETRIC"
    with_states = {"goal": "deep_state", "params": {"volume": 0.6}, "reward": 0.9, **_STATES}
    assert alice.post(f"{_BASE}/optimize/outcome", json=with_states).status_code == 403
    assert alice.post(f"{_BASE}/monitor/start").status_code == 403
    assert (
        alice.post(
            f"{_BASE}/monitor/sample", json={"session_id": "s1", "heart_rate": 64.0}
        ).status_code
        == 403
    )
    reward_only = {"goal": "deep_state", "params": {"volume": 0.6}, "reward": 0.9}
    assert alice.post(f"{_BASE}/optimize/outcome", json=reward_only).status_code == 200


def test_withdrawal_drops_the_learned_policy_and_the_monitoring_sessions() -> None:
    """After a withdrawal the states learned so far and the samples held are gone."""
    random.seed(2)
    _grant("intel-withdraw")
    alice = _as("intel-withdraw")
    outcome = {
        "goal": "deep_state",
        "params": {"beat_frequency": 4.0, "volume": 0.6},
        "reward": 0.9,
        **_STATES,
    }
    assert alice.post(f"{_BASE}/optimize/outcome", json=outcome).status_code == 200
    state = {"biometric_state": [0.5, 0.5, 0.5, 0.5]}
    assert alice.post(f"{_BASE}/optimize/adapt", json=state).json()["basis"] == "learned"
    session_id = alice.post(f"{_BASE}/monitor/start").json()["session_id"]
    sample = alice.post(
        f"{_BASE}/monitor/sample", json={"session_id": session_id, "heart_rate": 64.0}
    )
    assert sample.status_code == 200

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    _grant("intel-withdraw")
    assert alice.post(f"{_BASE}/optimize/adapt", json=state).json()["basis"] == "no_learned_policy"
    assert alice.get(f"{_BASE}/monitor/state/{session_id}").json() == {"error": "not found"}


def test_forgetting_touches_only_the_owner_and_never_creates_services() -> None:
    """A withdrawal before any use creates nothing; forgetting spares other accounts."""
    assert intel.forget_biometric_state("intel-nobody", cast("Session", None)) == 0
    assert intel._optimizer is None and intel._monitor is None
    monitor = ContinuousMonitor()
    mine = monitor.start_session("intel-mine").session_id
    other = monitor.start_session("intel-other").session_id
    assert monitor.forget("intel-mine") == 1
    assert monitor.get_state(mine) == {"error": "not found"}
    assert monitor.get_state(other)["session_id"] == other
    optimizer = ProtocolOptimizer()
    assert optimizer.forget_biometric("intel-mine") is False
