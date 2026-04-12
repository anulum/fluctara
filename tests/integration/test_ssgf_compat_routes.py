# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SSGF Bridge Compat Routes Tests
"""Integration tests for the 4 /api/v3/ssgf/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.ssgfcompat as ssgf_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    ssgf_module._state["N"] = 16
    ssgf_module._state["decoder"] = "gram_softplus"
    ssgf_module._state["n_micro"] = 10
    ssgf_module._state["pgbo_enabled"] = True
    ssgf_module._state["tcbo_enabled"] = True
    ssgf_module._state["lr_z"] = 0.01
    ssgf_module._state["sigma_g"] = 0.1
    ssgf_module._state["seed"] = 42
    ssgf_module._state["step_count"] = 0


def _state_keys() -> set[str]:
    return {
        "step",
        "theta",
        "R_global",
        "fiedler_value",
        "spectral_gap",
        "costs",
        "l16",
        "audio_mapping",
    }


def _cost_keys() -> set[str]:
    return {
        "C_micro",
        "C7_symbolic",
        "C8_phase",
        "C9_memory",
        "C10_boundary",
        "R_graph",
        "C4_tcbo",
        "C_pgbo",
        "U_total",
    }


class TestInit:
    def test_init_default(self, client: TestClient) -> None:
        r = client.post("/api/v3/ssgf/init", json={})
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        state = body["state"]
        assert set(state.keys()) == _state_keys()
        assert state["step"] == 0
        assert len(state["theta"]) == 16
        assert set(state["costs"].keys()) == _cost_keys()

    def test_init_custom(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/ssgf/init",
            json={
                "N": 32,
                "decoder": "softmax",
                "n_micro": 20,
                "pgbo_enabled": False,
                "tcbo_enabled": False,
                "lr_z": 0.05,
                "sigma_g": 0.2,
                "seed": 7,
            },
        )
        assert r.status_code == 200
        assert ssgf_module._state["N"] == 32
        assert ssgf_module._state["decoder"] == "softmax"
        assert ssgf_module._state["pgbo_enabled"] is False
        assert ssgf_module._state["tcbo_enabled"] is False
        assert len(r.json()["state"]["theta"]) == 32

    def test_init_n_too_small(self, client: TestClient) -> None:
        r = client.post("/api/v3/ssgf/init", json={"N": 1})
        assert r.status_code == 422

    def test_init_n_too_large(self, client: TestClient) -> None:
        r = client.post("/api/v3/ssgf/init", json={"N": 100})
        assert r.status_code == 422

    def test_init_invalid_lr_z(self, client: TestClient) -> None:
        r = client.post("/api/v3/ssgf/init", json={"lr_z": 0.0})
        assert r.status_code == 422


class TestStep:
    def test_step_advances_counter(self, client: TestClient) -> None:
        client.post("/api/v3/ssgf/init", json={})
        r = client.post("/api/v3/ssgf/step", json={"n_steps": 25})
        assert r.status_code == 200
        body = r.json()
        assert body["step"] == 25
        assert ssgf_module._state["step_count"] == 25

    def test_step_default_n(self, client: TestClient) -> None:
        client.post("/api/v3/ssgf/init", json={})
        r = client.post("/api/v3/ssgf/step", json={})
        assert r.status_code == 200
        assert r.json()["step"] == 10  # default n_steps=10

    def test_step_too_many(self, client: TestClient) -> None:
        r = client.post("/api/v3/ssgf/step", json={"n_steps": 100000})
        assert r.status_code == 422

    def test_step_zero(self, client: TestClient) -> None:
        r = client.post("/api/v3/ssgf/step", json={"n_steps": 0})
        assert r.status_code == 422

    def test_step_state_shape(self, client: TestClient) -> None:
        client.post("/api/v3/ssgf/init", json={})
        body = client.post("/api/v3/ssgf/step", json={"n_steps": 5}).json()
        assert set(body.keys()) == _state_keys()
        assert isinstance(body["fiedler_value"], float)
        assert isinstance(body["spectral_gap"], float)
        assert "gate_open" in body["l16"]
        assert "h_rec" in body["l16"]


class TestState:
    def test_state_after_init(self, client: TestClient) -> None:
        client.post("/api/v3/ssgf/init", json={})
        r = client.get("/api/v3/ssgf/state")
        assert r.status_code == 200
        assert r.json()["step"] == 0

    def test_state_idempotent(self, client: TestClient) -> None:
        client.post("/api/v3/ssgf/init", json={})
        client.post("/api/v3/ssgf/step", json={"n_steps": 5})
        a = client.get("/api/v3/ssgf/state").json()
        b = client.get("/api/v3/ssgf/state").json()
        assert a == b

    def test_state_theta_changes_with_step(self, client: TestClient) -> None:
        client.post("/api/v3/ssgf/init", json={})
        before = client.get("/api/v3/ssgf/state").json()["theta"]
        client.post("/api/v3/ssgf/step", json={"n_steps": 10})
        after = client.get("/api/v3/ssgf/state").json()["theta"]
        assert before != after


class TestCosts:
    def test_costs_shape(self, client: TestClient) -> None:
        client.post("/api/v3/ssgf/init", json={})
        r = client.get("/api/v3/ssgf/costs")
        assert r.status_code == 200
        body = r.json()
        assert set(body.keys()) == _cost_keys()

    def test_costs_u_total_is_sum(self, client: TestClient) -> None:
        client.post("/api/v3/ssgf/init", json={})
        body = client.get("/api/v3/ssgf/costs").json()
        partial = sum(v for k, v in body.items() if k != "U_total" and isinstance(v, (int, float)))
        assert abs(partial - body["U_total"]) < 1e-5

    def test_costs_decrease_with_steps(self, client: TestClient) -> None:
        client.post("/api/v3/ssgf/init", json={})
        c0 = client.get("/api/v3/ssgf/costs").json()["C_micro"]
        client.post("/api/v3/ssgf/step", json={"n_steps": 100})
        c1 = client.get("/api/v3/ssgf/costs").json()["C_micro"]
        assert c1 < c0

    def test_costs_pgbo_disabled(self, client: TestClient) -> None:
        client.post("/api/v3/ssgf/init", json={"pgbo_enabled": False})
        body = client.get("/api/v3/ssgf/costs").json()
        assert body["C_pgbo"] == 0.0

    def test_costs_tcbo_disabled(self, client: TestClient) -> None:
        client.post("/api/v3/ssgf/init", json={"tcbo_enabled": False})
        body = client.get("/api/v3/ssgf/costs").json()
        assert body["C4_tcbo"] == 0.0
