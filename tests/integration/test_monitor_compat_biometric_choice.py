# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Continuous monitoring needs the biometric choice and leaves with it
"""Monitoring readings and baselines are biometric.

Starting a session, adding a sample and setting or calculating a baseline need
``PUR-BIOMETRIC``. Withdrawing the choice drops the caller's sessions with their samples and
alerts, and the caller's baseline; other accounts keep theirs.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.intelligence import continuous_monitor_compat
from fluctara.intelligence.continuous_monitor_compat import (
    ContinuousMonitorCompatibilityService,
    forget_monitor_readings,
)
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_BASE = "/api/v2/monitor"


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh monitoring service, a fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    monkeypatch.setattr(continuous_monitor_compat, "_service", None)
    yield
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


def test_readings_and_baselines_are_refused_without_the_choice() -> None:
    """Every route that takes a reading answers 403 and stores nothing."""
    alice = _as("monitor-consent")
    refused = [
        alice.post(f"{_BASE}/session/start", json={"sources": ["manual"]}),
        alice.post(f"{_BASE}/session/s1/sample", json={"heart_rate": 64.0}),
        alice.post(f"{_BASE}/baseline", json={"avg_heart_rate": 62.0}),
        alice.post(f"{_BASE}/baseline/calculate", json={"samples": [{"heart_rate": 61.0}]}),
    ]
    for response in refused:
        assert response.status_code == 403
        detail = response.json()["detail"]
        assert detail["purpose"] == "PUR-BIOMETRIC"
        assert detail["reason"] == "missing_grant"
    status = alice.get(f"{_BASE}/status").json()
    assert status["total_sessions"] == 0
    assert status["baselines_stored"] == 0


def test_withdrawal_drops_the_sessions_samples_and_baseline() -> None:
    """After a withdrawal the caller's monitoring data is gone; another account's stays."""
    for user in ("monitor-withdraw", "monitor-other"):
        _grant(user)
    alice = _as("monitor-withdraw")
    bob = _as("monitor-other")
    assert alice.post(f"{_BASE}/baseline", json={"avg_heart_rate": 62.0}).status_code == 200
    session_id = alice.post(f"{_BASE}/session/start", json={"sources": ["manual"]}).json()[
        "session_id"
    ]
    sample = alice.post(f"{_BASE}/session/{session_id}/sample", json={"heart_rate": 64.0})
    assert sample.json()["sample_count"] == 1
    bob_session = bob.post(f"{_BASE}/session/start", json={"sources": ["manual"]}).json()[
        "session_id"
    ]
    assert bob.post(f"{_BASE}/baseline", json={"avg_heart_rate": 58.0}).status_code == 200

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    assert alice.get(f"{_BASE}/session/{session_id}/state").status_code == 404
    assert alice.get(f"{_BASE}/baseline/monitor-withdraw").json() == {
        "valid": False,
        "message": "No baseline set",
    }
    assert alice.post(f"{_BASE}/session/start", json={"sources": ["manual"]}).status_code == 403
    assert bob.get(f"{_BASE}/session/{bob_session}/state").status_code == 200
    assert bob.get(f"{_BASE}/baseline/monitor-other").json()["avg_heart_rate"] == 58.0


def test_forgetting_counts_what_went_and_never_creates_the_service() -> None:
    """A withdrawal before any use creates nothing; the count names sessions and a baseline."""
    assert forget_monitor_readings("monitor-nobody", cast("Session", None)) == 0
    assert continuous_monitor_compat._service is None
    service = ContinuousMonitorCompatibilityService()
    active = service.start_session("monitor-mine", ["manual"])["session_id"]
    done = service.start_session("monitor-mine", ["manual"])["session_id"]
    service.stop_session(done)
    service.set_baseline("monitor-mine", {"avg_heart_rate": 60.0})
    assert service.forget("monitor-mine") == 3
    assert active not in service.sessions and done not in service.sessions
    assert active not in service._alert_managers
    assert service.forget("monitor-mine") == 0
    service.start_session("monitor-session-only", ["manual"])
    assert service.forget("monitor-session-only") == 1
