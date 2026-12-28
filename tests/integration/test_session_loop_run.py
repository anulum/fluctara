# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of the closed-loop run that a session opens and ends
"""A session ends the closed-loop run that it opened, and leaves every other run alone.

The loop belongs to the account, so the closed-loop routes and a second worker start it as
well. The tests drive the real session, scorer, biometrics engine and loop; two workers share
one SQLite file, as they do in production.
"""

from __future__ import annotations

import math
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from fluctara.biometrics.processing import BiometricsAnalyzer
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror
from fluctara.evs.scorer import EVSScorer
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.sessions.models import SessionGoal, SessionState, StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator
from tests.served_app_support import ask, open_socket, served

RATE = 256
ACCOUNT = "two-workers"


class CutOff(list[float]):
    """Readings during which something else happens, right after the last one is taken."""

    def __init__(self, readings: list[float], event: Callable[[], object]) -> None:
        """Take the readings and the event that follows the last of them."""
        super().__init__(readings)
        self._event = event

    def __iter__(self) -> Iterator[float]:
        """Hand the readings out, then let the event happen."""
        yield from super().__iter__()
        self._event()


def _theta(seconds: int, start: int = 0) -> list[float]:
    """Return a 6 Hz sine, the frequency at which a focus session starts."""
    return [
        math.sin(2 * math.pi * 6.0 * sample / RATE)
        for sample in range(start * RATE, (start + seconds) * RATE)
    ]


def _session(
    loop: ClosedLoopCoordinator, target_s: float = 999.0, baseline_s: float = 0.001
) -> SessionOrchestrator:
    """Start a session with real engines on the given loop."""
    session = SessionOrchestrator()
    session.configure(evs=EVSScorer(sample_rate=RATE), bio=BiometricsAnalyzer(), coordinator=loop)
    session.start(
        StartSessionRequest(
            goal=SessionGoal.FOCUS, baseline_duration_s=baseline_s, target_duration_s=target_s
        )
    )
    time.sleep(baseline_s)
    return session


def _entrain(session: SessionOrchestrator, target_s: float) -> None:
    """Send readings until the session has its first score, then let its target pass."""
    for second in range(60):
        session.tick({"eeg_channels": [_theta(1, second)]})
        if session.state == SessionState.ENTRAINING:
            time.sleep(target_s)
            return
    pytest.fail("the session was never scored")


@pytest.fixture
def workers(tmp_path: Path) -> Iterator[tuple[ClosedLoopCoordinator, ClosedLoopCoordinator]]:
    """Yield the loops of one account in two workers that share a store."""
    path = tmp_path / "loop.db"
    with (
        closing(ClosedLoopStateMirror(path)) as here,
        closing(ClosedLoopStateMirror(path)) as there,
    ):
        loops = ClosedLoopCoordinator(), ClosedLoopCoordinator()
        loops[0].attach_state_mirror(here, ACCOUNT)
        loops[1].attach_state_mirror(there, ACCOUNT)
        yield loops


@pytest.mark.usefixtures("pro_members")
@pytest.mark.parametrize("over", ["rest", "socket"])
def test_an_aborted_session_stops_the_loop_that_the_account_sees(
    app: FastAPI, grant_biometrics: Callable[[str], None], over: str
) -> None:
    """The loop status says running during the session and stopped after the abort."""
    account = uuid.uuid4().hex
    grant_biometrics(account)
    signed_in = {"Authorization": f"Bearer {create_token(account, get_auth_secret())}"}
    http = TestClient(app, headers=signed_in)
    with served(app) as address, open_socket(address, account, "/ws/orchestrator") as socket:
        ask(socket, {"action": "start", "goal": "focus", "baseline_duration_s": 0.001})
        time.sleep(0.001)
        assert ask(socket, {"action": "tick", "data": {}})["state"] == "adapting"
        during = http.get("/api/v1/closedloop/status").json()["running"]
        if over == "rest":
            assert http.post("/api/v1/orchestrator/abort").json()["aborted"] is True
        else:
            assert ask(socket, {"action": "abort"})["aborted"] is True
        after = http.get("/api/v1/closedloop/status").json()["running"]
    assert (during, after) == (True, False)


@pytest.mark.usefixtures("pro_members")
@pytest.mark.parametrize("first", ["loop", "session"])
def test_an_aborted_session_leaves_a_loop_that_the_listener_started(
    app: FastAPI, grant_biometrics: Callable[[str], None], first: str
) -> None:
    """A loop started over its own socket goes on, before and after the session's own run."""
    account = uuid.uuid4().hex
    grant_biometrics(account)
    with (
        served(app) as address,
        open_socket(address, account, "/ws/orchestrator") as session,
        open_socket(address, account, "/ws/closedloop") as loop,
    ):
        if first == "loop":
            ask(loop, {"action": "start"})
        ask(session, {"action": "start", "goal": "focus", "baseline_duration_s": 0.001})
        if first == "session":
            time.sleep(0.001)
            assert ask(session, {"action": "tick", "data": {}})["state"] == "adapting"
            ask(loop, {"action": "start"})
        assert ask(session, {"action": "abort"})["aborted"] is True
        assert ask(loop, {"action": "status"})["running"] is True


