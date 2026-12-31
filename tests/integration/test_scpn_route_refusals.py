# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCPN routes refuse parameters their solver refuses
"""The SCPN routes answer 422 with the solver's own sentence for parameters it refuses.

On the compiled bridge an interval of zero, a step count of zero and a zero SEC
interval are refused. Without the engine the routes use the Python live engine: the
real ``SCPNSolverAdapter`` with its own parameter checks, around a stand-in for the
external UPDE solver package that cannot be installed here.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.scpn as scpn_module
import fluctara.scpn.bridge as scpn_bridge
from fluctara.platform.auth import create_token
from fluctara.scpn.solver_adapter import SCPNSolverAdapter
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

LAYERS = 16


class _UPDEStandIn:
    """Deterministic stand-in for the external vectorised UPDE solver's interface."""

    def __init__(self, **settings: Any) -> None:
        self.dt = float(settings["dt"])
        self.omega = list(settings["omega_intrinsic"])

    def step_rk4(self, states: Any) -> Any:
        """Advance every phase by its natural frequency."""
        return states + self.dt * sum(self.omega) / len(self.omega)

    step_euler = step_rk4

    def get_audio_mapping(self, states: Any) -> dict[str, Any]:
        """Return a fixed audio mapping."""
        del states
        return {
            "entrainment_intensity": 0.5,
            "beat_hz": 10.0,
            "pulse_hz": 10.0,
            "brainwave_band": "alpha",
        }

    def detect_phase_transition(self, states: Any) -> dict[str, Any]:
        """Return a fixed coherence reading."""
        del states
        return {"R_global": 0.5, "is_theurgic": False, "layer_coherences": [0.5] * LAYERS}


def _client(account: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(account, _AUTH_SECRET)}"
    return client


@pytest.fixture
def python_engine(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Serve the routes from the real adapter, as a deployment without the engine does."""
    scpn_module.clear_scpn_bridges()
    monkeypatch.setattr(scpn_module, "_HAS_RUST", False)
    monkeypatch.setenv("SCPN_CODEBASE_PATH", "/opt/scpn-codebase")
    monkeypatch.setattr(
        scpn_module,
        "load_scpn_solver_adapter",
        lambda path: SCPNSolverAdapter(
            solver_class=_UPDEStandIn,
            omega_n=[1.0] * LAYERS,
            knm_matrix=[[0.1] * LAYERS for _ in range(LAYERS)],
        ),
    )
    yield _client("scpn-refusals-python")
    scpn_module.clear_scpn_bridges()


def test_the_python_engine_refuses_its_own_out_of_range_parameters(
    python_engine: TestClient,
) -> None:
    """An interval above 0.1 s and a step count of zero are refused with 422."""
    refused = python_engine.post("/api/v1/scpn/init", params={"dt": 0.5})
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "dt must be > 0.0 and <= 0.1",
    )
    assert python_engine.post("/api/v1/scpn/init", params={"dt": 0.02}).status_code == 200
    stepped = python_engine.post("/api/v1/scpn/step", params={"n_steps": 0})
    assert (stepped.status_code, stepped.json()["detail"]) == (422, "n_steps must be >= 1")
    many = python_engine.post("/api/v1/scpn/step", params={"n_steps": 10_001})
    assert (many.status_code, many.json()["detail"]) == (422, "n_steps must be at most 10000")


if scpn_bridge._HAS_RUST:

    def test_the_compiled_bridge_refuses_zero_intervals_and_steps() -> None:
        """A zero interval, a zero step count and a zero SEC interval are refused with 422."""
        scpn_module.clear_scpn_bridges()
        client = _client("scpn-refusals-native")
        refused = client.post("/api/v1/scpn/init", params={"dt": 0.0})
        assert refused.status_code == 422
        assert "dt must be finite and greater than zero" in refused.json()["detail"]
        assert client.post("/api/v1/scpn/init").status_code == 200
        stepped = client.post("/api/v1/scpn/step", params={"n_steps": 0})
        assert stepped.status_code == 422
        assert "n_steps must be a positive integer" in stepped.json()["detail"]
        many = client.post("/api/v1/scpn/step", params={"n_steps": 100_001})
        assert (many.status_code, many.json()["detail"]) == (
            422,
            "n_steps must be between 1 and 100000",
        )
        sec = client.get("/api/v1/scpn/sec", params={"dt": 0.0})
        assert sec.status_code == 422
        scpn_module.clear_scpn_bridges()
