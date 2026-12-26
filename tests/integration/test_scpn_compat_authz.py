# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCPN Live-Bridge Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v3/scpn/*.

The SCPN live bridge drives a UPDE solver a client initialises (with its own
``initial_phases``) and evolves step by step. Before the owner-namespacing fix
both the deterministic-fallback ``_state`` dict and the ``_live_engine`` instance
were single process-globals behind the global ``AuthMiddleware``: any
authenticated account could read another account's live phases/step count via
``GET /state`` (confidentiality), advance another's solver via ``/evolve`` or
``/step`` (integrity), and reset another's solver via ``/init`` (a cross-user
clobber/DoS). These tests pin the boundary — each account keeps its own solver,
in both the deterministic fallback and the live-engine path.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.scpncompat as scpn_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

_E = "/api/v3/scpn"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    scpn_module._live_engines.clear()
    scpn_module._live_engine_source = None
    scpn_module._states.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


_ALICE_PHASES = [round(0.1 * i, 3) for i in range(16)]


def _init_alice(client: TestClient) -> None:
    r = client.post(
        f"{_E}/init",
        json={
            "dt": 0.02,
            "field_pressure": 0.3,
            "noise_amplitude": 0.05,
            "initial_phases": _ALICE_PHASES,
        },
        headers=_auth("alice"),
    )
    assert r.status_code == 200


def _live_payload() -> dict[str, object]:
    return {
        "time": 0.0,
        "phases": [0.0] * 16,
        "R_global": 1.0,
        "is_theurgic": True,
        "audio_params": {
            "entrainment_intensity": 1.0,
            "beat_hz": 40.0,
            "pulse_hz": 20.0,
            "brainwave_band": "gamma",
        },
        "layer_coherences": [1.0] * 16,
    }


class TestStateReadConfinement:
    def test_foreign_state_read_returns_own_default_not_the_other_solver(
        self, app_client: TestClient
    ) -> None:
        _init_alice(app_client)
        st = app_client.get(f"{_E}/state", headers=_auth("bob")).json()
        # Bob, who initialised nothing, sees his own default solver, not alice's.
        assert st["phases"][1] != _ALICE_PHASES[1]
        assert st["time"] == 0.0

    def test_owner_reads_own_solver(self, app_client: TestClient) -> None:
        _init_alice(app_client)
        st = app_client.get(f"{_E}/state", headers=_auth("alice")).json()
        assert st["phases"][1] == _ALICE_PHASES[1]


class TestEvolveConfinement:
    def test_foreign_evolve_does_not_advance_another_users_solver(
        self, app_client: TestClient
    ) -> None:
        _init_alice(app_client)
        app_client.post(f"{_E}/evolve", json={"n_steps": 50, "method": "rk4"}, headers=_auth("bob"))
        alice = app_client.get(f"{_E}/state", headers=_auth("alice")).json()
        assert alice["time"] == 0.0
        assert alice["phases"][1] == _ALICE_PHASES[1]

    def test_foreign_step_does_not_advance_another_users_solver(
        self, app_client: TestClient
    ) -> None:
        _init_alice(app_client)
        app_client.post(f"{_E}/step", json={"n_steps": 25}, headers=_auth("bob"))
        assert scpn_module._states["alice"]["step_count"] == 0


class TestInitConfinement:
    def test_foreign_init_does_not_clobber_another_users_solver(
        self, app_client: TestClient
    ) -> None:
        _init_alice(app_client)
        bob_phases = [round(1.0 + 0.05 * i, 3) for i in range(16)]
        app_client.post(
            f"{_E}/init",
            json={"dt": 0.01, "field_pressure": 0.1, "initial_phases": bob_phases},
            headers=_auth("bob"),
        )
        alice = app_client.get(f"{_E}/state", headers=_auth("alice")).json()
        assert alice["phases"][1] == _ALICE_PHASES[1]

    def test_two_accounts_keep_independent_solvers(self, app_client: TestClient) -> None:
        _init_alice(app_client)
        bob_phases = [round(2.0 + 0.03 * i, 3) for i in range(16)]
        app_client.post(f"{_E}/init", json={"initial_phases": bob_phases}, headers=_auth("bob"))
        alice = app_client.get(f"{_E}/state", headers=_auth("alice")).json()
        bob = app_client.get(f"{_E}/state", headers=_auth("bob")).json()
        assert alice["phases"][1] == _ALICE_PHASES[1]
        assert bob["phases"][1] == bob_phases[1]


class TestLiveEngineIsolation:
    def test_each_account_gets_its_own_live_engine(
        self, app_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _fake_loader(path: str) -> MagicMock:
            eng = MagicMock()
            eng.initialise.return_value = _live_payload()
            eng.evolve.return_value = _live_payload()
            eng.get_state.return_value = _live_payload()
            return eng

        monkeypatch.setenv("SCPN_CODEBASE_PATH", "/tmp/scpn-codebase")
        monkeypatch.setattr(scpn_module, "load_scpn_solver_adapter", _fake_loader, raising=False)

        app_client.post(f"{_E}/init", json={}, headers=_auth("alice"))
        app_client.post(f"{_E}/init", json={}, headers=_auth("bob"))
        # A distinct engine instance per account — no shared live solver.
        assert set(scpn_module._live_engines) == {"alice", "bob"}
        assert scpn_module._live_engines["alice"] is not scpn_module._live_engines["bob"]

        # Bob's evolve/step/state drive only bob's engine; alice's is untouched.
        app_client.post(f"{_E}/evolve", json={"n_steps": 3}, headers=_auth("bob"))
        app_client.post(f"{_E}/step", json={"n_steps": 2}, headers=_auth("bob"))
        assert app_client.get(f"{_E}/state", headers=_auth("bob")).status_code == 200
        bob_engine = scpn_module._live_engines["bob"]
        alice_engine = scpn_module._live_engines["alice"]
        assert isinstance(bob_engine, MagicMock)
        assert isinstance(alice_engine, MagicMock)
        assert bob_engine.evolve.call_count == 2
        assert bob_engine.get_state.called
        alice_engine.evolve.assert_not_called()

    def test_live_engine_load_failure_returns_503(
        self, app_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _raising_loader(path: str) -> object:
            raise RuntimeError("SCPN live engine unavailable: missing optimizations")

        monkeypatch.setenv("SCPN_CODEBASE_PATH", "/tmp/scpn-missing")
        monkeypatch.setattr(scpn_module, "load_scpn_solver_adapter", _raising_loader, raising=False)
        r = app_client.post(f"{_E}/init", json={}, headers=_auth("alice"))
        # The loader names packages and paths; the caller reads the fixed sentence.
        assert (r.status_code, r.json()) == (
            503,
            {"detail": "The SCPN engine is unavailable right now. Please try again later."},
        )
        # The failed load left no cached engine for the caller.
        assert "alice" not in scpn_module._live_engines


class TestUnauthenticated:
    def test_state_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.get(f"{_E}/state").status_code == 401

    def test_init_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.post(f"{_E}/init", json={}).status_code == 401

    def test_evolve_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.post(f"{_E}/evolve", json={"n_steps": 5}).status_code == 401
