# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — A session's EVS reads the stream at its own sample rate
"""A session's EVS scorer is locked to the sample rate of the first EEG reading it receives.

The scorer used to stay at 256 Hz whatever the stream's rate, so a 200 Hz Ganglion's 7 Hz
baseline was recorded as alpha. The session now rebuilds its still-empty scorer at the first
reading's rate (the target is kept), and a later reading at any other rate is not scored at
all: it is counted as ``evs_rate_mismatch`` in the status and the telemetry, and the baseline
is never silently reset. Everything here is real: the session orchestrator, the EVS scorer,
the biometrics analyser and the closed-loop coordinator.
"""

from __future__ import annotations

import math
import time
from typing import Any

import pytest
from brainflow.board_shim import BoardIds, BoardShim

from fluctara.biometrics.processing import BiometricsAnalyzer
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.evs.scorer import EVSScorer
from fluctara.sessions.models import StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator

BASELINE_S = 1.0
THETA_HZ = 7.0


def _rate(board: BoardIds) -> float:
    """Return the sample rate BrainFlow declares for ``board``, in hertz."""
    return float(BoardShim.get_sampling_rate(board.value))


def _reading(rate: float | None, hz: float, start: int, n: int) -> dict[str, Any]:
    """A device reading as the device orchestrator projects it: EEG plus its declared rate."""
    effective = 256.0 if rate is None else rate
    reading: dict[str, Any] = {
        "eeg_channels": [
            [20.0 * math.sin(2 * math.pi * hz * (start + i) / effective) for i in range(n)]
        ]
    }
    if rate is not None:
        reading["sample_rate"] = rate
    return reading


def _session() -> tuple[SessionOrchestrator, EVSScorer]:
    """Start a real session with real EVS, biometrics and closed-loop engines."""
    evs = EVSScorer()
    orchestrator = SessionOrchestrator()
    orchestrator.configure(evs=evs, bio=BiometricsAnalyzer(), coordinator=ClosedLoopCoordinator())
    orchestrator.start(
        StartSessionRequest(baseline_duration_s=BASELINE_S, target_duration_s=60, cooldown_s=1)
    )
    return orchestrator, evs


