# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Theta Gamma Module
"""Integration tests for the theta-gamma parity module.

Six dimensions are covered: empty inputs, error handling, negative
cases, pipeline roundtrips, and wall-clock budget.
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.unit._perf_budget import perf_budget


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('theta_gamma_test', _AUTH_SECRET)}"
    return c


def test_theta_gamma_protocols_lists_catalogue(client: TestClient) -> None:
    response = client.get("/api/v1/theta-gamma/protocols")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_count"] == 6
    assert len(payload["protocols"]) == 6


def test_theta_gamma_protocols_include_memory_encoding(client: TestClient) -> None:
    response = client.get("/api/v1/theta-gamma/protocols")
    assert response.status_code == 200
    names = {protocol["target"] for protocol in response.json()["protocols"]}
    assert "memory_encoding" in names


def test_theta_gamma_protocol_lookup_memory_goal(client: TestClient) -> None:
    response = client.get("/api/v1/theta-gamma/protocols/memory")
    assert response.status_code == 200
    assert response.json()["target"] == "memory_encoding"


def test_theta_gamma_protocol_lookup_unknown_goal_returns_404(client: TestClient) -> None:
    response = client.get("/api/v1/theta-gamma/protocols/unknown-goal")
    assert response.status_code == 404


def test_theta_gamma_personalize_requires_body(client: TestClient) -> None:
    response = client.post("/api/v1/theta-gamma/personalize", json={})
    assert response.status_code == 422


def test_theta_gamma_personalize_invalid_target_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/v1/theta-gamma/personalize",
        json={"target": "made_up", "iaf_hz": 10.0},
    )
    assert response.status_code == 400


def test_theta_gamma_personalize_roundtrip_iaf_adjusts_frequencies(client: TestClient) -> None:
    response = client.post(
        "/api/v1/theta-gamma/personalize",
        json={"target": "memory_encoding", "iaf_hz": 11.5},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["protocol_name"] == "Memory Encoding Enhancement"
    assert payload["personalized_parameters"]["theta_frequency"] >= 5.0
    assert payload["personalized_parameters"]["gamma_frequency"] >= 30.0


def test_theta_gamma_start_requires_body(client: TestClient) -> None:
    response = client.post("/api/v1/theta-gamma/session/start", json={})
    assert response.status_code == 422


def test_theta_gamma_start_invalid_target_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/v1/theta-gamma/session/start",
        json={"target": "nope", "iaf_hz": 10.0},
    )
    assert response.status_code == 400


def test_theta_gamma_start_and_state_roundtrip(client: TestClient) -> None:
    started = client.post(
        "/api/v1/theta-gamma/session/start",
        json={"target": "working_memory", "iaf_hz": 10.2},
    )
    assert started.status_code == 200
    session_id = started.json()["session_id"]

    state = client.post(
        "/api/v1/theta-gamma/session/state",
        json={"session_id": session_id, "elapsed_seconds": 90.0},
    )
    assert state.status_code == 200
    payload = state.json()
    assert payload["session_id"] == session_id
    assert payload["parameters"]["coupling_strength"] > 0


def test_theta_gamma_state_unknown_session_returns_404(client: TestClient) -> None:
    response = client.post(
        "/api/v1/theta-gamma/session/state",
        json={"session_id": "missing", "elapsed_seconds": 30.0},
    )
    assert response.status_code == 404


def test_theta_gamma_adjust_unknown_session_returns_404(client: TestClient) -> None:
    response = client.post(
        "/api/v1/theta-gamma/session/adjust",
        json={"session_id": "missing", "delta": 0.05},
    )
    assert response.status_code == 404


def test_theta_gamma_adjust_updates_strength(client: TestClient) -> None:
    started = client.post(
        "/api/v1/theta-gamma/session/start",
        json={"target": "attention", "iaf_hz": 10.0},
    )
    session_id = started.json()["session_id"]

    adjusted = client.post(
        "/api/v1/theta-gamma/session/adjust",
        json={"session_id": session_id, "delta": 0.08},
    )
    assert adjusted.status_code == 200
    assert adjusted.json()["new_coupling_strength"] > 0.5


def test_theta_gamma_end_unknown_session_returns_404(client: TestClient) -> None:
    response = client.post("/api/v1/theta-gamma/session/missing/end")
    assert response.status_code == 404


def test_theta_gamma_end_roundtrip_returns_summary(client: TestClient) -> None:
    started = client.post(
        "/api/v1/theta-gamma/session/start",
        json={"target": "creativity", "iaf_hz": 9.7},
    )
    session_id = started.json()["session_id"]
    client.post(
        "/api/v1/theta-gamma/session/state",
        json={"session_id": session_id, "elapsed_seconds": 240.0},
    )
    client.post(
        "/api/v1/theta-gamma/session/adjust",
        json={"session_id": session_id, "delta": -0.04},
    )
    ended = client.post(f"/api/v1/theta-gamma/session/{session_id}/end")
    assert ended.status_code == 200
    payload = ended.json()
    assert payload["session_id"] == session_id
    assert payload["total_phases"] >= 5


def test_theta_gamma_coupling_modes_lists_all_modes(client: TestClient) -> None:
    response = client.get("/api/v1/theta-gamma/coupling-modes")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["modes"]) == 5
    assert any(mode["info"] is not None for mode in payload["modes"])


def test_theta_gamma_cognitive_targets_lists_all_targets(client: TestClient) -> None:
    response = client.get("/api/v1/theta-gamma/cognitive-targets")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["targets"]) == 8
    assert any(target["info"] is None for target in payload["targets"])


def test_theta_gamma_calculate_gamma_clamps_high_values(client: TestClient) -> None:
    response = client.get("/api/v1/theta-gamma/calculate-gamma?theta_freq=8&items=12")
    assert response.status_code == 200
    payload = response.json()
    assert payload["optimal_gamma"] == 80.0
    assert payload["gamma_to_theta_ratio"] == 10.0


def test_theta_gamma_calculate_gamma_rejects_low_items(client: TestClient) -> None:
    response = client.get("/api/v1/theta-gamma/calculate-gamma?theta_freq=6&items=2")
    assert response.status_code == 422


def test_theta_gamma_protocols_performance_budget(client: TestClient) -> None:
    budget_s = perf_budget(0.5)
    probes = [
        "/api/v1/theta-gamma/protocols",
        "/api/v1/theta-gamma/coupling-modes",
        "/api/v1/theta-gamma/calculate-gamma?theta_freq=6&items=7",
    ]
    # Warm the module's lazily-imported route stack once so the budget measures
    # steady-state latency — not one-time import cost on a cold coverage shard.
    for path in probes:
        client.get(path)
    for path in probes:
        start = time.perf_counter()
        response = client.get(path)
        elapsed = time.perf_counter() - start
        assert response.status_code == 200
        assert elapsed < budget_s, f"{path} took {elapsed:.2f}s"
