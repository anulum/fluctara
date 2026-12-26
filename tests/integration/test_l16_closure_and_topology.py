# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — L16 weight closure and live Vietoris-Rips topology tests
"""Verify bounded L16 weight closure on SSGF and time-budgeted H0/H1 + phi_e telemetry."""

from __future__ import annotations

import math
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import scpn as scpn_routes
from fluctara.platform.auth import create_token
from fluctara.scpn.bridge import (
    CompiledKuramotoBridge,
    SCPNBridge,
    StochasticSCPNBridge,
    evaluate_point_cloud_topology,
)
from fluctara.scpn.kuramoto_compiler import KuramotoProtocolCompiler
from fluctara.scpn.ssgf import SSGFBridge
from fluctara.scpn.ssgf_contract import SSGFRefusal
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")


def _circle_cloud(n_points: int, radius: float = 1.0) -> list[list[float]]:
    return [
        [radius * math.cos(math.tau * i / n_points), radius * math.sin(math.tau * i / n_points)]
        for i in range(n_points)
    ]


def _auth_client(user_id: str = "t411-tester") -> tuple[TestClient, str]:
    app = create_app()
    token = create_token(user_id, _AUTH_SECRET)
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {token}"
    return client, token


def test_ssgf_apply_l16_weights_false_is_bit_exact_and_true_adapts_within_bounds() -> None:
    """Default fixed weights match apply_l16_weights=False bit-for-bit; True adapts safely."""
    from fluctara_engine import RustSSGFEngine

    base_a = SSGFBridge(lr_z=0.15, noise_amp=0.0, pgbo_enabled=False, n_micro=5, seed=11)
    base_b = SSGFBridge(
        lr_z=0.15,
        noise_amp=0.0,
        pgbo_enabled=False,
        n_micro=5,
        seed=11,
        apply_l16_weights=False,
    )
    mask = [i < 8 for i in range(16)]
    base_a.set_protected_mask(mask)
    base_b.set_protected_mask(mask)

    logs_a = base_a.step(10)
    logs_b = base_b.step(10)
    assert logs_a == logs_b
    assert all(row.u_total_base_weights == row.u_total for row in logs_a)
    assert base_b.active_weights()["apply_l16_weights"] is False
    assert base_b.active_weights()["c10"] == pytest.approx(0.4)

    # Compare direct native engines with large initial cross-boundary cost.
    fixed = RustSSGFEngine(
        lr_z=0.15, noise_amp=0.0, pgbo_enabled=False, n_micro=5, seed=11, apply_l16_weights=False
    )
    closed = RustSSGFEngine(
        lr_z=0.15, noise_amp=0.0, pgbo_enabled=False, n_micro=5, seed=11, apply_l16_weights=True
    )
    fixed.set_protected_mask(mask)
    closed.set_protected_mask(mask)
    fixed_logs = fixed.run(60)
    closed_logs = closed.run(60)

    weights = closed.active_cost_weights()
    assert weights["apply_l16_weights"] is True
    assert 0.01 <= weights["c7"] <= 10.0
    assert 0.01 <= weights["c8"] <= 10.0
    assert 0.01 <= weights["c10"] <= 10.0
    assert max(row["active_c10"] for row in closed_logs) > 0.4
    assert closed_logs[-1]["c10_boundary"] < fixed_logs[-1]["c10_boundary"]
    assert closed_logs[-1]["u_total_base_weights"] < fixed_logs[-1]["u_total_base_weights"]
    assert all(math.isfinite(row["u_total"]) for row in closed_logs)
    assert all(math.isfinite(row["u_total_base_weights"]) for row in closed_logs)

    with pytest.raises(SSGFRefusal) as exc_info:
        base_a.set_protected_mask([True] * 8)
    assert exc_info.value.code == "invalid_init"


