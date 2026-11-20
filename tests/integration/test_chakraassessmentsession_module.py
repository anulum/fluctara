# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Chakra Assessment Session Integration Tests
"""Integration tests for the chakra assessment session router."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the routes; the biometric choice has its own tests."""
    monkeypatch.setattr(
        "fluctara.api.v1.chakraassessmentsession._require_biometric_choice", lambda user_id: None
    )


def test_session_flow(client: TestClient) -> None:
    # A query user_id is ignored; the session belongs to the token user.
    started = client.post(
        "/api/v1/analytics/session/start",
        params={"user_id": "u1", "preset_id": "chakra-a", "goal": "balance"},
    )
    assert started.status_code == 200
    started_data = started.json()
    assert started_data["status"] == "ok"
    session = started_data["session"]
    session_id = session["session_id"]
    assert session["user_id"] == "test_user"
    assert session["preset_id"] == "chakra-a"
    assert session["goal"] == "balance"

    fetched = client.get(f"/api/v1/analytics/session/{session_id}")
    assert fetched.status_code == 200
    assert fetched.json()["session"]["session_id"] == session_id

    freq = client.post(
        f"/api/v1/analytics/session/{session_id}/log/frequency",
        params={"carrier_freq": 396.0, "beat_freq": 7.83, "duration_secs": 12.0},
    )
    assert freq.status_code == 200

    chakra = client.post(
        f"/api/v1/analytics/session/{session_id}/log/chakra",
        params={"chakra_num": 1, "duration_secs": 8.0},
    )
    assert chakra.status_code == 200

    scpn = client.post(
        f"/api/v1/analytics/session/{session_id}/log/scpn",
        params={"layers": "1, 3, 5"},
    )
    assert scpn.status_code == 200

    biofeedback = client.post(
        f"/api/v1/analytics/session/{session_id}/log/biofeedback",
        params={"hrv_coherence": 0.82, "brain_state": "calm", "arousal": 0.22},
    )
    assert biofeedback.status_code == 200

    ended = client.post(
        f"/api/v1/analytics/session/{session_id}/end",
        params={"rating": 5, "notes": "steady", "outcomes": "balanced"},
    )
    assert ended.status_code == 200
    ended_data = ended.json()["session"]
    assert ended_data["ended_at"] is not None
    assert ended_data["rating"] == 5
    assert ended_data["notes"] == "steady"
    assert ended_data["outcomes"] == "balanced"


def test_missing_session_returns_404(client: TestClient) -> None:
    response = client.get("/api/v1/analytics/session/nonexistent")
    assert response.status_code == 404