def _baseline(orchestrator: SessionOrchestrator, rate: float | None, seconds: float) -> int:
    """Feed ``seconds`` of 7 Hz theta in 0.1 s readings; return how many samples were sent."""
    effective = 256.0 if rate is None else rate
    per = int(effective // 10)
    sent = 0
    for k in range(int(seconds * 10)):
        orchestrator.tick(_reading(rate, THETA_HZ, k * per, per))
        sent += per
    return sent


def _finish_baseline(orchestrator: SessionOrchestrator, rate: float | None) -> dict[str, Any]:
    """Let the baseline time elapse, finish it with one reading and return its powers."""
    time.sleep(BASELINE_S)
    orchestrator.tick(_reading(rate, THETA_HZ, 0, 1))
    summary = orchestrator.abort()
    powers: dict[str, Any] = summary["baseline_powers"]
    assert powers is not None, "the baseline was accepted"
    return powers


@pytest.mark.parametrize(
    "board",
    [BoardIds.GANGLION_BOARD, BoardIds.CYTON_BOARD, BoardIds.BIOLISTENER_BOARD],
    ids=lambda b: b.name,
)
def test_the_session_evs_reads_the_baseline_at_the_streams_rate(board: BoardIds) -> None:
    """A 7 Hz baseline is theta at 200, 250 and 500 Hz; the EVS locks to the stream's rate."""
    rate = _rate(board)
    orchestrator, evs = _session()

    _baseline(orchestrator, rate, 2.0)
    status = orchestrator.status()
    powers = _finish_baseline(orchestrator, rate)

    assert status["evs_sample_rate"] == rate
    assert status["evs_rate_mismatch"] == 0
    assert evs.sample_rate == rate
    assert powers["theta"] > powers["alpha"]
    assert powers["theta"] > powers["delta"]


def test_a_reading_at_another_rate_is_not_scored_and_is_counted() -> None:
    """After the lock at 200 Hz, 500 Hz and rate-less readings never reach the scorer."""
    orchestrator, evs = _session()
    sent = _baseline(orchestrator, 200.0, 1.0)
    assert evs.samples_added == sent

    for k in range(3):
        telemetry = orchestrator.tick(_reading(500.0, THETA_HZ, 50 * k, 50))
    orchestrator.tick(_reading(None, THETA_HZ, 0, 25))

    status = orchestrator.status()
    assert evs.samples_added == sent, "no sample at another rate was scored"
    assert status["evs_sample_rate"] == 200.0
    assert status["evs_rate_mismatch"] == 4
    assert telemetry is not None and telemetry["evs_rate_mismatch"] == 3
    orchestrator.abort()


def test_a_reading_with_an_unusable_rate_is_not_scored() -> None:
    """A declared rate outside 64-4096 Hz is neither scored nor locked; it is counted."""
    orchestrator, evs = _session()
    orchestrator.tick(_reading(1e9, THETA_HZ, 0, 25))

    assert evs.samples_added == 0
    assert orchestrator.status()["evs_rate_mismatch"] == 1
    assert orchestrator.status()["evs_sample_rate"] is None
    orchestrator.abort()


def test_a_first_reading_without_a_rate_locks_the_legacy_256_hz() -> None:
    """A reading that declares no rate is read at 256 Hz, as readings always were."""
    orchestrator, evs = _session()
    sent = _baseline(orchestrator, None, 0.3)

    assert orchestrator.status()["evs_sample_rate"] == 256.0
    assert evs.sample_rate == 256.0
    assert evs.samples_added == sent
    orchestrator.abort()


def test_a_scorer_another_holder_already_fed_is_not_retuned() -> None:
    """If the shared scorer holds samples before the first reading, nothing is scored."""
    orchestrator, evs = _session()
    evs.add_sample(1.0)

    orchestrator.tick(_reading(200.0, THETA_HZ, 0, 20))

    status = orchestrator.status()
    assert evs.sample_rate == 256.0
    assert evs.samples_added == 1
    assert status["evs_sample_rate"] is None
    assert status["evs_rate_mismatch"] == 1
    orchestrator.abort()


def test_a_new_session_unlocks_the_rate() -> None:
    """A new session starts with no locked rate and no mismatches."""
    orchestrator, _ = _session()
    _baseline(orchestrator, 200.0, 0.2)
    orchestrator.tick(_reading(500.0, THETA_HZ, 0, 50))
    orchestrator.abort()

    orchestrator.start(StartSessionRequest(baseline_duration_s=BASELINE_S))
    status = orchestrator.status()
    assert status["evs_sample_rate"] is None
    assert status["evs_rate_mismatch"] == 0
    orchestrator.abort()


# --- The scorer's retune ---------------------------------------------------------------------


def test_a_scorer_with_samples_refuses_to_change_its_rate() -> None:
    """Retuning would discard scored samples silently, so it is refused once any exists."""
    evs = EVSScorer()
    evs.add_sample(1.0)
    with pytest.raises(RuntimeError, match="sample rate"):
        evs.retune(200.0)
    assert evs.sample_rate == 256.0


def test_retuning_an_empty_scorer_keeps_its_target_and_baseline_collection() -> None:
    """An empty scorer retunes to the new rate and keeps its target and baseline collection."""
    evs = EVSScorer()
    evs.set_target(10.0)
    evs.start_baseline()

    evs.retune(200.0)
    for i in range(400):
        evs.add_baseline_sample(20.0 * math.sin(2 * math.pi * THETA_HZ * i / 200.0))
    powers = evs.finalize_baseline()

    assert evs.sample_rate == 200.0
    assert evs.target_hz == 10.0
    assert powers is not None and powers["theta"] > powers["alpha"]
    evs.reset()
    assert evs.samples_added == 0


def test_retuning_a_scorer_that_is_not_collecting_a_baseline_does_not_start_one() -> None:
    """Retune keeps the target and starts no baseline collection the scorer was not running."""
    evs = EVSScorer()
    evs.set_target(10.0)

    evs.retune(200.0)
    for i in range(400):
        evs.add_baseline_sample(20.0 * math.sin(2 * math.pi * THETA_HZ * i / 200.0))

    assert evs.sample_rate == 200.0
    assert evs.target_hz == 10.0
    assert evs.finalize_baseline() is None, "no baseline was being collected"
