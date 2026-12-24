# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Dropped session orchestrators stop their devices
"""The session registry ends the session of every orchestrator it drops.

A dropped orchestrator used to keep its session, so its synthetic generator (or a hardware
adapter) kept streaming into an orchestrator no request could reach again. These tests run a
real synthetic device thread and check that it stops on every path that drops an orchestrator.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import TYPE_CHECKING, cast

import pytest

from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.sessions import registry
from fluctara.sessions.models import SessionState, StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator, SessionStateConflict

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_JOIN_SECONDS = 3.0


@pytest.fixture(autouse=True)
def _empty_registry() -> Iterator[None]:
    """Start and finish every test with no orchestrator held."""
    registry.reset()
    yield
    registry.reset()


def _running_session(
    account: str,
) -> tuple[SessionOrchestrator, DeviceOrchestrator, threading.Thread]:
    """Hold a started session for ``account`` and return it, its devices and the device thread."""
    devices = DeviceOrchestrator()
    orchestrator = SessionOrchestrator(account_id=account)
    orchestrator.configure(device_manager=devices)
    registry._orchestrators.set(account, orchestrator)
    before = set(threading.enumerate())
    orchestrator.start(StartSessionRequest(device_type="synthetic_eeg"))
    started = [thread for thread in threading.enumerate() if thread not in before]
    assert len(started) == 1
    assert started[0].is_alive()
    assert len(devices.status()["connections"]) == 1
    return orchestrator, devices, started[0]


def _assert_stopped(
    orchestrator: SessionOrchestrator, devices: DeviceOrchestrator, thread: threading.Thread
) -> None:
    """The session is idle, the device is gone and its thread has finished."""
    thread.join(_JOIN_SECONDS)
    assert not thread.is_alive()
    assert orchestrator.state == SessionState.IDLE
    assert orchestrator.session_id is None
    with pytest.raises(SessionStateConflict, match="Session no longer available"):
        orchestrator.start(StartSessionRequest(device_type="synthetic_eeg"))
    assert devices.status() == {"connections": {}}


def test_reset_ends_every_session_and_stops_each_device() -> None:
    """Dropping every orchestrator stops the device of each running session."""
    alice = _running_session("alice")
    bob = _running_session("bob")
    registry.reset()
    _assert_stopped(*alice)
    _assert_stopped(*bob)


def test_discard_ends_only_that_accounts_session() -> None:
    """Discarding one account stops its device and leaves the other session running."""
    alice = _running_session("alice")
    bob_orchestrator, bob_devices, bob_thread = _running_session("bob")
    registry.discard("alice")
    _assert_stopped(*alice)
    assert bob_thread.is_alive()
    assert bob_orchestrator.state == SessionState.BASELINE
    assert registry.orchestrator_for("bob") is bob_orchestrator
    assert len(bob_devices.status()["connections"]) == 1


def test_an_idle_orchestrator_expires_with_its_device_stopped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An orchestrator idle beyond the limit is dropped on the next lookup and its device stops."""
    now = [0.0]
    monkeypatch.setattr(registry._orchestrators, "_clock", lambda: now[0])
    alice = _running_session("alice")
    now[0] = 1801.0
    fresh = registry.orchestrator_for("bob")
    _assert_stopped(*alice)
    assert fresh is not alice[0]


def test_forgetting_an_account_still_ends_its_session_once() -> None:
    """The biometric withdrawal path pops the orchestrator and ends the session itself."""
    alice = _running_session("alice")
    assert registry.forget_orchestrator("alice", cast("Session", None)) == 1
    _assert_stopped(*alice)
