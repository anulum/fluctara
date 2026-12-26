# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The closed-loop socket's demonstration loop runs on signals the server makes
"""``/ws/closedloop`` with ``start`` ``demo: true`` drives a separate demonstration loop.

``demo_ingest`` steps carry generator settings only; the server makes the R-R interval and the
EEG frame, the account's own coordinator is never created, readings are refused in the mode,
and ``demo_ingest`` is refused outside it.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.biometrics.demo_signals import simulated_rr_interval
from fluctara.closedloop.provider import forget_coordinator, reset_coordinators
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

pytestmark = pytest.mark.usefixtures("pro_members")

USER = "closedloop-demo-owner"
NO_DB = cast("Session", None)
"""The forgetter keeps its state in memory and does not use a database session."""


@pytest.fixture(autouse=True)
def _fresh_loops() -> Iterator[None]:
    """Every case starts without any coordinator."""
    reset_coordinators()
    yield
    reset_coordinators()


def _url() -> str:
    return f"/ws/closedloop?token={create_token(USER, _AUTH_SECRET)}"


def _exchange(ws: Any, message: dict[str, Any]) -> dict[str, Any]:
    """Send one message and return the first answer."""
    ws.send_json(message)
    answer: dict[str, Any] = ws.receive_json()
    return answer


def _step(ws: Any, coherence: float, step: int) -> dict[str, Any]:
    """Send one demonstration step; read the frequency update an adaptation may add."""
    answer = _exchange(ws, {"action": "demo_ingest", "coherence": coherence, "step": step})
    if answer["type"] == "adaptation" and str(answer["event"]["action"]).startswith(
        "adjust_frequency:"
    ):
        assert ws.receive_json()["type"] == "frequency_update"
    return answer


def test_a_demonstration_loop_runs_on_server_made_signals() -> None:
    """Steps answer with the interval the server made, marked synthetic; no own loop exists."""
    with TestClient(create_app()) as client, client.websocket_connect(_url()) as ws:
        assert _exchange(ws, {"action": "start", "demo": True}) == {"type": "started"}
        for step in (1, 2, 3):
            answer = _step(ws, 0.8, step)
            assert answer["type"] in ("ingested", "adaptation")
            assert answer["source"] == "synthetic"
            assert answer["rr_ms"] == pytest.approx(simulated_rr_interval(0.8, step))
        status = _exchange(ws, {"action": "status"})
        assert status["type"] == "status"
    assert forget_coordinator(USER, NO_DB) == 0  # the account's own loop was never made


def test_readings_are_refused_in_a_demonstration_loop() -> None:
    """A demonstration loop takes no readings, neither data nor frames."""
    with TestClient(create_app()) as client, client.websocket_connect(_url()) as ws:
        _exchange(ws, {"action": "start", "demo": True})
        for message in (
            {"action": "ingest", "data": {"hr_rr_ms": 812.0}},
            {"action": "ingest", "frame": {"stream_id": "x"}},
        ):
            answer = _exchange(ws, message)
            assert answer == {
                "type": "error",
                "msg": "a demonstration loop takes no readings; start without demo",
            }


def test_demo_steps_are_refused_outside_a_demonstration_loop() -> None:
    """Without ``demo: true`` the socket drives the own loop and refuses demonstration steps."""
    with TestClient(create_app()) as client, client.websocket_connect(_url()) as ws:
        _exchange(ws, {"action": "start"})
        answer = _exchange(ws, {"action": "demo_ingest", "coherence": 0.5, "step": 1})
        assert answer == {
            "type": "error",
            "msg": "demo_ingest needs a demonstration loop (start with demo: true)",
        }
    assert forget_coordinator(USER, NO_DB) == 1


@pytest.mark.parametrize(
    ("message", "error"),
    [
        ({"action": "start", "demo": "yes"}, "start.demo must be true or false"),
        (
            {"action": "demo_ingest", "coherence": 1.5, "step": 1},
            "demo_ingest.coherence must be a number from 0 to 1",
        ),
        (
            {"action": "demo_ingest", "coherence": True, "step": 1},
            "demo_ingest.coherence must be a number from 0 to 1",
        ),
        (
            {"action": "demo_ingest", "coherence": 0.5, "step": 0},
            "demo_ingest.step must be an integer from 1 to 10000000",
        ),
        (
            {"action": "demo_ingest", "coherence": 0.5, "step": 2.5},
            "demo_ingest.step must be an integer from 1 to 10000000",
        ),
        (
            {"action": "demo_ingest", "coherence": 0.5, "step": 1, "hr_rr_ms": 812.0},
            "demo_ingest takes only coherence and step, not hr_rr_ms",
        ),
    ],
    ids=[
        "demo-type",
        "coherence-high",
        "coherence-bool",
        "step-zero",
        "step-float",
        "extra-reading",
    ],
)
def test_settings_outside_their_ranges_are_refused(message: dict[str, Any], error: str) -> None:
    """Coherence is a number 0–1, the step an integer from 1, the demo flag a boolean."""
    with TestClient(create_app()) as client, client.websocket_connect(_url()) as ws:
        _exchange(ws, {"action": "start", "demo": True})
        assert _exchange(ws, message) == {"type": "error", "msg": error}


def test_a_later_plain_start_switches_to_the_own_loop() -> None:
    """``start`` without the flag returns the connection to the account's own loop."""
    with TestClient(create_app()) as client, client.websocket_connect(_url()) as ws:
        _exchange(ws, {"action": "start", "demo": True})
        _step(ws, 0.5, 1)
        assert _exchange(ws, {"action": "start"}) == {"type": "started"}
        answer = _exchange(ws, {"action": "ingest", "data": {}})
        assert answer["type"] in ("ingested", "adaptation")
        assert "source" not in answer
    assert forget_coordinator(USER, NO_DB) == 1
