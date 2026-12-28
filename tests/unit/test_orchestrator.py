# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session lifecycle, telemetry and start reservations
"""Exercise an orchestrator through start, tick, status and each way to stop."""

from __future__ import annotations

import socket
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from httpx import HTTPTransport
from pydantic import ValidationError

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.sessions.models import SessionState, StartSessionRequest
from fluctara.sessions.orchestrator import (
    SessionOrchestrator,
    SessionSafetyUnavailable,
    SessionStateConflict,
)
from fluctara.spaceweather.noaa_feed import NoaaSwpcFeed
from fluctara.spaceweather.provider import SpaceWeatherProvider
from tests.unit._session_signals import adapt, advance, packet


def test_initial_state_is_idle() -> None:
    """An idle session neither scores nor retains a packet."""
    session = SessionOrchestrator()
    assert session.state == SessionState.IDLE
    assert session.session_id is None
    assert session.coordinator is None
    assert session.status()["session_id"] is None
    assert session.status()["state"] == "idle"
    assert session.tick(packet()) is None
    assert session.telemetry() == []
    assert session.abort() == {"state": "idle"}


def test_start_transitions_to_baseline() -> None:
    """A start reserves the session identifier until the session ends."""
    session = SessionOrchestrator()
    started = session.start(StartSessionRequest())
    assert started["state"] == "baseline"
    assert session.state == SessionState.BASELINE
    assert session.session_id == started["session_id"]
    assert session.session_id
    assert session.status()["state"] == started["state"]
    assert session.status()["session_id"] == started["session_id"]
    assert session.abort()["session_id"] == started["session_id"]
    assert session.session_id is None


def test_start_from_non_idle_raises() -> None:
    """A conflict leaves the active baseline and its telemetry intact."""
    session = SessionOrchestrator()
    first = session.start(StartSessionRequest(baseline_duration_s=900))
    event = advance(session, packet(), "baseline")
    with pytest.raises(SessionStateConflict, match="Cannot start from state baseline"):
        session.start(StartSessionRequest())
    assert session.session_id == first["session_id"]
    assert session.telemetry() == [event]
    session.end_without_record()


def test_a_start_reservation_precedes_the_baseline() -> None:
    """A second caller cannot start while the first observation is still in flight."""
    session = SessionOrchestrator()
    with socket.socket() as listening, ThreadPoolExecutor(max_workers=1) as pool:
        listening.bind(("127.0.0.1", 0))
        listening.listen(1)
        listening.settimeout(120)
        # Hold a real CONNECT request locally. Closing the socket without a response
        # exercises an unavailable observation without reaching an external feed.
        proxy = f"http://127.0.0.1:{listening.getsockname()[1]}"
        feed = NoaaSwpcFeed(transport=HTTPTransport(proxy=proxy), timeout_s=300)
        session.configure(spaceweather=SpaceWeatherProvider(feed))
        pending = pool.submit(session.start, StartSessionRequest())
        connection, _ = listening.accept()
        with connection:
            assert session.status()["state"] == "idle"
            with pytest.raises(SessionStateConflict, match="Session start already in progress"):
                session.start(StartSessionRequest())
        started = pending.result(timeout=120)
    assert started["state"] == "baseline"
    assert started["session_id"] == session.session_id
    assert "spaceweather" not in session.abort()["insights"]


@pytest.mark.parametrize("name", ["evs", "bio", "coordinator"])
def test_safety_failures_prevent_start_but_optional_failures_are_reported(name: str) -> None:
    """Recovery of the safety subsystems permits a fresh session with optional gaps."""
    session = SessionOrchestrator()
    session.note_init_failures(safety=(name,), optional=("cgm",))
    with pytest.raises(SessionSafetyUnavailable, match=name) as problem:
        session.start(StartSessionRequest())
    assert problem.value.subsystems == (name,)
    assert session.session_id is None
    session.note_init_failures(safety=(), optional=("cgm",))
    session.start(StartSessionRequest())
    assert session.status()["unavailable_subsystems"] == ["cgm"]
    session.end_without_record()


