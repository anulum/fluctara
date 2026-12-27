# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Effectiveness scoring needs the biometric choice and leaves with it
"""A biometric baseline and a session's measurements are biometric.

``POST /api/v2/effectiveness/baseline``, ``/calculate`` and the intelligence scorer need
``PUR-BIOMETRIC``. Withdrawing the choice drops the caller's baseline and session scores;
other accounts keep theirs.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.effectiveness_compat import (
    EffectivenessCompatibilityService,
    StoredBaseline,
)
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from tests.effectiveness_accounts import isolated_scores

_BASE = "/api/v2/effectiveness"
_BASELINE = {
    "user_id": "ignored-body-user",
    "heart_rate_avg": 66.0,
    "hrv_rmssd": 42.0,
    "stress_index": 40.0,
}
_CALCULATE = {
    "session_id": "eff-1",
    "user_id": "ignored-body-user",
    "goal": "relaxation",
    "measurements": [
        {"timestamp": "2026-11-19T20:00:00+00:00", "hrv_rmssd": 48.0, "stress_index": 30.0}
    ],
    "session_data": {},
}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep rights and databases private and remove only the named histories."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    try:
        with isolated_scores("eff-consent", "eff-withdraw", "eff-other", "eff-values", "eff-known"):
            yield
    finally:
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


def test_baselines_and_scores_are_refused_without_the_choice() -> None:
    """The baseline, the calculation and the intelligence scorer answer 403."""
    alice = _as("eff-consent")
    for response in (
        alice.post(f"{_BASE}/baseline", json=_BASELINE),
        alice.post(f"{_BASE}/calculate", json=_CALCULATE),
        alice.post("/api/v1/intelligence/effectiveness", json={"baseline": {}, "measurements": {}}),
    ):
        assert response.status_code == 403
        detail = response.json()["detail"]
        assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assert alice.get(f"{_BASE}/baseline/eff-consent").json()["has_baseline"] is False


def test_withdrawal_drops_the_baseline_and_scores() -> None:
    """After a withdrawal the caller's baseline and scores are gone; another's stay."""
    for user_id in ("eff-withdraw", "eff-other"):
        _grant(user_id)
    alice = _as("eff-withdraw")
    bob = _as("eff-other")
    for client in (alice, bob):
        assert client.post(f"{_BASE}/baseline", json=_BASELINE).status_code == 200
        assert client.post(f"{_BASE}/calculate", json=_CALCULATE).status_code == 200
    scored = alice.post(
        "/api/v1/intelligence/effectiveness", json={"baseline": {}, "measurements": {}}
    )
    assert scored.status_code == 200

    assert alice.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }

    assert alice.get(f"{_BASE}/baseline/eff-withdraw").json()["has_baseline"] is False
    assert alice.get(f"{_BASE}/session/eff-1").status_code == 404
    assert alice.get(f"{_BASE}/statistics/eff-withdraw").json()["session_count"] == 0
    assert bob.get(f"{_BASE}/baseline/eff-other").json()["has_baseline"] is True
    assert bob.get(f"{_BASE}/session/eff-1").status_code == 200


def test_cleanup_preserves_a_different_account_with_the_same_session() -> None:
    """Read both accounts through the API after one test history ends."""
    target, neighbour = "eff-withdraw", "eff-other"
    for subject in (target, neighbour):
        _grant(subject)
    alice, bob = _as(target), _as(neighbour)
    for caller in (alice, bob):
        assert caller.post(f"{_BASE}/baseline", json=_BASELINE).status_code == 200
        assert caller.post(f"{_BASE}/calculate", json=_CALCULATE).status_code == 200

    session = f"{_BASE}/session/eff-1"
    before = bob.get(session)
    assert before.status_code == 200
    with isolated_scores(target):
        assert alice.get(session).status_code == 404
        assert not alice.get(f"{_BASE}/baseline/{target}").json()["has_baseline"]
        assert bob.get(session).json() == before.json()
        assert alice.post(f"{_BASE}/calculate", json=_CALCULATE).status_code == 200
    assert alice.get(session).status_code == 404
    assert bob.get(session).json() == before.json()
    assert bob.get(f"{_BASE}/baseline/{neighbour}").json()["has_baseline"]


def test_forgetting_counts_records_and_creates_no_service() -> None:
    """Verify first use in a clean interpreter and count real baseline and score removals."""
    probe = """
from sqlalchemy.orm import Session
from fluctara.api.v1 import effectiveness_compat as scores

with Session() as db:
    print(scores._effectiveness_service is None)
    print(scores.forget_effectiveness("eff-nobody", db))
    print(scores._effectiveness_service is None)
"""
    fresh = subprocess.run(
        [sys.executable, "-c", probe],
        env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        timeout=300,
    )
    assert fresh.stdout.splitlines() == ["True", "0", "True"]
    service = EffectivenessCompatibilityService()
    service.set_baseline("eff-mine", StoredBaseline())
    for session_id in ("s1", "s2"):
        service.calculate_session_effectiveness(session_id, "eff-mine", [], {})
    assert service.forget("eff-mine") == 3
    assert service.forget("eff-mine") == 0


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        (
            {"measurements": {"hrv_rmssd_avg": float("nan")}},
            "measurements['hrv_rmssd_avg'] must be a finite number",
        ),
        (
            {"baseline": {"hrv_rmssd": float("inf")}},
            "baseline['hrv_rmssd'] must be a finite number",
        ),
        (
            {"measurements": {"completion_pct": "full"}},
            "measurements['completion_pct'] must be a finite number",
        ),
        (
            {"measurements": {"completion_pct": True}},
            "measurements['completion_pct'] must be a finite number",
        ),
        (
            {"measurements": {"pause_count": 1.5}},
            "measurements['pause_count'] must be a whole number",
        ),
    ],
)
def test_the_intelligence_scorer_refuses_values_it_cannot_score(
    body: dict[str, dict[str, object]], detail: str
) -> None:
    """A non-finite, non-numeric or fractional count answers 400 instead of a score or a 500."""
    _grant("eff-values")
    # A client that writes NaN or Infinity sends them as bare JSON tokens, which the
    # server's parser accepts; the test client refuses to encode them, so send the text.
    response = _as("eff-values").post(
        "/api/v1/intelligence/effectiveness",
        content=json.dumps(body),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == detail


def test_the_intelligence_scorer_ignores_unknown_keys_and_scores_whole_counts() -> None:
    """Unknown keys are left out as before; a whole-number count given as a float is accepted."""
    _grant("eff-known")
    response = _as("eff-known").post(
        "/api/v1/intelligence/effectiveness",
        json={
            "baseline": {"hrv_rmssd": 40.0, "not_a_field": "x"},
            "measurements": {"hrv_rmssd_avg": 48.0, "pause_count": 2.0, "completion_pct": 1},
            "goal": "relaxation",
        },
    )
    assert response.status_code == 200
    scored = response.json()
    assert 0.0 <= scored["total"] <= 100.0
    assert scored["metrics"]["session_engagement"] == 90.0
