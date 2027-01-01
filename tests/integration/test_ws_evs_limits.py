# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Limits of the EVS socket
"""One frame of ``/ws/evs`` can neither take the server's memory nor end the connection."""

from __future__ import annotations

import json
import math
import uuid
from collections.abc import Callable, Iterator
from contextlib import ExitStack, suppress
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from websockets.exceptions import ConnectionClosed

from fluctara.evs.scorer import MAX_BASELINE_SECONDS, MAX_BATCH_SAMPLES
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.ws.evs import BASELINE_FULL, INVALID_VOLTAGES, NOT_CONFIGURED
from tests.served_app_support import HANG_S, answer, ask, open_socket, served

pytest.importorskip("fluctara_engine")

ACCOUNT = "evs-limits"


@pytest.fixture
def socket(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> Iterator[WebSocketTestSession]:
    """Open the socket of an account that has chosen the processing of its EEG."""
    grant_biometrics(ACCOUNT)
    token = create_token(ACCOUNT, get_auth_secret())
    with client.websocket_connect(f"/ws/evs?token={token}") as ws:
        yield ws


def _batch_reply(ws: WebSocketTestSession) -> tuple[int, dict[str, Any]]:
    """Count score messages and return the first response that ends the batch."""
    snapshots = 0
    reply: dict[str, Any] = ws.receive_json()
    while reply["type"] == "evs_snapshot":
        snapshots += 1
        reply = ws.receive_json()
    return snapshots, reply


@pytest.mark.parametrize(
    "manual", ["manual/userguide/configuration.md", "sphinx/userguide/configuration.rst"]
)
def test_manual_configuration(socket: WebSocketTestSession, manual: str) -> None:
    """Send the printed configuration and compare the actual acknowledgement with the guide."""
    text = (Path(__file__).resolve().parents[2] / "docs" / manual).read_text(encoding="utf-8")
    section = text.split("EVS Configuration\n", 1)[1]
    decoder = json.JSONDecoder()
    frame, end = decoder.raw_decode(section, section.index("{"))
    reply, _ = decoder.raw_decode(section, section.index("{", end))
    socket.send_text(json.dumps(frame))
    assert socket.receive_json() == reply

    # The requested 1,280 samples round up to the 2,048 used by the FFT.
    socket.send_json({"action": "start"})
    assert socket.receive_json()["type"] == "session_started"
    signal = _alpha(2048, 256.0)
    socket.send_json({"action": "samples", "voltages": signal[:-1]})
    assert _batch_reply(socket) == (0, {"type": "batch_complete", "snapshots": 0, "samples": 2047})
    socket.send_json({"action": "samples", "voltages": signal[-1:]})
    assert _batch_reply(socket) == (1, {"type": "batch_complete", "snapshots": 1, "samples": 1})


@pytest.mark.parametrize("manual", ["manual/api/evs.md", "sphinx/api/evs.rst"])
def test_manual_scoring_exchange(socket: WebSocketTestSession, manual: str) -> None:
    """A four-sample batch completes without inventing a score or a passing grade."""
    text = (Path(__file__).resolve().parents[2] / "docs" / manual).read_text(encoding="utf-8")
    section = text.split("Example exchange\n", 1)[1]
    messages = [json.loads(line) for line in section.splitlines() if line.lstrip().startswith("{")]
    assert len(messages) == 7
    for command, reply in zip(messages[:-1:2], messages[1::2], strict=True):
        socket.send_json(command)
        assert socket.receive_json() == reply
    socket.send_json(messages[-1])
    result = socket.receive_json()
    assert result["type"] == "session_summary"
    assert result["data"]["total_snapshots"] == 0
    assert result["data"]["verification_grade"] == "F"


def _ask(ws: WebSocketTestSession, frame: dict[str, Any]) -> dict[str, Any]:
    ws.send_text(json.dumps(frame))
    reply: dict[str, Any] = ws.receive_json()
    return reply


def _configure(**settings: Any) -> dict[str, Any]:
    return {"action": "configure", "sample_rate": 64.0, **settings}


def _alpha(count: int, rate: float) -> list[float]:
    return [20.0 * math.sin(2.0 * math.pi * 10.0 * i / rate) for i in range(count)]


# Without the limits each value below builds a small scorer or closes the socket. The value that
# took 32 GiB is not sent: a test that fails must not end the machine it runs on.
@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("window_seconds", 30.1),
        ("window_seconds", 0.4),
        ("window_seconds", -1.0),
        ("window_seconds", math.nan),
        ("window_seconds", 10**400),
        ("window_seconds", "5"),
        ("window_seconds", True),
        ("update_interval_ms", 99),
        ("update_interval_ms", 60_001),
        ("update_interval_ms", 2**40),
        ("artifact_threshold_uv", 0.5),
        ("artifact_threshold_uv", math.inf),
        ("artifact_threshold_uv", []),
        ("target_hz", 0),
        ("target_hz", 200.5),
        ("target_hz", {}),
    ],
    ids=lambda value: repr(value)[:12],
)
def test_configure_names_the_setting_that_is_out_of_range(
    socket: WebSocketTestSession, name: str, value: Any
) -> None:
    """The refusal names the setting, and the scorer that stood before still works."""
    assert _ask(socket, _configure())["type"] == "configured"
    refusal = _ask(socket, _configure(**{name: value}))
    assert (refusal["type"], refusal["code"]) == ("error", f"invalid_{name}")
    assert refusal["msg"].startswith(f"{name} must be a finite number from ")
    assert _ask(socket, {"action": "stop"})["type"] == "session_summary"