def test_retirement_is_final() -> None:
    """Retiring a running session releases it and refuses every later start."""
    session = SessionOrchestrator()
    session.start(StartSessionRequest(baseline_duration_s=900))
    advance(session, packet(), "baseline")
    session.retire()
    assert session.session_id is None
    assert session.telemetry() == []
    with pytest.raises(SessionStateConflict, match="Session no longer available"):
        session.start(StartSessionRequest())


@pytest.mark.parametrize("device_type", ["muse", "crown", "nonexistent_device", ""])
def test_unknown_device_type_is_refused_before_a_session_exists(device_type: str) -> None:
    """A request must name an entry in the device catalogue."""
    with pytest.raises(ValidationError, match=f"Unknown device type: {device_type}"):
        StartSessionRequest(device_type=device_type)


def test_signal_source_without_device_manager_is_client_supplied() -> None:
    """The caller remains the signal source throughout an unconnected session."""
    session = SessionOrchestrator()
    started = session.start(StartSessionRequest(baseline_duration_s=900))
    event = advance(session, packet(), "baseline")
    for record in (started, session.status(), event, session.telemetry(1)[0], session.abort()):
        assert record["signal_source"] == "client_supplied"
        assert record["device_integration"] is None
    assert session.status()["signal_source"] is None


@pytest.mark.parametrize("attach_loop", [False, True])
def test_without_a_scorer_the_session_waits_for_a_score(attach_loop: bool) -> None:
    """A missing scorer prevents entrainment with or without other subsystems."""
    session = SessionOrchestrator()
    loop = ClosedLoopCoordinator()
    if attach_loop:
        session.configure(coordinator=loop)
    first = adapt(session)
    second = advance(session, packet(), "adapting")
    assert session.state == SessionState.ADAPTING
    assert session.telemetry() == [first, second]
    assert loop.is_running is attach_loop
    status = session.status()
    assert status["session_id"] == first["session_id"] == second["session_id"]
    assert status["state"] == "adapting"
    assert status["telemetry_count"] == 2
    assert status["evs_avg"] == status["evs_peak"] == 0.0
    summary = session.abort()
    assert summary["session_id"] == first["session_id"]
    assert summary["aborted"] is True
    assert summary["state"] == "complete"
    assert summary["evs_grade"] == "F"
    assert summary["evs_avg"] == summary["evs_peak"] == 0.0
    assert session.status()["state"] == "idle"
    assert session.session_id is None
    assert not loop.is_running


def test_concurrent_ticks_and_retained_telemetry() -> None:
    """Four producers commit exactly eighty baseline events with the same identifier."""
    session = SessionOrchestrator()
    started = session.start(StartSessionRequest(baseline_duration_s=900))

    def send() -> list[dict[str, Any]]:
        """Collect the events observed by one producer."""
        return [advance(session, packet(count=3), "baseline") for _ in range(20)]

    with ThreadPoolExecutor(max_workers=4) as pool:
        workers = [pool.submit(send) for _ in range(4)]
        replies = [event for worker in workers for event in worker.result(timeout=120)]
    recorded = session.telemetry(100)
    assert len(recorded) == len(replies) == session.status()["telemetry_count"] == 80
    assert sorted(e["timestamp"] for e in replies) == sorted(e["timestamp"] for e in recorded)
    assert all(event["session_id"] == started["session_id"] for event in recorded)
    assert session.telemetry(2) == recorded[-2:]
    assert session.telemetry(0) == recorded
    assert session.telemetry(-2) == recorded[2:]
    session.end_without_record()


def test_telemetry_capped() -> None:
    """The cap evicts the oldest packets and withdrawal clears the retained events."""
    session = SessionOrchestrator()
    session.start(StartSessionRequest(baseline_duration_s=900))
    limit = SessionOrchestrator.MAX_TELEMETRY
    events = [advance(session, {}, "baseline") for _ in range(limit + 100)]
    assert session.telemetry(limit + 100) == events[-limit:]
    assert session.status()["telemetry_count"] == limit
    session.end_without_record()
    assert session.telemetry() == []