def test_ssgf_rest_apply_l16_weights_lowers_base_weight_cost_on_real_surface() -> None:
    """Real REST /api/v1/ssgf/init with apply_l16_weights=true lowers u_total_base_weights."""
    for seed in (7, 11, 42):
        fixed_client, _ = _auth_client(f"l16-fixed-{seed}")
        closed_client, _ = _auth_client(f"l16-closed-{seed}")

        assert (
            fixed_client.post(
                "/api/v1/ssgf/init",
                params={"apply_l16_weights": False, "seed": seed},
            ).status_code
            == 200
        )
        assert (
            closed_client.post(
                "/api/v1/ssgf/init",
                params={"apply_l16_weights": True, "seed": seed},
            ).status_code
            == 200
        )

        fixed_run = fixed_client.post("/api/v1/ssgf/step", params={"n_outer": 100})
        closed_run = closed_client.post("/api/v1/ssgf/step", params={"n_outer": 100})
        assert fixed_run.status_code == 200
        assert closed_run.status_code == 200

        f_last = fixed_run.json()["logs"][-1]
        c_last = closed_run.json()["logs"][-1]
        assert f_last["u_total_base_weights"] == f_last["u_total"]
        assert c_last["u_total_base_weights"] < f_last["u_total_base_weights"]
        assert c_last["u_total_base_weights"] != c_last["u_total"]


def test_ssgf_rest_and_websocket_expose_apply_l16_weights_and_weights_endpoint() -> None:
    """REST /api/v1/ssgf and /ws/ssgf expose opt-in apply_l16_weights and active weights."""
    client, token = _auth_client()

    # Unauthenticated read on /api/v1/ssgf/weights must fail closed with 401.
    unauth = TestClient(create_app())
    assert unauth.get("/api/v1/ssgf/weights").status_code == 401

    init_resp = client.post(
        "/api/v1/ssgf/init",
        params={"apply_l16_weights": True, "lr_z": 0.05, "noise_amp": 0.0, "seed": 7},
    )
    assert init_resp.status_code == 200
    step_resp = client.post("/api/v1/ssgf/step", params={"n_outer": 3})
    assert step_resp.status_code == 200
    assert "u_total_base_weights" in step_resp.json()["logs"][-1]

    weights_resp = client.get("/api/v1/ssgf/weights")
    assert weights_resp.status_code == 200
    payload = weights_resp.json()
    assert payload["apply_l16_weights"] is True
    assert 0.01 <= payload["c7"] <= 10.0
    assert 0.01 <= payload["c8"] <= 10.0
    assert 0.01 <= payload["c10"] <= 10.0
    assert payload["lambda7"] >= 0.01

    with client.websocket_connect(f"/ws/ssgf?token={token}") as ws:
        ws.send_json({"action": "init", "apply_l16_weights": True, "seed": 7})
        assert ws.receive_json()["type"] == "initialized"
        ws.send_json({"action": "step", "n_outer": 2})
        step_msg_0 = ws.receive_json()
        step_msg_1 = ws.receive_json()
        assert step_msg_0["type"] == "ssgf_step_log"
        assert step_msg_1["type"] == "ssgf_step_log"
        assert "u_total_base_weights" in step_msg_1["data"]
        assert ws.receive_json()["type"] == "step_complete"
        ws.send_json({"action": "weights"})
        weights_msg = ws.receive_json()
        assert weights_msg["type"] == "l16_weights"
        assert weights_msg["data"]["apply_l16_weights"] is True
        assert 0.01 <= weights_msg["data"]["c10"] <= 10.0


