# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-Loop Compatibility Authorisation Tests
"""Two-token cross-tenant isolation for the closed-loop compatibility surfaces.

Both ``/api/v2/closedloop/*`` and ``/api/v2/arsis-closedloop/*`` used to share a
single process-wide singleton — one orchestrator and one bridge for every
authenticated user. A closed loop holds a user's biometric signature history
(derived from ingested HR/HRV/EEG/glucose) and live entrainment parameters, and
the bridge drives that loop as server-side automation, so any authenticated user
could read another user's biometric history, observe their loop, or wipe/disable
it. These tests pin the per-owner isolation: each token resolves only its own
loop and its own bridge, and an unauthenticated caller is refused everywhere.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from fluctara.closedloop import compat as clc
from fluctara.intelligence import arsis_closedloop_compat as arc
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

pytestmark = pytest.mark.usefixtures("pro_members")

_CL = "/api/v2/closedloop"
_AR = "/api/v2/arsis-closedloop"

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_BOB = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}


@pytest.fixture
def api(app: FastAPI) -> TestClient:
    return TestClient(app)


@pytest.fixture(autouse=True)
def _reset_singletons() -> Iterator[None]:
    """Stop each test account's monitor before dropping its loop."""

    def clear() -> None:
        for owner in ("alice", "bob"):
            bridge = arc._bridges.pop(owner, None)
            if bridge is not None:
                bridge.stop()
            loop = clc._orchestrators.pop(owner, None)
            if loop is not None:
                loop.stop()

    clear()
    yield
    clear()


def _bring_loop_to_running(api: TestClient, headers: dict[str, str]) -> None:
    """Start a loop and feed 31 samples so it leaves calibration and runs."""
    started = api.post(_CL + "/start", headers=headers, json={"aggressiveness": 0.6})
    assert started.status_code == 200
    for index in range(31):
        sample = api.post(
            _CL + "/ingest",
            headers=headers,
            json={
                "heart_rate": 72 + (index % 4),
                "hrv_rmssd": 40 + (index % 5),
                "coherence": 0.52,
                "source_device": "cal",
            },
        )
        assert sample.status_code == 200