def test_configure_takes_both_ends_of_every_range(socket: WebSocketTestSession) -> None:
    """The heaviest and the lightest allowed scorer are built."""
    heaviest = {
        "sample_rate": 4096.0,
        "window_seconds": 30.0,
        "update_interval_ms": 100,
        "artifact_threshold_uv": 10_000.0,
        "target_hz": 200.0,
    }
    lightest = {
        "sample_rate": 64.0,
        "window_seconds": 0.5,
        "update_interval_ms": 60_000,
        "artifact_threshold_uv": 1.0,
        "target_hz": 0.1,
    }
    for settings in (heaviest, lightest):
        assert _ask(socket, _configure(**settings)) == {
            "type": "configured",
            "target_hz": settings["target_hz"],
            "sample_rate": settings["sample_rate"],
        }


def test_start_refuses_a_target_out_of_range(socket: WebSocketTestSession) -> None:
    """``start`` checks its target like ``configure``."""
    assert _ask(socket, _configure())["type"] == "configured"
    refusal = _ask(socket, {"action": "start", "target_hz": "ten"})
    assert refusal["code"] == "invalid_target_hz"
    assert _ask(socket, {"action": "start", "target_hz": 10})["type"] == "session_started"


@pytest.mark.parametrize("action", ["baseline_data", "samples"])
@pytest.mark.parametrize(
    "voltages",
    [None, "12", {"0": 1.0}, [1.0, None], [True], ["1"], [math.nan], [math.inf], [10**400]],
    ids=lambda value: repr(value)[:12],
)
def test_voltages_that_are_no_numbers_are_refused(
    socket: WebSocketTestSession, action: str, voltages: Any
) -> None:
    """The socket stays open and none of the voltages is counted."""
    assert _ask(socket, _configure())["type"] == "configured"
    assert _ask(socket, {"action": action, "voltages": voltages}) == INVALID_VOLTAGES
    assert _ask(socket, {"action": "samples", "voltages": [1, 2.5]}) == {
        "type": "batch_complete",
        "snapshots": 0,
        "samples": 2,
    }


def test_a_frame_carries_at_most_the_batch_limit(socket: WebSocketTestSession) -> None:
    """The largest batch is taken and one voltage more is not."""
    assert _ask(socket, _configure())["type"] == "configured"
    full = [0.0] * MAX_BATCH_SAMPLES
    assert _ask(socket, {"action": "samples", "voltages": full})["samples"] == MAX_BATCH_SAMPLES
    assert _ask(socket, {"action": "samples", "voltages": [*full, 0.0]}) == INVALID_VOLTAGES


