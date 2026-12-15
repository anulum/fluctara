# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frequency API contracts
"""Check numeric responses, layer mapping and session lifetime over authenticated HTTP."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    ("theta", "items", "gamma", "ratio"),
    [(4, 3, 30.0, 7.5), (6, 7, 42.0, 7.0), (8, 12, 80.0, 10.0)],
)
def test_nested_gamma_and_ratio(
    client: TestClient, theta: int, items: int, gamma: float, ratio: float
) -> None:
    """Use the bounded gamma value when reporting cycles per theta cycle."""
    response = client.get(
        "/api/v1/theta-gamma/calculate-gamma", params={"theta_freq": theta, "items": items}
    )
    assert response.status_code == 200
    result = response.json()
    assert result["optimal_gamma"] == gamma
    assert result["gamma_to_theta_ratio"] == ratio


@pytest.mark.parametrize("theta", [3, 9])
def test_theta_range_with_valid_item_count(client: TestClient, theta: int) -> None:
    """Reject theta outside 4–8 Hz even when seven items are requested."""
    response = client.get(
        "/api/v1/theta-gamma/calculate-gamma", params={"theta_freq": theta, "items": 7}
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", "theta_freq"]


def test_completed_session_no_longer_returns_state(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Repeat the owner's successful state request after ending the same session."""
    grant_biometrics("test_user")
    root = "/api/v1/theta-gamma/session"
    started = client.post(f"{root}/start", json={"target": "creativity", "iaf_hz": 9.7})
    assert started.status_code == 200
    session_id = started.json()["session_id"]
    request = {"session_id": session_id, "elapsed_seconds": 30.0}
    active = client.post(f"{root}/state", json=request)
    assert active.status_code == 200
    assert active.json()["session_id"] == session_id
    assert active.json()["remaining_seconds"] > 0

    ended = client.post(f"{root}/{session_id}/end")
    assert ended.status_code == 200
    assert ended.json()["session_id"] == session_id
    completed = client.post(f"{root}/state", json=request)
    assert completed.status_code == 404
    assert completed.json() == {"detail": "Session not found"}


def test_crown_layer_mapping_agrees_in_both_directions(client: TestClient) -> None:
    """Expose layer 15 under the same crown key in both SCPN indexes."""
    response = client.get("/api/v1/chakra/scpn/mapping")
    assert response.status_code == 200
    mapping = response.json()
    assert mapping["layer_to_chakra"]["15"] == "crown"
    assert 15 in mapping["chakra_to_layers"]["crown"]


@pytest.mark.parametrize(
    ("query", "expected_hz"),
    [
        ("age=25", 9.93),
        ("age=30&meditation_experienced=true&adhd=true", 9.65),
        ("age=100", 8.8),
    ],
)
def test_quick_estimate_frequency(client: TestClient, query: str, expected_hz: float) -> None:
    """Check each IAF response field against the expected age and trait estimate."""
    response = client.get(f"/api/v1/iaf/quick-estimate?{query}")
    assert response.status_code == 200
    estimate = response.json()
    assert estimate["estimated_iaf_hz"] == expected_hz
    assert estimate["iaf_hz"] == expected_hz