class TestClosedLoopOwnerScoping:
    def test_foreign_signature_history_is_isolated(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        _bring_loop_to_running(api, _ALICE)
        alice_sigs = api.get(_CL + "/history/signatures", headers=_ALICE, params={"limit": 60})
        assert alice_sigs.status_code == 200
        assert len(alice_sigs.json()) > 0  # alice has her own biometric history

        # bob sees his own (empty) history, never alice's biometric signatures.
        bob_sigs = api.get(_CL + "/history/signatures", headers=_BOB, params={"limit": 60})
        assert bob_sigs.status_code == 200
        assert bob_sigs.json() == []

    def test_foreign_status_shows_own_loop_not_the_owners(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        _bring_loop_to_running(api, _ALICE)
        alice_status = api.get(_CL + "/status", headers=_ALICE)
        assert alice_status.json()["state"] == "running"
        assert alice_status.json()["metrics"]["total_samples"] >= 31

        # bob's status is his own fresh loop — never alice's running state/samples.
        bob_status = api.get(_CL + "/status", headers=_BOB)
        assert bob_status.status_code == 200
        assert bob_status.json()["state"] == "idle"
        assert bob_status.json()["metrics"]["total_samples"] == 0

    def test_foreign_start_does_not_wipe_the_owners_loop(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        grant_biometrics("bob")
        _bring_loop_to_running(api, _ALICE)

        # bob starting his own loop must not replace or reset alice's.
        bob_started = api.post(_CL + "/start", headers=_BOB, json={"aggressiveness": 0.5})
        assert bob_started.status_code == 200

        alice_after = api.get(_CL + "/status", headers=_ALICE)
        assert alice_after.json()["state"] == "running"
        assert alice_after.json()["metrics"]["total_samples"] >= 31

    def test_foreign_aggressiveness_change_does_not_touch_the_owner(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        grant_biometrics("bob")
        _bring_loop_to_running(api, _ALICE)
        api.post(_CL + "/start", headers=_BOB, json={"aggressiveness": 0.5})

        # bob's aggressiveness change lands on his own loop only.
        changed = api.post(_CL + "/aggressiveness/0.9", headers=_BOB)
        assert changed.status_code == 200
        assert changed.json()["aggressiveness"] == 0.9

        # alice's loop is untouched — still running with her samples intact.
        alice_after = api.get(_CL + "/status", headers=_ALICE)
        assert alice_after.json()["state"] == "running"
        assert alice_after.json()["metrics"]["total_samples"] >= 31

    def test_two_owners_hold_independent_loops(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        _bring_loop_to_running(api, _ALICE)
        config = {"aggressiveness": 0.5}
        denied = api.post(_CL + "/start", headers=_BOB, json=config)
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics("bob")
        assert api.post(_CL + "/start", headers=_BOB, json=config).status_code == 200
        api.post(
            _CL + "/ingest",
            headers=_BOB,
            json={"heart_rate": 60, "hrv_rmssd": 55, "source_device": "bob"},
        )

        alice_status = api.get(_CL + "/status", headers=_ALICE).json()
        bob_status = api.get(_CL + "/status", headers=_BOB).json()
        assert alice_status["metrics"]["total_samples"] >= 31
        assert bob_status["metrics"]["total_samples"] == 1

    def test_owner_drives_own_loop_end_to_end(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("bob")
        started = api.post(_CL + "/start", headers=_BOB, json={"aggressiveness": 0.6})
        assert "calibrating" in started.json()["state"]
        for _ in range(30):
            api.post(
                _CL + "/ingest",
                headers=_BOB,
                json={"heart_rate": 72, "hrv_rmssd": 41, "coherence": 0.52, "source_device": "c"},
            )
        adapted = api.post(
            _CL + "/ingest",
            headers=_BOB,
            json={"heart_rate": 96, "hrv_rmssd": 18.0, "coherence": 0.24, "source_device": "s"},
        )
        assert adapted.json()["state"] == "running"

        signatures = api.get(_CL + "/history/signatures", headers=_BOB, params={"limit": 5})
        assert signatures.json()
        stopped = api.post(_CL + "/stop", headers=_BOB)
        assert stopped.json()["success"] is True
        assert stopped.json()["metrics"]["current_state"] == "idle"


class TestArsisBridgeOwnerScoping:
    def test_foreign_bridge_status_is_isolated(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        assert (
            api.post(_CL + "/start", headers=_ALICE, json={"aggressiveness": 0.5}).status_code
            == 200
        )
        started = api.post(_AR + "/start", headers=_ALICE, params={"session_id": "alice_bridge"})
        assert started.json()["session_id"] == "alice_bridge"

        # bob sees his own disabled bridge, never alice's enabled automation.
        bob_status = api.get(_AR + "/status", headers=_BOB)
        assert bob_status.status_code == 200
        assert bob_status.json()["enabled"] is False
        assert bob_status.json()["current_session_id"] is None

        alice_status = api.get(_AR + "/status", headers=_ALICE)
        assert alice_status.json()["enabled"] is True
        assert alice_status.json()["current_session_id"] == "alice_bridge"

    def test_foreign_stop_does_not_disable_the_owners_bridge(
        self, api: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice")
        assert (
            api.post(_CL + "/start", headers=_ALICE, json={"aggressiveness": 0.5}).status_code
            == 200
        )
        api.post(_AR + "/start", headers=_ALICE, params={"session_id": "alice_bridge"})

        bob_stop = api.post(_AR + "/stop", headers=_BOB)
        assert bob_stop.status_code == 200

        alice_status = api.get(_AR + "/status", headers=_ALICE)
        assert alice_status.json()["enabled"] is True

    def test_foreign_mode_change_does_not_touch_the_owners_bridge(self, api: TestClient) -> None:
        api.post(_AR + "/start", headers=_ALICE, params={"session_id": "alice_bridge"})
        api.post(_AR + "/mode", headers=_ALICE, json={"mode": "full_auto"})

        # bob switches his own bridge to manual; alice keeps full_auto.
        bob_mode = api.post(_AR + "/mode", headers=_BOB, json={"mode": "manual"})
        assert bob_mode.json()["mode"] == "manual"

        alice_status = api.get(_AR + "/status", headers=_ALICE)
        assert alice_status.json()["mode"] == "full_auto"

    def test_invalid_mode_is_rejected(self, api: TestClient) -> None:
        response = api.post(_AR + "/mode", headers=_BOB, json={"mode": "bogus"})
        assert response.status_code == 400
        assert "Invalid mode" in response.json()["detail"]


_CLOSEDLOOP_ROUTES = [
    ("GET", "/status", None),
    ("GET", "/parameters", None),
    ("GET", "/rules", None),
    ("GET", "/history/adaptations", None),
    ("GET", "/history/signatures", None),
    ("POST", "/start", {"aggressiveness": 0.5}),
    ("POST", "/stop", None),
    ("POST", "/ingest", {"heart_rate": 70}),
    ("POST", "/aggressiveness/0.5", None),
]

_ARSIS_ROUTES = [
    ("GET", "/status", None),
    ("POST", "/start", None),
    ("POST", "/stop", None),
    ("POST", "/mode", {"mode": "manual"}),
    ("POST", "/apply", {"goal": "focus", "protocol_name": "p", "frequency_hz": 12.0}),
    ("POST", "/effectiveness", {"score": 0.5}),
]


class TestUnauthenticated:
    @pytest.mark.parametrize(("method", "path", "body"), _CLOSEDLOOP_ROUTES)
    def test_closedloop_routes_require_authentication(
        self, api: TestClient, method: str, path: str, body: dict[str, Any] | None
    ) -> None:
        response = api.request(method, _CL + path, json=body)
        assert response.status_code == 401

    @pytest.mark.parametrize(("method", "path", "body"), _ARSIS_ROUTES)
    def test_arsis_routes_require_authentication(
        self, api: TestClient, method: str, path: str, body: dict[str, Any] | None
    ) -> None:
        response = api.request(method, _AR + path, json=body)
        assert response.status_code == 401