@pytest.mark.parametrize("ending", ["abort", "end_without_record", "retire"])
def test_every_early_end_of_a_session_stops_its_run(ending: str) -> None:
    """A dropped or withdrawn session leaves no running loop either."""
    loop = ClosedLoopCoordinator()
    session = _session(loop)
    session.tick({})
    assert loop.is_running
    getattr(session, ending)()
    assert not loop.is_running
    assert session.state == SessionState.IDLE


@pytest.mark.parametrize("restarted", [False, True], ids=["own-run", "restarted-by-listener"])
def test_cooldown_stops_only_the_run_of_the_session(restarted: bool) -> None:
    """A loop that the listener started during the session outlives its cooldown."""
    loop = ClosedLoopCoordinator()
    session = _session(loop, target_s=0.001)
    session.tick({})
    _entrain(session, target_s=0.001)
    if restarted:
        loop.start()
    event = session.tick({})
    assert event is not None and event["state"] == "cooldown"
    assert loop.is_running is restarted


def test_an_abort_during_the_baseline_is_final() -> None:
    """The reading that was being taken neither starts the loop nor revives the session."""
    loop = ClosedLoopCoordinator()
    session = _session(loop)
    assert session.tick({"eeg_channels": [CutOff(_theta(1), session.abort)]}) is None
    assert session.state == SessionState.IDLE
    assert not loop.is_running


def test_an_abort_while_a_reading_is_scored_is_final() -> None:
    """A score that arrives after the abort does not revive the session."""
    loop = ClosedLoopCoordinator()
    session = _session(loop)
    session.tick({})
    late = {"eeg_channels": [_theta(10)], "rr_intervals_ms": CutOff([812.0], session.abort)}
    assert session.tick(late) is None
    assert session.state == SessionState.IDLE
    assert not loop.is_running


def test_an_abort_at_the_end_of_the_entrainment_is_final() -> None:
    """The last reading of the entrainment does not send an ended session into cooldown."""
    loop = ClosedLoopCoordinator()
    session = _session(loop, target_s=0.001)
    session.tick({})
    _entrain(session, target_s=0.001)
    assert session.tick({"rr_intervals_ms": CutOff([812.0], session.abort)}) is None
    assert session.state == SessionState.IDLE
    assert not loop.is_running


def test_an_abort_reaches_the_other_worker(
    workers: tuple[ClosedLoopCoordinator, ClosedLoopCoordinator],
) -> None:
    """The stop is written to the shared store, where every worker reads it."""
    here, there = workers
    session = _session(here)
    session.tick({})
    assert there.status()["running"] is True
    session.abort()
    assert (here.status()["running"], there.status()["running"]) == (False, False)


def test_an_abort_leaves_the_run_of_another_worker(
    workers: tuple[ClosedLoopCoordinator, ClosedLoopCoordinator],
) -> None:
    """A run that another worker started since is not the session's to stop."""
    here, there = workers
    session = _session(here)
    session.tick({})
    there.start()
    session.abort()
    assert there.status()["running"] is True


def test_an_ended_session_writes_nothing_after_a_withdrawal(
    workers: tuple[ClosedLoopCoordinator, ClosedLoopCoordinator], tmp_path: Path
) -> None:
    """The store keeps the withdrawal as it is when the session ends after it."""
    loop = workers[0]
    session = _session(loop)
    session.tick({})
    with closing(ClosedLoopStateMirror(tmp_path / "loop.db")) as store:
        store.delete(ACCOUNT)
        withdrawn = store.load_state(ACCOUNT)
        loop.erase_local_state()
        session.retire()
        assert store.load_state(ACCOUNT) == withdrawn


def test_an_abort_can_be_repeated_when_the_store_fails(
    workers: tuple[ClosedLoopCoordinator, ClosedLoopCoordinator], tmp_path: Path
) -> None:
    """The loop of this worker stops at once, and the repeated abort reaches the others."""
    here, there = workers
    session = _session(here)
    session.tick({})
    with closing(sqlite3.connect(tmp_path / "loop.db")) as store:
        store.execute("ALTER TABLE closedloop_state RENAME TO unavailable")
        with pytest.raises(sqlite3.OperationalError):
            session.abort()
        assert not here.is_running
        store.execute("ALTER TABLE unavailable RENAME TO closedloop_state")
    assert session.abort()["aborted"] is True
    assert there.status()["running"] is False


def test_a_stopped_run_is_not_stopped_twice() -> None:
    """The answer says whether the named run was still going."""
    loop = ClosedLoopCoordinator()
    run = loop.start()
    answers: list[Any] = [loop.stop_run(run + 1), loop.stop_run(run), loop.stop_run(run)]
    assert answers == [False, True, False]
