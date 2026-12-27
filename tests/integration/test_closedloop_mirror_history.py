# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop history retention integration tests
"""Check the rolling adaptation history through public session and storage operations."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror

ACCOUNT = "history-retention"


def run_session(loop: ClosedLoopCoordinator, index: int) -> float:
    """Produce a distinguishable adaptation from a fresh cardiac interval series."""
    # Every successive difference has magnitude step, so RMSSD is exactly step.
    # Keep the series under the coherence window and give each session its own
    # analyzer and rule evaluator to avoid carrying over samples or cooldowns.
    step = index / 16
    expected = 1.0 - step / 50
    loop.configure(bio=BiometricsAnalyzer(), loop_engine=ClosedLoopController())
    loop.start()
    event = loop.on_data({"rr_intervals_ms": [800.0, 800.0 + step] * 10})
    assert event is not None
    assert event["action"] == "adjust_frequency:8.0"
    assert event["metrics"]["stress"] == pytest.approx(expected)
    loop.stop()
    return expected


def check_history(loop: ClosedLoopCoordinator, expected: list[float]) -> None:
    """Compare every retained event and the short tail with the input-derived sequence."""
    assert loop.status()["adaptation_count"] == len(expected)
    history = loop.history(202)
    assert [item["metrics"]["stress"] for item in history] == pytest.approx(expected)
    assert loop.history(3) == history[-3:]


def test_mirrored_history_evicts_only_oldest_adaptations(tmp_path: Path) -> None:
    """Cross the cap twice and verify both the local worker and an independent reader."""
    path = tmp_path / "history.db"
    loop = ClosedLoopCoordinator()
    # Prepare a known account snapshot just before the retention boundary.
    expected = [run_session(loop, index) for index in range(1, 200)]
    check_history(loop, expected)
    with closing(ClosedLoopStateMirror(path)) as mirror:
        # A new binding must read the store and never infer ownership of local events.
        mirror.start_session(ACCOUNT, loop.status(), loop.history(199))
        mirror.request_stop(ACCOUNT, None)
        loop.attach_state_mirror(mirror, ACCOUNT)
        check_history(loop, expected)
        for index in (200, 201, 202):
            expected.append(run_session(loop, index))
            check_history(loop, expected[-200:])

        # While attached, history() prefers the persisted copy over the local one.
        loop.attach_state_mirror(None, None)
        check_history(loop, expected[-200:])

    with closing(ClosedLoopStateMirror(path)) as reopened:
        reader = ClosedLoopCoordinator()
        reader.attach_state_mirror(reopened, ACCOUNT)
        check_history(reader, expected[-200:])
        assert reader.status()["running"] is False

        assert reader.history(0) == []
        assert reader.history(-1) == []


def test_history_does_not_follow_a_worker_to_an_empty_account(tmp_path: Path) -> None:
    """A new binding cannot expose or persist the previous account's events."""
    with closing(ClosedLoopStateMirror(tmp_path / "accounts.db")) as mirror:
        loop = ClosedLoopCoordinator()
        loop.attach_state_mirror(mirror, ACCOUNT)
        previous = run_session(loop, 1)
        loop.attach_state_mirror(mirror, ACCOUNT)
        check_history(loop, [previous])
        loop.attach_state_mirror(mirror, "other")
        check_history(loop, [])
        assert loop.status()["frequency_adjustment_count"] == 0
        current = run_session(loop, 2)
        check_history(loop, [current])
        loop.attach_state_mirror(mirror, ACCOUNT)
        check_history(loop, [previous])


def test_history_remains_stable_when_a_caller_edits_a_result() -> None:
    """Neither delivered event data nor later history reads own the retained metrics."""
    loop = ClosedLoopCoordinator()
    loop.configure(bio=BiometricsAnalyzer(), loop_engine=ClosedLoopController())
    loop.start()
    event = loop.on_data({"rr_intervals_ms": [800.0, 805.0] * 10})
    assert event is not None
    loop.stop()
    event["metrics"]["stress"] = 0.0
    check_history(loop, [0.9])
    loop.history()[0]["metrics"]["stress"] = 0.1
    check_history(loop, [0.9])
    assert loop.history(0) == []
    assert loop.history(-1) == []


def test_pending_event_cannot_follow_a_rebound_worker(tmp_path: Path) -> None:
    """Switch accounts after publication, before the first account's local application."""
    with (
        closing(ClosedLoopStateMirror(tmp_path / "pending.db")) as mirror,
        ThreadPoolExecutor(max_workers=1) as worker,
    ):
        loop = ClosedLoopCoordinator()
        loop.attach_state_mirror(mirror, ACCOUNT)
        loop.configure(bio=BiometricsAnalyzer(), loop_engine=ClosedLoopController())
        loop.start()
        original_generation = loop.command_generation
        with mirror.side_effect_guard(ACCOUNT):
            pending = worker.submit(loop.on_data, {"rr_intervals_ms": [800.0, 805.0] * 10})
            deadline = time.monotonic() + 120
            snapshot = mirror.load(ACCOUNT)
            assert snapshot is not None
            while not snapshot.history:
                assert time.monotonic() < deadline
                time.sleep(0.001)
                snapshot = mirror.load(ACCOUNT)
                assert snapshot is not None
            assert not pending.done()
            loop.attach_state_mirror(mirror, "other")
            loop.start()
            assert loop.command_generation == original_generation
        assert pending.result(timeout=120) is None
        assert loop.is_running
        check_history(loop, [])
        loop.attach_state_mirror(None, None)
        check_history(loop, [])
        assert loop.status()["frequency_adjustment_count"] == 0


def test_restart_during_rule_evaluation_discards_prior_history_candidate() -> None:
    """A result calculated before restart must not become the new session's first event."""
    loop = ClosedLoopCoordinator()

    class RestartingController(ClosedLoopController):
        """Restart at the boundary between native rule evaluation and publication."""

        def evaluate_rules(self, metrics: list[float], time_s: float) -> list[Any]:
            """Return a real adjustment after the original session has ended."""
            outcomes = super().evaluate_rules(metrics, time_s)
            assert outcomes
            loop.stop()
            loop.start()
            return outcomes

    loop.configure(bio=BiometricsAnalyzer(), loop_engine=RestartingController())
    loop.start()
    event = loop.on_data({"rr_intervals_ms": [800.0, 805.0] * 10})
    assert event is None
    assert loop.is_running
    check_history(loop, [])
    assert loop.status()["frequency_adjustment_count"] == 0