def test_point_cloud_topology_circle_vs_cluster_scale_invariance_truncation_and_refusals() -> None:
    """Circle gives H1=1 & phi_e>0; cluster gives H1=0 & +0.0; truncation withholds H1."""
    from fluctara_engine import compute_topological_summary

    ring = _circle_cloud(24, radius=1.0)
    # Use a generous budget so correctness assertions never depend on host CPU load.
    ring_summary = evaluate_point_cloud_topology(ring, subsample_max=24, budget_ms=50.0)
    expected_birth = 2.0 * math.sin(math.pi / 24.0)
    expected_death = math.sqrt(3.0)
    assert ring_summary["truncated_by_budget"] is False
    assert ring_summary["h0_count"] == 23
    assert ring_summary["h1_count"] == 1
    assert ring_summary["h1_max_lifetime"] == pytest.approx(
        expected_death - expected_birth, abs=1e-9
    )
    assert ring_summary["phi_e"] is not None
    assert 0.1 < ring_summary["phi_e"] <= 1.0
    assert ring_summary["elapsed_ms"] >= 0.0
    assert ring_summary["evidence_tier"] == "mathematics"
    assert ring_summary["research_status"] == "contested_research"

    scaled = _circle_cloud(24, radius=10.0)
    scaled_summary = evaluate_point_cloud_topology(scaled, subsample_max=24, budget_ms=50.0)
    assert scaled_summary["phi_e"] == pytest.approx(ring_summary["phi_e"], abs=1e-12)

    cluster = [[i * 0.05, 0.0] for i in range(24)]
    cluster_summary = evaluate_point_cloud_topology(cluster, subsample_max=24, budget_ms=50.0)
    assert cluster_summary["truncated_by_budget"] is False
    assert cluster_summary["h1_count"] == 0
    assert cluster_summary["h1_max_lifetime"] == 0.0
    assert cluster_summary["phi_e"] == 0.0
    assert math.copysign(1.0, cluster_summary["phi_e"]) > 0.0
    assert cluster_summary["loop_dominance"] == 0.0
    assert math.copysign(1.0, cluster_summary["loop_dominance"]) > 0.0

    # Deterministically expired tiny budget must withhold all H1-derived metrics as None.
    truncated = compute_topological_summary(_circle_cloud(32, radius=1.0), 32, 1e-9)
    assert truncated["truncated_by_budget"] is True
    assert truncated["within_budget"] is False
    assert truncated["h0_count"] == 31
    assert truncated["h1_bars"] == []
    assert truncated["h1_count"] is None
    assert truncated["h1_total_lifetime"] is None
    assert truncated["h1_max_lifetime"] is None
    assert truncated["persistent_entropy_h1"] is None
    assert truncated["persistent_entropy_total"] is None
    assert truncated["normalised_entropy_total"] is None
    assert truncated["loop_dominance"] is None
    assert truncated["phi_e"] is None

    for bad_sub in (True, 1, 101):
        with pytest.raises(ValueError, match="subsample_max"):
            evaluate_point_cloud_topology(ring, subsample_max=bad_sub)
    for bad_budget in (False, 0.05, 51.0, math.nan):
        with pytest.raises(ValueError, match="budget_ms"):
            evaluate_point_cloud_topology(ring, budget_ms=bad_budget)
    with pytest.raises(ValueError, match="finite"):
        evaluate_point_cloud_topology([[0.0, math.inf], [1.0, 0.0]])


