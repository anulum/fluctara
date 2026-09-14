# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VIBRANA account isolation tests
"""Each account owns its VIBRANA visualizer across REST, WebSocket and entrainment status.

Before, one process-wide visualizer let one account's ``/configure``, session or petals
change what every other account read and synchronised with.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.sacredgeometry.accounts import reset_visualizers, visualizer_for
from fluctara.server import _AUTH_SECRET, create_app

_V = "/api/v1/vibrana"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    """Return a client without default credentials."""
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def _fresh_visualizers() -> Iterator[None]:
    """Start and end every test with no account visualizers."""
    reset_visualizers()
    yield
    reset_visualizers()


def _auth(user: str) -> dict[str, str]:
    """Return a bearer header for ``user``."""
    return {"Authorization": f"Bearer {create_token(user, _AUTH_SECRET)}"}


def test_one_accounts_configuration_and_session_do_not_reach_another(
    app_client: TestClient,
) -> None:
    """Alice's mode, pattern, session and petals stay out of Bob's state and status."""
    alice, bob = _auth("alice"), _auth("bob")
    assert (
        app_client.post(
            f"{_V}/configure", json={"mode": "cosmic", "pattern": "metatron_cube"}, headers=alice
        ).status_code
        == 200
    )
    assert app_client.post(f"{_V}/session/start", headers=alice).status_code == 200
    assert (
        app_client.post(
            f"{_V}/petals/activate", json={"petals": [1, 2, 3]}, headers=alice
        ).status_code
        == 200
    )
    bob_state = app_client.get(f"{_V}/state", headers=bob).json()
    assert bob_state["mode"] == "meditation" and bob_state["is_active"] is False
    assert bob_state["active_petals"] != [1, 2, 3]
    assert app_client.get(f"{_V}/status", headers=bob).json()["current_mode"] == "meditation"
    alice_state = app_client.get(f"{_V}/state", headers=alice).json()
    assert alice_state["mode"] == "cosmic" and alice_state["is_active"] is True
    assert alice_state["active_petals"] == [1, 2, 3]


def test_sync_and_geometry_use_the_callers_visualizer(app_client: TestClient) -> None:
    """Bob's sync does not move Alice's coherence; geometry follows each caller's pattern."""
    alice, bob = _auth("alice"), _auth("bob")
    app_client.post(f"{_V}/configure", json={"pattern": "flower_of_life"}, headers=alice)
    assert (
        app_client.post(
            f"{_V}/sync", json={"audio_freq": 40.0, "coherence": 0.9}, headers=bob
        ).status_code
        == 200
    )
    assert app_client.get(f"{_V}/state", headers=alice).json()["coherence"] == 0.0
    assert app_client.get(f"{_V}/geometry", headers=alice).json()["pattern"] == "flower_of_life"
    assert app_client.get(f"{_V}/geometry", headers=bob).json()["pattern"] != "flower_of_life"


def test_an_accounts_socket_shares_its_rest_state_only(app_client: TestClient) -> None:
    """Alice's socket sees her REST configuration; Bob's socket does not."""
    app_client.post(f"{_V}/configure", json={"mode": "focus"}, headers=_auth("alice"))
    alice_token = create_token("alice", _AUTH_SECRET)
    bob_token = create_token("bob", _AUTH_SECRET)
    with app_client.websocket_connect(f"/ws/vibrana?token={alice_token}") as ws:
        ws.send_json({"action": "state"})
        assert ws.receive_json()["mode"] == "focus"
        ws.send_json({"action": "configure", "mode": "healing"})
        assert ws.receive_json()["mode"] == "healing"
    with app_client.websocket_connect(f"/ws/vibrana?token={bob_token}") as ws:
        ws.send_json({"action": "state"})
        assert ws.receive_json()["mode"] == "meditation"
    assert app_client.get(f"{_V}/state", headers=_auth("alice")).json()["mode"] == "healing"


def test_entrainment_status_reports_the_callers_visualizer(app_client: TestClient) -> None:
    """The VIBRANA-entrainment status shows each account's own mode and session."""
    app_client.post(f"{_V}/configure", json={"mode": "creativity"}, headers=_auth("alice"))
    app_client.post(f"{_V}/session/start", headers=_auth("alice"))
    alice = app_client.get("/api/v2/vibrana-entrainment/status", headers=_auth("alice")).json()
    bob = app_client.get("/api/v2/vibrana-entrainment/status", headers=_auth("bob")).json()
    assert alice["state"]["mode"] == "creativity" and alice["state"]["is_active"] is True
    assert bob["state"]["mode"] == "meditation" and bob["state"]["is_active"] is False


def test_state_routes_require_an_authenticated_caller(app_client: TestClient) -> None:
    """Anonymous callers cannot read or change any visualizer."""
    assert app_client.get(f"{_V}/state").status_code == 401
    assert app_client.post(f"{_V}/configure", json={"mode": "focus"}).status_code == 401


def test_registry_returns_one_visualizer_per_owner_and_refuses_an_empty_owner() -> None:
    """The same owner gets the same visualizer; different owners get different ones."""
    assert visualizer_for("alice") is visualizer_for("alice")
    assert visualizer_for("alice") is not visualizer_for("bob")
    with pytest.raises(ValueError, match="owner"):
        visualizer_for("")
