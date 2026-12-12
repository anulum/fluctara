# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop recovery after mirror loss
"""Exercise coordinator recovery against real, independently modified SQLite mirrors."""

from __future__ import annotations

import multiprocessing
import sqlite3
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.biometrics.demo_signals import simulated_rr_interval, synthetic_eeg_frame
from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror

ACCOUNT = "recovery-subject"


def running_loop(mirror: ClosedLoopStateMirror) -> ClosedLoopCoordinator:
    """Commit a real adaptation so erasure has observable history and a command to cancel."""
    loop = ClosedLoopCoordinator()
    loop.attach_state_mirror(mirror, ACCOUNT)
    loop.configure(bio=BiometricsAnalyzer(), loop_engine=ClosedLoopController())
    loop.start()
    event = loop.on_data(
        {
            "hr_rr_ms": simulated_rr_interval(0.1, 1),
            "eeg_channels": [synthetic_eeg_frame(1)],
        }
    )
    assert event is not None and event["action"].startswith("adjust_frequency:")
    assert event["command_generation"] == loop.command_generation > 0
    (recorded,) = loop.history()
    assert recorded["action"] == event["action"]
    assert recorded["timestamp"] == event["timestamp"]
    assert recorded["metrics"] == event["metrics"]
    assert loop.is_running
    target = float(event["action"].split(":")[1])
    assert target != 10.0
    assert loop.record_command_ack(loop.command_generation, target) == (
        True,
        loop.command_generation,
    )
    return loop


@pytest.mark.parametrize("first_access", ["status", "history", "ingest", "delivery", "stop"])
def test_restore_before_session_discards_local_adaptation(
    tmp_path: Path, first_access: str
) -> None:
    """Each first access must independently detect rollback past the active session."""
    path = tmp_path / "state.db"
    with closing(ClosedLoopStateMirror(path)) as mirror:
        other = ClosedLoopCoordinator()
        other.attach_state_mirror(mirror, "unrelated")
        other.start()
        unaffected = mirror.load_state("unrelated")
        assert unaffected[0] is not None and unaffected[0].running

        # Keep the worker alive while restoring a snapshot from before its first start.
        with closing(sqlite3.connect(path)) as live, closing(sqlite3.connect(":memory:")) as prior:
            live.backup(prior)
            loop = running_loop(mirror)
            generation = loop.command_generation
            prior.backup(live)

        assert mirror.load_state(ACCOUNT) == (None, None)
        if first_access == "status":
            assert loop.status()["running"] is False
        elif first_access == "history":
            assert loop.history() == []
        elif first_access == "stop":
            loop.stop()
        elif first_access == "ingest":
            assert loop.on_data({"hr_rr_ms": simulated_rr_interval(0.1, 2)}) is None
        else:
            assert loop.verify_command_delivery(generation) == (False, 0)

        # Check local state before a second read could reconcile a missed rollback.
        assert not loop.is_running
        assert loop.command_generation == 0
        assert loop.history() == []
        assert loop.status()["adaptation_count"] == 0
        assert loop.record_command_ack(generation, 9.5) == (False, 0)
        assert mirror.load_state(ACCOUNT) == (None, None)
        assert mirror.load_state("unrelated") == unaffected
        assert loop.status()["target_frequency"] == 10.0
        assert loop.status()["frequency_adjustment_count"] == 0
        assert loop.last_acknowledged_target_hz is None
        loop.start()
        assert loop.command_generation > generation
        assert loop.record_command_ack(generation, 9.5) == (False, loop.command_generation)
        assert loop.is_running and loop.history() == []


def test_direct_restart_after_restore_retires_old_commands(tmp_path: Path) -> None:
    """An explicit restart can be the first operation after a database restore."""
    path = tmp_path / "restart.db"
    with (
        closing(ClosedLoopStateMirror(path)) as mirror,
        closing(sqlite3.connect(path)) as live,
        closing(sqlite3.connect(":memory:")) as prior,
    ):
        live.backup(prior)
        loop = running_loop(mirror)
        generation = loop.command_generation
        prior.backup(live)
        loop.start()
        assert loop.command_generation > generation
        assert loop.is_running and loop.history() == []
        assert loop.last_acknowledged_generation is None
        assert not loop.status()["has_bio"]
        assert not loop.record_command_ack(generation, 9.5)[0]


def withdraw(path: Path) -> bool:
    """Erase the account using a separately opened mirror with its own connection."""
    with closing(ClosedLoopStateMirror(path)) as mirror:
        return mirror.delete(ACCOUNT)


@pytest.mark.parametrize("remote", [False, True], ids=["second-connection", "second-process"])
def test_stop_after_withdrawal_preserves_erasure(tmp_path: Path, remote: bool) -> None:
    """A late stop must never republish local history over a committed withdrawal."""
    path = tmp_path / "state.db"
    with closing(ClosedLoopStateMirror(path)) as mirror:
        loop = running_loop(mirror)
        generation = loop.command_generation
        if remote:
            with ProcessPoolExecutor(
                max_workers=1, mp_context=multiprocessing.get_context("spawn")
            ) as worker:
                assert worker.submit(withdraw, path).result()
        else:
            assert withdraw(path)

        snapshot, withdrawn = mirror.load_state(ACCOUNT)
        assert snapshot is None and withdrawn is not None and withdrawn.withdrawn
        assert withdrawn.command_generation > generation
        loop.stop()
        assert not loop.is_running
        assert loop.command_generation > withdrawn.command_generation
        assert loop.record_command_ack(generation, 9.5) == (False, loop.command_generation)
        assert loop.history() == []

    with closing(ClosedLoopStateMirror(path)) as reopened:
        snapshot, stopped = reopened.load_state(ACCOUNT)
        assert snapshot is None and stopped is not None
        assert stopped.withdrawn and not stopped.running
        assert stopped.revision > withdrawn.revision
        assert stopped.command_generation == loop.command_generation
