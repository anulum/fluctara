# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session ticks and the EVS socket follow the biometric choice
"""Orchestrator ticks and EVS socket voltages follow ``PUR-BIOMETRIC``.

A session tick that carries a sample, over REST or the orchestrator socket, needs the choice;
an empty tick does not. The EVS socket refuses voltages without the choice and drops the
scorer that held the earlier ones. The EVS scorer needs the compiled engine, so the tests
that build one are defined only where it is installed.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from fastapi.testclient import TestClient

import fluctara.evs.scorer as scorer
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.ws.auth import BIOMETRIC_CHOICE_REQUIRED, biometric_choice_required_frame
from fluctara.ws.evs import forget_socket_scorers

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_WITHDRAW = "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC"
_SAMPLE = {"hr_rr": 820.0}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _grant(user_id: str) -> None:
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _socket_url(path: str, user_id: str) -> str:
    return f"{path}?token={create_token(user_id, _AUTH_SECRET)}"


def test_a_rest_tick_with_a_sample_needs_the_choice() -> None:
    """A sample is refused without the choice; an empty tick and a granted sample run."""
    bob = _as("tick-rest")
    refused = bob.post("/api/v1/orchestrator/tick", json={"data": _SAMPLE})
    assert refused.status_code == 403
    assert refused.json()["detail"]["purpose"] == "PUR-BIOMETRIC"
    assert bob.post("/api/v1/orchestrator/tick", json={"data": {}}).json() == {"state": "idle"}
    _grant("tick-rest")
    assert bob.post("/api/v1/orchestrator/tick", json={"data": _SAMPLE}).json() == {"state": "idle"}


def test_a_socket_tick_with_a_sample_needs_the_choice() -> None:
    """The orchestrator socket refuses a sample without the choice and stays open."""
    client = _as("tick-socket")
    with client.websocket_connect(_socket_url("/ws/orchestrator", "tick-socket")) as ws:
        ws.send_json({"action": "tick", "data": _SAMPLE})
        assert ws.receive_json() == BIOMETRIC_CHOICE_REQUIRED
        ws.send_json({"action": "tick", "data": {}})
        assert ws.receive_json() == {"type": "tick_result", "state": "idle"}
        _grant("tick-socket")
        ws.send_json({"action": "tick", "data": _SAMPLE})
        assert ws.receive_json() == {"type": "tick_result", "state": "idle"}
        assert client.post(_WITHDRAW).json() == {"withdrawn": True}
        ws.send_json({"action": "tick", "data": _SAMPLE})
        refused_tick = ws.receive_json()
        assert refused_tick == biometric_choice_required_frame("withdrawn")
        assert refused_tick["reason"] == "withdrawn"


@pytest.mark.parametrize("action", ["baseline_data", "samples"])
def test_the_evs_socket_refuses_voltages_without_the_choice(action: str) -> None:
    """Both voltage actions answer the shared refusal frame and the socket stays open."""
    client = _as("evs-socket-refused")
    with client.websocket_connect(_socket_url("/ws/evs", "evs-socket-refused")) as ws:
        ws.send_json({"action": action, "voltages": [1.0, 2.0]})
        assert ws.receive_json() == BIOMETRIC_CHOICE_REQUIRED
        ws.send_json({"action": "reset"})
        assert ws.receive_json() == {"type": "reset"}


@pytest.mark.parametrize("action", ["baseline_data", "samples"])
def test_granted_voltages_reach_the_scorer_check(action: str) -> None:
    """With the choice the voltages pass the gate; without a configured scorer they wait."""
    _grant("evs-socket-granted")
    client = _as("evs-socket-granted")
    with client.websocket_connect(_socket_url("/ws/evs", "evs-socket-granted")) as ws:
        ws.send_json({"action": action, "voltages": [1.0, 2.0]})
        assert ws.receive_json() == {"type": "error", "msg": "not configured"}


def test_an_account_without_open_sockets_has_no_scorer_to_drop() -> None:
    """Forgetting the sockets of an account that has none removes nothing."""
    assert forget_socket_scorers("evs-socket-nobody", cast("Session", None)) == 0


def test_a_withdrawal_reaches_every_open_socket_of_the_account() -> None:
    """Two open sockets of one account both survive a withdrawal and close in any order."""
    _grant("evs-socket-two")
    client = _as("evs-socket-two")
    url = _socket_url("/ws/evs", "evs-socket-two")
    with client.websocket_connect(url) as outer:
        assert _reset(outer) == {"type": "reset"}
        with client.websocket_connect(url) as inner:
            assert _reset(inner) == {"type": "reset"}
            assert client.post(_WITHDRAW).json() == {"withdrawn": True}
            assert _reset(inner) == {"type": "reset"}
            for action in ("baseline_data", "samples"):
                inner.send_json({"action": action, "voltages": [1.0, 2.0]})
                refused_evs = inner.receive_json()
                assert refused_evs == biometric_choice_required_frame("withdrawn")
                assert refused_evs["reason"] == "withdrawn"
        assert _reset(outer) == {"type": "reset"}


def test_the_evs_socket_reports_restricted_reason_under_active_restriction() -> None:
    """An active processing restriction on PUR-BIOMETRIC surfaces ``restricted`` over /ws/evs."""
    user = "evs-socket-restricted"
    _grant(user)
    client = _as(user)
    restricted = client.post(
        "/api/v1/privacy/restrictions",
        json={"purpose": "PUR-BIOMETRIC", "kind": "restriction", "active": True},
    )
    assert restricted.status_code == 200
    with client.websocket_connect(_socket_url("/ws/evs", user)) as ws:
        for action in ("baseline_data", "samples"):
            ws.send_json({"action": action, "voltages": [1.0, 2.0]})
            refused_restricted = ws.receive_json()
            assert refused_restricted == biometric_choice_required_frame("restricted")
            assert refused_restricted["reason"] == "restricted"


def _reset(ws: Any) -> dict[str, Any]:
    """Send ``reset`` and return the answer."""
    ws.send_json({"action": "reset"})
    return cast("dict[str, Any]", ws.receive_json())


if scorer._HAS_RUST:

    def _alpha(count: int) -> list[float]:
        """Return a 10 Hz sine sampled at 256 Hz."""
        return [30.0 * math.sin(2 * math.pi * 10.0 * k / 256.0) for k in range(count)]

    def _exchange(ws: Any, message: dict[str, Any]) -> dict[str, Any]:
        ws.send_json(message)
        return cast("dict[str, Any]", ws.receive_json())

    def test_a_withdrawal_drops_the_scorer_of_an_open_evs_socket() -> None:
        """Voltages are scored with the choice; the withdrawal drops the scorer at once."""
        _grant("evs-socket-withdraw")
        client = _as("evs-socket-withdraw")
        with client.websocket_connect(_socket_url("/ws/evs", "evs-socket-withdraw")) as ws:
            assert (
                _exchange(ws, {"action": "configure", "sample_rate": 256.0, "target_hz": 10.0})[
                    "type"
                ]
                == "configured"
            )
            assert _exchange(ws, {"action": "baseline_start"}) == {"type": "baseline_started"}
            received = _exchange(ws, {"action": "baseline_data", "voltages": _alpha(512)})
            assert received == {"type": "baseline_data_received", "count": 512}

            assert client.post(_WITHDRAW).json() == {"withdrawn": True}

            not_configured = {"type": "error", "msg": "not configured"}
            assert _exchange(ws, {"action": "baseline_finalize"}) == not_configured
            assert _exchange(ws, {"action": "stop"}) == not_configured