def test_a_baseline_ends_after_ten_minutes_of_signal(socket: WebSocketTestSession) -> None:
    """The batch that would make it longer is refused whole; what was collected still counts."""
    assert _ask(socket, _configure(window_seconds=1.0))["type"] == "configured"
    assert _ask(socket, {"action": "baseline_start"})["type"] == "baseline_started"
    longest = MAX_BASELINE_SECONDS * 64
    first = {"action": "baseline_data", "voltages": _alpha(longest - 1, 64.0)}
    assert _ask(socket, first) == {"type": "baseline_data_received", "count": longest - 1}
    assert _ask(socket, {"action": "baseline_data", "voltages": [1.0, 1.0]}) == BASELINE_FULL
    last = {"action": "baseline_data", "voltages": [1.0]}
    assert _ask(socket, last) == {"type": "baseline_data_received", "count": 1}
    result = _ask(socket, {"action": "baseline_finalize"})
    assert result["baseline"]["alpha"] > 0.0
    assert _ask(socket, {"action": "baseline_start"})["type"] == "baseline_started"
    assert _ask(socket, first)["count"] == longest - 1


def test_a_choice_withdrawn_during_the_scoring_sends_nothing_of_it(
    client: TestClient, socket: WebSocketTestSession, grant_biometrics: Callable[[str], None]
) -> None:
    """The scores of voltages that the account no longer wants processed stay on the server."""
    heavy = _configure(sample_rate=4096.0, window_seconds=30.0, update_interval_ms=100)
    batch = {"action": "samples", "voltages": _alpha(MAX_BATCH_SAMPLES, 4096.0)}
    headers = {"Authorization": f"Bearer {create_token(ACCOUNT, get_auth_secret())}"}
    reply: dict[str, Any] = {}
    # A withdrawal that comes before or after the scoring gets another answer and is repeated.
    while reply != NOT_CONFIGURED:
        grant_biometrics(ACCOUNT)
        assert _ask(socket, {**heavy, "target_hz": 10.0})["type"] == "configured"
        # Two batches fill the window, so the third one is scored from its first voltages on.
        for _ in range(2):
            assert _ask(socket, batch)["type"] == "batch_complete"
        socket.send_json(batch)
        url = "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC"
        assert client.post(url, headers=headers).status_code == 200
        _, reply = _batch_reply(socket)
    assert _ask(socket, {"action": "stop"}) == NOT_CONFIGURED


def test_the_server_answers_others_while_it_scores(
    app: FastAPI, grant_biometrics: Callable[[str], None]
) -> None:
    """The heaviest batch of one account does not hold up the socket of another one."""
    grant_biometrics(ACCOUNT)
    heavy = _configure(sample_rate=4096.0, window_seconds=30.0, update_interval_ms=100)
    batch = {"action": "samples", "voltages": _alpha(MAX_BATCH_SAMPLES, 4096.0)}
    with (
        served(app) as address,
        open_socket(address, ACCOUNT, "/ws/evs") as scoring,
        open_socket(address, uuid.uuid4().hex, "/ws/evs") as other,
    ):
        assert ask(scoring, {**heavy, "target_hz": 10.0})["type"] == "configured"
        for _ in range(2):
            assert ask(scoring, batch)["type"] == "batch_complete"
        scoring.send(json.dumps(batch))
        answered = 0
        while True:
            assert ask(other, {"action": "reset"}) == {"type": "reset"}
            answered += 1
            with suppress(TimeoutError):
                assert json.loads(scoring.recv(timeout=0))["type"] == "evs_snapshot"
                break
        # On the event loop only the questions before and after the scoring would be answered.
        assert answered >= 10


def test_the_sockets_count_with_the_sensor_sockets(app: FastAPI) -> None:
    """Nineteen device sockets and one EVS socket fill the places of an account."""
    account = uuid.uuid4().hex
    with served(app) as address, ExitStack() as tabs:
        for _ in range(19):
            tab = tabs.enter_context(open_socket(address, account, "/ws/devices"))
            assert ask(tab, {"action": "status"})["type"] == "status"
        last = tabs.enter_context(open_socket(address, account, "/ws/evs"))
        assert ask(last, {"action": "reset"}) == {"type": "reset"}
        with open_socket(address, account, "/ws/evs") as extra:
            assert answer(extra)["code"] == "socket_limit_reached"
            with pytest.raises(ConnectionClosed):
                extra.recv(timeout=HANG_S)
