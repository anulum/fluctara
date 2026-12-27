# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop command dispatch integration tests

"""Check the gap between a committed adaptation and its local application."""

from __future__ import annotations

import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.biometrics.demo_signals import simulated_rr_interval, synthetic_eeg_frame
from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror

ACCOUNT = "dispatch-session"


@pytest.mark.parametrize(
    "transition", ["continue", "replace", "restore", "rollback", "withdraw", "stop"]
)
def test_session_must_still_be_current_at_dispatch(tmp_path: Path, transition: str) -> None:
    """Interleave a session transition with a real adaptation at the public side-effect guard."""
    path = tmp_path / "dispatch.db"
    with (
        closing(ClosedLoopStateMirror(path)) as mirror,
        closing(sqlite3.connect(path)) as live,
        closing(sqlite3.connect(":memory:")) as before_start,
        ThreadPoolExecutor(max_workers=1) as worker,
    ):
        live.backup(before_start)
        loop = ClosedLoopCoordinator()
        loop.attach_state_mirror(mirror, ACCOUNT)
        loop.configure(bio=BiometricsAnalyzer(), loop_engine=ClosedLoopController())
        loop.start()
        generation = loop.command_generation
        initial = loop.status()
        if transition == "rollback":
            # Restore a running session with the same generation but no proposal.
            live.backup(before_start)
        packet = {
            "hr_rr_ms": simulated_rr_interval(0.1, 1),
            "eeg_channels": [synthetic_eeg_frame(1)],
        }

        # SQL publication can proceed under the guard, but local dispatch must wait.
        with mirror.side_effect_guard(ACCOUNT):
            snapshot = mirror.load(ACCOUNT)
            assert snapshot is not None and not snapshot.history
            pending = worker.submit(loop.on_data, packet)
            deadline = time.monotonic() + 120
            while not snapshot.history:
                assert time.monotonic() < deadline, "No adaptation published"
                time.sleep(0.001)
                snapshot = mirror.load(ACCOUNT)
                assert snapshot is not None
            assert not pending.done()
            (candidate,) = snapshot.history
            assert candidate["action"].startswith("adjust_frequency:")
            target = snapshot.status["target_frequency"]
            assert target != initial["target_frequency"]
            assert snapshot.command_generation == generation

            if transition == "replace":
                replacement = ClosedLoopCoordinator()
                replacement.attach_state_mirror(mirror, ACCOUNT)
                replacement.start()
                assert replacement.command_generation > generation
            elif transition == "restore":
                before_start.backup(live)
                assert mirror.load_state(ACCOUNT) == (None, None)
            elif transition == "rollback":
                before_start.backup(live)
                restored = mirror.load(ACCOUNT)
                assert restored is not None and not restored.history
                assert restored.command_generation == generation
                assert restored.revision < snapshot.revision
            elif transition == "withdraw":
                assert mirror.delete(ACCOUNT)
            elif transition == "stop":
                loop.stop(sync_mirror=False)

        event = pending.result(timeout=120)
        if transition == "continue":
            assert event is not None and event["command_generation"] == generation
            assert event["action"] == candidate["action"]
            assert loop.record_command_ack(generation, target) == (True, generation)
            assert loop.last_acknowledged_generation == generation
            assert loop.last_acknowledged_target_hz == target
        else:
            assert event is None
            assert not loop.is_running

        if transition == "rollback":
            stopped = mirror.load(ACCOUNT)
            assert stopped is not None and not stopped.running
            assert stopped.command_generation > generation
            assert not stopped.history
            assert not loop.record_command_ack(generation, target)[0]
        elif transition == "withdraw":
            erased, barrier = mirror.load_state(ACCOUNT)
            assert erased is None and barrier is not None and barrier.withdrawn
            assert not loop.verify_command_delivery(generation)[0]

        # Inspect the worker itself. A mirrored candidate alone cannot prove dispatch.
        loop.attach_state_mirror(None, None)
        local = loop.status()
        if transition == "continue":
            assert local["target_frequency"] == target
            assert local["frequency_adjustment_count"] == 1
            assert loop.history() == [event]
        else:
            assert local["target_frequency"] == initial["target_frequency"]
            assert local["frequency_adjustment_count"] == 0
            assert loop.history() == []
