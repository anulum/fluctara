# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recommenders and analyses that take readings need the biometric choice
"""Readings sent to the coach, predictor and therapy analyses need ``PUR-BIOMETRIC``.

They keep nothing, but the readings are biometric; the same requests without readings, such
as a self-assessment or a text alone, need no choice.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_READINGS = {"heart_rate": 68.0, "hrv_rmssd": 44.0}
_TEXT = {"text": "I feel calm and focused today."}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def test_readings_are_refused_and_plain_requests_stay_open() -> None:
    """With readings each request answers 403; without them it works."""
    alice = _as("rec-consent")
    for response in (
        alice.post("/api/v2/coach/recommend", json={"biometrics": _READINGS}),
        alice.post("/api/v2/predictor/recommend", json={"biometrics": _READINGS}),
        alice.post("/api/v3/therapy/analyze/text", json={**_TEXT, "biometrics": _READINGS}),
        alice.post(
            "/api/v3/therapy/analyze/biometric-fusion", json={**_TEXT, "biometrics": _READINGS}
        ),
    ):
        assert response.status_code == 403, response.request.url
        detail = response.json()["detail"]
        assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")
    assessment = {
        "state_assessment": {
            "stress_level": 4,
            "energy_level": 6,
            "focus_level": 5,
            "mood_level": 7,
        }
    }
    assert alice.post("/api/v2/coach/recommend", json=assessment).status_code == 200
    assert alice.post("/api/v2/predictor/recommend", json={}).status_code == 200
    assert alice.post("/api/v3/therapy/analyze/text", json=_TEXT).status_code == 200
    fusion = alice.post("/api/v3/therapy/analyze/biometric-fusion", json=_TEXT)
    assert fusion.status_code == 400


def test_the_choice_opens_the_readings() -> None:
    """With the choice the readings are used."""
    get_rights_store().record_grant(
        "rec-granted",
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    alice = _as("rec-granted")
    assert alice.post("/api/v2/coach/recommend", json={"biometrics": _READINGS}).status_code == 200
    assert (
        alice.post("/api/v2/predictor/recommend", json={"biometrics": _READINGS}).status_code == 200
    )
    fusion = alice.post(
        "/api/v3/therapy/analyze/biometric-fusion", json={**_TEXT, "biometrics": _READINGS}
    )
    assert fusion.json()["biometrics_included"] is True
