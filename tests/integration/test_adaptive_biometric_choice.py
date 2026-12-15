# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Supplied EEG in adaptive sessions needs the biometric choice
"""The simulated EEG path stays open; EEG supplied by the client needs ``PUR-BIOMETRIC``.

A baseline from ``eeg_samples`` and a sample with ``eeg_data`` are a person's readings.
Withdrawing the choice drops the caller's adaptive sessions; other accounts keep theirs.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.intelligence import adaptive_session_compat
from fluctara.intelligence.adaptive_session_compat import (
    AdaptiveSessionCompatibilityService,
    forget_adaptive_sessions,
)
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_BASE = "/api/v2/adaptive/session"
_EEG: dict[str, Any] = {
    "band_powers": {
        "delta": 24.0,
        "theta": 19.0,
        "alpha": 11.0,
        "smr": 8.0,
        "beta": 14.0,
        "gamma": 5.0,
    },
    "dominant_frequency": 9.5,
    "signal_quality": 0.9,
}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh adaptive service, a fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    monkeypatch.setattr(adaptive_session_compat, "_service", None)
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


def _session(client: TestClient, session_id: str) -> None:
    created = client.post(
        f"{_BASE}/create",
        json={"session_id": session_id, "target_frequency": 10.0, "target_band": "alpha"},
    )
    assert created.status_code == 200


def test_supplied_eeg_is_refused_and_the_simulation_stays_open() -> None:
    """Supplied EEG answers 403; the simulated baseline and sample still work."""
    alice = _as("adaptive-consent")
    _session(alice, "a1")
    for response in (
        alice.post(f"{_BASE}/a1/baseline", json={"eeg_samples": [_EEG]}),
        alice.post(f"{_BASE}/a1/sample", json={"eeg_data": _EEG}),
    ):
        assert response.status_code == 403
        detail = response.json()["detail"]
        assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assert alice.post(f"{_BASE}/a1/baseline", json={"duration_seconds": 1}).status_code == 200
    assert alice.post(f"{_BASE}/a1/sample", json={}).status_code == 200


def test_withdrawal_drops_the_callers_sessions() -> None:
    """After a withdrawal the caller's sessions are gone; another account's stays."""
    for user_id in ("adaptive-withdraw", "adaptive-other"):
        _grant(user_id)
    alice = _as("adaptive-withdraw")
    bob = _as("adaptive-other")
    for client in (alice, bob):
        _session(client, "shared-id")
        assert client.post(f"{_BASE}/shared-id/sample", json={"eeg_data": _EEG}).status_code == 200

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    assert alice.get(f"{_BASE}/shared-id/state").status_code == 404
    assert bob.get(f"{_BASE}/shared-id/state").status_code == 200


def test_forgetting_counts_sessions_and_creates_no_service() -> None:
    """Forgetting before any use creates nothing; it counts only the owner's sessions."""
    assert forget_adaptive_sessions("adaptive-nobody", cast("Session", None)) == 0
    assert adaptive_session_compat._service is None
    service = AdaptiveSessionCompatibilityService()
    for session_id, owner in (("s1", "adaptive-mine"), ("s2", "adaptive-mine"), ("s3", None)):
        service.create_session(
            session_id=session_id, target_frequency=10.0, target_band="alpha", owner=owner
        )
    assert service.forget_owner("adaptive-mine") == 2
    assert list(service.sessions) == ["s3"]
    assert list(service.eeg_sources) == ["s3"]
