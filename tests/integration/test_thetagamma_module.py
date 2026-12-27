# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Theta Gamma Module
"""Integration tests for the theta-gamma parity module.

Six dimensions are covered: empty inputs, error handling, negative
cases, pipeline roundtrips, and processor-time budget.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.thetagamma import (
    CognitiveTarget,
    CouplingParameters,
    SessionCapacityError,
    ThetaGammaCouplingManager,
    get_cognitive_target_info,
    get_coupling_info,
    theta_gamma_service,
)
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.request_cost_support import request_cost
from tests.unit._perf_budget import perf_budget

_SESSION_ID_RE = re.compile(r"^tgc_[0-9a-f]{24}$")


def _headers(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers.update(_headers("theta_gamma_test"))
    return c


@pytest.fixture(autouse=True)
def _theta_choice(grant_biometrics: Callable[[str], None]) -> None:
    """Authorize the caller whose IAF drives the frequency adjustments."""
    grant_biometrics("theta_gamma_test")
    grant_biometrics("theta_gamma_other")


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
    assert "unknown-goal" not in response.json()["detail"]


def test_theta_gamma_personalize_requires_body(client: TestClient) -> None:
    response = client.post("/api/v1/theta-gamma/personalize", json={})
    assert response.status_code == 422


def test_theta_gamma_personalize_invalid_target_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/v1/theta-gamma/personalize",
        json={"target": "made_up", "iaf_hz": 10.0},
    )
    assert response.status_code == 400
    assert "made_up" not in response.json()["detail"]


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

    # Exercise below-average IAF with theta reduction and neutral IAF fallback notes.
    low = client.post(
        "/api/v1/theta-gamma/personalize",
        json={"target": "attention", "iaf_hz": 8.5},
    )
    assert low.status_code == 200
    assert any("below average" in n for n in low.json()["adjustment_notes"])
    assert any("Theta frequency decreased" in n for n in low.json()["adjustment_notes"])

    neutral = client.post(
        "/api/v1/theta-gamma/personalize",
        json={"target": "memory_encoding", "iaf_hz": 10.0},
    )
    assert neutral.status_code == 200
    assert any("Gamma frequency decreased" in n for n in neutral.json()["adjustment_notes"])
    base = CouplingParameters()
    assert theta_gamma_service._generate_adjustment_notes(base, base, 10.0) == [
        "Parameters match your individual profile."
    ]


def test_theta_gamma_start_requires_body(client: TestClient) -> None:
    response = client.post("/api/v1/theta-gamma/session/start", json={})
    assert response.status_code == 422


def test_theta_gamma_start_invalid_target_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/v1/theta-gamma/session/start",
        json={"target": "nope", "iaf_hz": 10.0},
    )
    assert response.status_code == 400
    assert "nope" not in response.json()["detail"]


def test_theta_gamma_start_and_state_roundtrip(client: TestClient) -> None:
    # Back-to-back starts must generate unique unguessable CSPRNG IDs without colliding.
    burst_ids = [
        client.post(
            "/api/v1/theta-gamma/session/start",
            json={"target": "working_memory", "iaf_hz": 10.2},
        ).json()["session_id"]
        for _ in range(5)
    ]
    assert len(set(burst_ids)) == 5
    assert all(_SESSION_ID_RE.match(sid) for sid in burst_ids)
    session_id = burst_ids[0]

    state = client.post(
        "/api/v1/theta-gamma/session/state",
        json={"session_id": session_id, "elapsed_seconds": 90.0},
    )
    assert state.status_code == 200
    payload = state.json()
    assert payload["session_id"] == session_id
    assert payload["parameters"]["coupling_strength"] > 0

    # A second authenticated account must receive an indistinguishable 404 on foreign state.
    bob_headers = _headers("theta_gamma_other")
    foreign_state = client.post(
        "/api/v1/theta-gamma/session/state",
        json={"session_id": session_id, "elapsed_seconds": 90.0},
        headers=bob_headers,
    )
    assert foreign_state.status_code == 404
    assert foreign_state.json() == {"detail": "Session not found"}

    # Per-owner cap evicts only that owner's oldest session; another owner's session survives.
    mgr = ThetaGammaCouplingManager(max_active_sessions=3, max_sessions_per_owner=2)
    victim = mgr.create_session(CognitiveTarget.GENUS_PROTOCOL, iaf_hz=None, owner_id="victim")
    a1 = mgr.create_session(CognitiveTarget.MEMORY_ENCODING, iaf_hz=10.0, owner_id="attacker")
    a2 = mgr.create_session(CognitiveTarget.ATTENTION, iaf_hz=10.0, owner_id="attacker")
    a3 = mgr.create_session(CognitiveTarget.CREATIVITY, iaf_hz=10.0, owner_id="attacker")
    assert victim.started_at.tzinfo is UTC
    assert victim.to_dict()["session_id"] == victim.session_id
    assert mgr.get_session(victim.session_id, owner_id="victim") is not None
    assert mgr.get_session(a1.session_id, owner_id="attacker") is None
    assert mgr.get_session(a2.session_id, owner_id="attacker") is not None
    assert mgr.get_session(a3.session_id, owner_id="attacker") is not None
    assert mgr.get_session(a3.session_id, owner_id="victim") is None

    # Global ceiling refuses new sessions rather than evicting another owner's active session.
    with pytest.raises(SessionCapacityError):
        mgr.create_session(CognitiveTarget.ATTENTION, iaf_hz=10.0, owner_id="charlie")
    assert mgr.get_session(victim.session_id, owner_id="victim") is not None

    # Default per-owner limit with a small global ceiling still refuses instead of evicting victim.
    mgr_global = ThetaGammaCouplingManager(max_active_sessions=3)
    v_global = mgr_global.create_session(CognitiveTarget.GENUS_PROTOCOL, owner_id="victim")
    mgr_global.create_session(CognitiveTarget.ATTENTION, owner_id="attacker")
    mgr_global.create_session(CognitiveTarget.ATTENTION, owner_id="attacker")
    with pytest.raises(SessionCapacityError):
        mgr_global.create_session(CognitiveTarget.ATTENTION, owner_id="attacker")
    assert mgr_global.get_session(v_global.session_id, owner_id="victim") is not None

    # HTTP route maps global capacity exhaustion to 429 while leaving existing owners untouched.
    saved_cap = theta_gamma_service.manager._max_active_sessions
    try:
        theta_gamma_service.manager._max_active_sessions = len(
            theta_gamma_service.manager.active_sessions
        )
        refused = client.post(
            "/api/v1/theta-gamma/session/start",
            json={"target": "working_memory", "iaf_hz": 10.0},
            headers=bob_headers,
        )
        assert refused.status_code == 429
        assert refused.json() == {"detail": "Active session capacity reached"}
        still_alive = client.post(
            "/api/v1/theta-gamma/session/state",
            json={"session_id": session_id, "elapsed_seconds": 95.0},
        )
        assert still_alive.status_code == 200
    finally:
        theta_gamma_service.manager._max_active_sessions = saved_cap


def test_theta_gamma_state_unknown_session_returns_404(client: TestClient) -> None:
    response = client.post(
        "/api/v1/theta-gamma/session/state",
        json={"session_id": "missing", "elapsed_seconds": 30.0},
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Session not found"}


def test_theta_gamma_adjust_unknown_session_returns_404(client: TestClient) -> None:
    response = client.post(
        "/api/v1/theta-gamma/session/adjust",
        json={"session_id": "missing", "delta": 0.05},
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Session not found"}


def test_theta_gamma_adjust_updates_strength(client: TestClient) -> None:
    started = client.post(
        "/api/v1/theta-gamma/session/start",
        json={"target": "attention", "iaf_hz": 10.0},
    )
    session_id = started.json()["session_id"]

    # Foreign caller cannot tamper with coupling strength.
    foreign_adj = client.post(
        "/api/v1/theta-gamma/session/adjust",
        json={"session_id": session_id, "delta": 0.4},
        headers=_headers("theta_gamma_other"),
    )
    assert foreign_adj.status_code == 404
    assert foreign_adj.json() == {"detail": "Session not found"}

    adjusted = client.post(
        "/api/v1/theta-gamma/session/adjust",
        json={"session_id": session_id, "delta": 0.08},
    )
    assert adjusted.status_code == 200
    assert adjusted.json()["new_coupling_strength"] == pytest.approx(0.63)


def test_theta_gamma_end_unknown_session_returns_404(client: TestClient) -> None:
    response = client.post("/api/v1/theta-gamma/session/missing/end")
    assert response.status_code == 404
    assert response.json() == {"detail": "Session not found"}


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
    # Foreign caller cannot terminate the owner's session.
    foreign_end = client.post(
        f"/api/v1/theta-gamma/session/{session_id}/end",
        headers=_headers("theta_gamma_other"),
    )
    assert foreign_end.status_code == 404
    assert foreign_end.json() == {"detail": "Session not found"}

    client.post(
        "/api/v1/theta-gamma/session/adjust",
        json={"session_id": session_id, "delta": -0.04},
    )
    client.post(
        "/api/v1/theta-gamma/session/adjust",
        json={"session_id": session_id, "delta": 0.02},
    )
    ended = client.post(f"/api/v1/theta-gamma/session/{session_id}/end")
    assert ended.status_code == 200
    payload = ended.json()
    assert payload["session_id"] == session_id
    assert payload["total_phases"] >= 5
    assert payload["strength_adjustments"] == 2
    assert payload["coupling_stability"] > 0.0

    # Exercise GENUS gamma_amp phase override and elapsed time past protocol end.
    genus = client.post(
        "/api/v1/theta-gamma/session/start",
        json={"target": "genus_protocol", "iaf_hz": 10.0},
    )
    genus_id = genus.json()["session_id"]
    mid = client.post(
        "/api/v1/theta-gamma/session/state",
        json={"session_id": genus_id, "elapsed_seconds": 60.0},
    )
    assert mid.status_code == 200
    assert mid.json()["parameters"]["gamma_amplitude"] == 0.4
    past_end = client.post(
        "/api/v1/theta-gamma/session/state",
        json={"session_id": genus_id, "elapsed_seconds": 99999.0},
    )
    assert past_end.status_code == 200
    assert past_end.json()["phase_index"] == 4
    assert client.post(f"/api/v1/theta-gamma/session/{genus_id}/end").status_code == 200


def test_theta_gamma_coupling_modes_lists_all_modes(client: TestClient) -> None:
    response = client.get("/api/v1/theta-gamma/coupling-modes")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["modes"]) == 5
    assert any(mode["info"] is not None for mode in payload["modes"])
    assert get_coupling_info("unknown_mode") is None


def test_theta_gamma_cognitive_targets_lists_all_targets(client: TestClient) -> None:
    response = client.get("/api/v1/theta-gamma/cognitive-targets")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["targets"]) == 8
    assert any(target["info"] is None for target in payload["targets"])
    assert get_cognitive_target_info("unknown_target") is None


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
    # a steady request — not one-time import cost on a cold coverage shard.
    for path in probes:
        client.get(path)
    for path in probes:
        with request_cost() as cost:
            response = client.get(path)
        assert response.status_code == 200
        assert cost.waited_for == [], path
        assert cost.processor_seconds < budget_s, f"{path} used {cost.processor_seconds:.2f}s"