def test_scpn_bridges_and_rest_websocket_topology_observability() -> None:
    """UPDE and compiled bridges expose circular-embedded topology over REST and /ws/scpn."""
    spread = [math.tau * i / 16.0 for i in range(16)]
    bridge = SCPNBridge(dt=0.01, field_pressure=0.0, noise_amplitude=0.0, initial_theta=spread)
    initial_topo = bridge.topology_summary(budget_ms=50.0)
    assert initial_topo["cloud_source"] == "instantaneous_phases"
    assert initial_topo["truncated_by_budget"] is False
    assert initial_topo["h1_count"] == 1
    assert initial_topo["phi_e"] is not None and initial_topo["phi_e"] > 0.1
    for _ in range(25):
        bridge.step(1)
    delayed_topo = bridge.topology_summary(budget_ms=50.0)
    assert delayed_topo["cloud_source"] == "delay_embedding"
    assert delayed_topo["truncated_by_budget"] is False
    # Circular (cos θ, sin θ) embedding on 16 channels with embed_dim=2 lives inside a
    # bounded sphere of radius sqrt(32) (~5.66); diameter cannot exhibit raw 2π wrap jumps.
    assert max(bar["death"] for bar in delayed_topo["h0_bars"]) < 6.0
    bridge.reset()
    assert bridge.topology_summary(budget_ms=50.0)["cloud_source"] == "instantaneous_phases"

    # Compiled Kuramoto bridge topology + reset.
    artifact = KuramotoProtocolCompiler.compile(seed=42)
    compiled = CompiledKuramotoBridge(artifact)
    comp_topo = compiled.topology_summary(budget_ms=50.0)
    assert comp_topo["cloud_source"] == "instantaneous_phases"
    assert comp_topo["truncated_by_budget"] is False
    compiled.step(10)
    compiled.reset()
    assert compiled.topology_summary(budget_ms=50.0)["truncated_by_budget"] is False

    # REST GET /api/v1/scpn/topology + unsupported stochastic bridge 501.
    client, token = _auth_client()
    assert client.post("/api/v1/scpn/init").status_code == 200
    topo_resp = client.get("/api/v1/scpn/topology", params={"budget_ms": 50.0})
    assert topo_resp.status_code == 200
    topo_json: dict[str, Any] = topo_resp.json()
    assert topo_json["truncated_by_budget"] is False
    assert topo_json["budget_ms"] == pytest.approx(50.0)
    assert topo_json["evidence_tier"] == "mathematics"
    assert topo_json["research_status"] == "contested_research"

    assert client.get("/api/v1/scpn/topology", params={"subsample_max": 1}).status_code == 422

    scpn_routes.set_account_bridge("t411-tester", StochasticSCPNBridge(), source="stochastic")
    assert client.get("/api/v1/scpn/topology").status_code == 501
    assert client.post("/api/v1/scpn/step", params={"n_steps": 2}).status_code == 200
    reset_stoch = client.post("/api/v1/scpn/reset")
    assert (reset_stoch.status_code, reset_stoch.json()) == (
        501,
        {"detail": "Reset is not available for this SCPN bridge"},
    )
    assert client.get("/api/v1/scpn/state").json()["step_count"] == 2
    scpn_routes.clear_scpn_bridges()

    # WebSocket /ws/scpn: uninitialised error, topology action, and opt-in step frame.
    # A trailing sentinel `audio` command makes missing optional frames fail immediately
    # with a frame-type mismatch instead of blocking on receive_json().
    with client.websocket_connect(f"/ws/scpn?token={token}") as ws:
        ws.send_json({"action": "topology"})
        assert ws.receive_json() == {"type": "error", "msg": "not initialized"}

        ws.send_json({"action": "init", "initial_theta": spread})
        assert ws.receive_json()["type"] == "initialized"

        ws.send_json({"action": "topology", "budget_ms": 50.0})
        topo_msg = ws.receive_json()
        assert topo_msg["type"] == "topology_snapshot"
        assert topo_msg["data"]["truncated_by_budget"] is False
        assert topo_msg["data"]["h1_count"] == 1

        ws.send_json({"action": "topology", "subsample_max": 0})
        err_msg = ws.receive_json()
        assert err_msg["type"] == "error"
        assert "subsample_max" in err_msg["msg"]

        ws.send_json({"action": "step", "n_steps": 1, "include_topology": True})
        ws.send_json({"action": "audio"})
        assert ws.receive_json()["type"] == "upde_snapshot"
        assert ws.receive_json()["type"] == "audio_mapping"
        step_topo = ws.receive_json()
        assert step_topo["type"] == "topology_snapshot"
        assert isinstance(step_topo["data"]["truncated_by_budget"], bool)
        assert ws.receive_json()["type"] == "audio_mapping"


def test_topology_unavailable_paths_fail_closed_across_bridge_rest_and_websocket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When the compiled Rust topology kernel is absent, every surface fails closed cleanly."""
    import fluctara.scpn.bridge as bridge_mod

    monkeypatch.setattr(bridge_mod, "_HAS_RUST", False)
    with pytest.raises(RuntimeError, match="unavailable"):
        evaluate_point_cloud_topology([[0.0, 0.0], [1.0, 0.0]])

    artifact = KuramotoProtocolCompiler.compile(seed=42)
    ref_bridge = CompiledKuramotoBridge(artifact)
    with pytest.raises(RuntimeError, match="unavailable"):
        ref_bridge.topology_summary()

    # REST GET /api/v1/scpn/topology returns 503 on a reference compiled bridge without Rust.
    client, token = _auth_client()
    scpn_routes.set_account_bridge("t411-tester", ref_bridge, source="reference")
    resp = client.get("/api/v1/scpn/topology")
    assert resp.status_code == 503
    scpn_routes.clear_scpn_bridges()

    # WebSocket /ws/scpn emits clean error frames on topology & step(include_topology=True).
    with client.websocket_connect(f"/ws/scpn?token={token}") as ws:
        ws.send_json({"action": "compile", "seed": 42})
        assert ws.receive_json()["type"] == "compiled"
        ws.send_json({"action": "topology"})
        err_topo = ws.receive_json()
        assert err_topo["type"] == "error"
        assert "unavailable" in err_topo["msg"].lower()
        ws.send_json({"action": "step", "n_steps": 1, "include_topology": True})
        ws.send_json({"action": "audio"})
        assert ws.receive_json()["type"] == "compiled_snapshot"
        assert ws.receive_json()["type"] == "audio_mapping"
        err_step = ws.receive_json()
        assert err_step["type"] == "error"
        assert "unavailable" in err_step["msg"].lower()
        assert ws.receive_json()["type"] == "audio_mapping"
