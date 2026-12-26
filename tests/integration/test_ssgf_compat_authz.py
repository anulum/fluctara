# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SSGF Bridge Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v3/ssgf/*.

The SSGF geometry bridge drives a solver a client initialises (with its own
``N``/``decoder``/``seed``/PGBO-TCBO config) and evolves one step at a time.
Before the owner-namespacing fix the state lived in a single process-global
``_state`` dict behind the global ``AuthMiddleware``: any authenticated account
could read another account's config + step counter via ``GET /state`` or
``GET /costs`` (confidentiality), advance another's solver via ``/step``
(integrity), and reset another's config + counter via ``/init`` (a cross-user
clobber/DoS). These tests pin the boundary — each account keeps its own solver.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.ssgfcompat as ssgf_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

_E = "/api/v3/ssgf"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    ssgf_module._states.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _init_alice(client: TestClient) -> None:
    # Alice picks a distinctive config (N=32, seed=7, PGBO off) then steps 100.
    r = client.post(
        f"{_E}/init",
        json={"N": 32, "seed": 7, "pgbo_enabled": False},
        headers=_auth("alice"),
    )
    assert r.status_code == 200
    r = client.post(f"{_E}/step", json={"n_steps": 100}, headers=_auth("alice"))
    assert r.status_code == 200


class TestStateReadConfinement:
    def test_foreign_state_read_returns_own_default_not_the_other_solver(
        self, app_client: TestClient
    ) -> None:
        _init_alice(app_client)
        st = app_client.get(f"{_E}/state", headers=_auth("bob")).json()
        # Bob, who initialised nothing, sees his own default solver (step 0,
        # default N=16), not alice's advanced N=32 / step 100 trajectory.
        assert st["step"] == 0
        assert len(st["theta"]) == 16

    def test_owner_reads_own_solver(self, app_client: TestClient) -> None:
        _init_alice(app_client)
        st = app_client.get(f"{_E}/state", headers=_auth("alice")).json()
        assert st["step"] == 100
        assert len(st["theta"]) == 32

    def test_foreign_costs_read_does_not_leak_config(self, app_client: TestClient) -> None:
        _init_alice(app_client)  # alice disabled PGBO -> her C_pgbo is 0.0
        bob = app_client.get(f"{_E}/costs", headers=_auth("bob")).json()
        # Bob's own default has PGBO enabled, so his C_pgbo is non-zero: he does
        # not observe alice's pgbo_enabled=False through the shared solver.
        assert bob["C_pgbo"] > 0.0


class TestStepConfinement:
    def test_foreign_step_does_not_advance_another_users_solver(
        self, app_client: TestClient
    ) -> None:
        _init_alice(app_client)
        app_client.post(f"{_E}/step", json={"n_steps": 50}, headers=_auth("bob"))
        alice = app_client.get(f"{_E}/state", headers=_auth("alice")).json()
        assert alice["step"] == 100
        assert ssgf_module._states["bob"]["step_count"] == 50


class TestInitConfinement:
    def test_foreign_init_does_not_clobber_another_users_solver(
        self, app_client: TestClient
    ) -> None:
        _init_alice(app_client)
        app_client.post(f"{_E}/init", json={"N": 8, "seed": 999}, headers=_auth("bob"))
        alice = app_client.get(f"{_E}/state", headers=_auth("alice")).json()
        assert alice["step"] == 100
        assert len(alice["theta"]) == 32

    def test_two_accounts_keep_independent_solvers(self, app_client: TestClient) -> None:
        _init_alice(app_client)
        app_client.post(f"{_E}/init", json={"N": 4, "seed": 3}, headers=_auth("bob"))
        app_client.post(f"{_E}/step", json={"n_steps": 7}, headers=_auth("bob"))
        alice = app_client.get(f"{_E}/state", headers=_auth("alice")).json()
        bob = app_client.get(f"{_E}/state", headers=_auth("bob")).json()
        assert alice["step"] == 100 and len(alice["theta"]) == 32
        assert bob["step"] == 7 and len(bob["theta"]) == 4


class TestUnauthenticated:
    def test_state_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.get(f"{_E}/state").status_code == 401

    def test_costs_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.get(f"{_E}/costs").status_code == 401

    def test_init_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.post(f"{_E}/init", json={}).status_code == 401

    def test_step_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.post(f"{_E}/step", json={"n_steps": 5}).status_code == 401
