# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session scoring and closed-loop adaptations
"""Observe scorer windows, delivered heartbeats, rule decisions and session transitions."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.evs.scorer import EVSScorer
from fluctara.sessions.models import SessionState, StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator
from tests.unit._session_signals import (
    PHASE_S,
    SAMPLES,
    adapt,
    advance,
    complete,
    cool,
    entrain,
    packet,
)


def test_baseline_feeds_evs_samples() -> None:
    """Every baseline sample reaches the scorer once and withdrawal resets it."""
    session = SessionOrchestrator()
    scorer = EVSScorer(window_seconds=1.0)
    session.configure(evs=scorer)
    session.start(StartSessionRequest(baseline_duration_s=900))
    advance(session, packet(count=3), "baseline")
    assert scorer.samples_added == 3
    assert scorer.snapshot_count == 0
    assert session.status()["evs_sample_rate"] == 256
    session.end_without_record()
    assert scorer.samples_added == 0


def test_baseline_stores_powers() -> None:
    """An accepted alpha baseline survives in the summary after the scorer resets."""
    session = SessionOrchestrator()
    scorer = EVSScorer(window_seconds=1.0)
    session.configure(evs=scorer)
    adapt(session)
    assert session.state == SessionState.ADAPTING
    assert scorer.has_baseline
    assert scorer.samples_added == SAMPLES
    assert scorer.target_hz == 10.0
    summary = session.abort()
    powers = summary["baseline_powers"]
    assert powers["alpha"] > 0
    assert powers["alpha"] > powers["theta"] + powers["beta"]
    assert not scorer.has_baseline
    assert summary["evs_grade"] == "F"
    assert summary["evs_avg"] == summary["evs_peak"] == 0.0


def test_adapting_waits_for_a_full_window() -> None:
    """An incomplete window and an absent channel cannot trigger entrainment."""
    session = SessionOrchestrator()
    scorer = EVSScorer(window_seconds=1.0)
    session.configure(evs=scorer)
    adapt(session)
    short = advance(session, packet(count=3), "adapting")
    empty = advance(session, {}, "adapting")
    assert "evs_score" not in short and "evs_snapshot" not in empty
    assert scorer.snapshot_count == 0
    scored = advance(session, packet(), "entraining")
    assert scored["evs_snapshot"] == scorer.latest_snapshot()
    assert scored["evs_score"] > 0
    assert session.state == SessionState.ENTRAINING
    assert session.abort()["aborted"] is True


def test_status_reports_the_mean_and_peak_of_the_scores_so_far() -> None:
    """Status uses one score per completed packet, even when each spans many windows."""
    session = SessionOrchestrator()
    scorer = EVSScorer(window_seconds=1.0)
    session.configure(evs=scorer, coordinator=ClosedLoopCoordinator())
    first = entrain(session)
    second = advance(session, packet(6.0), "entraining")
    assert scorer.snapshot_count > 2
    scores = [first["evs_score"], second["evs_score"]]
    assert scores[0] != scores[1]
    status = session.status()
    assert status["evs_avg"] == round(sum(scores) / 2, 1)
    assert status["evs_peak"] == round(max(scores), 1)
    assert status["evs_avg"] != status["evs_peak"]
    assert session.abort()["aborted"] is True


@pytest.mark.parametrize("withdraw", [False, True])
def test_entraining_counts_adaptations(withdraw: bool) -> None:
    """A real rule decision retunes the loop without feeding EEG or RR intervals twice."""
    session = SessionOrchestrator()
    scorer = EVSScorer(window_seconds=1.0)
    bio = BiometricsAnalyzer()
    loop = ClosedLoopCoordinator()
    loop.configure(loop_engine=ClosedLoopController())
    session.configure(evs=scorer, bio=bio, coordinator=loop)
    assert session.coordinator is loop
    entrain(session)
    before = scorer.target_hz
    intervals = [580.0, 582.0] * 15
    event = advance(session, {**packet(6.0), "rr_intervals_ms": intervals}, "entraining")
    decision = event["adaptation"]
    assert decision["evs_score"] == event["evs_score"]
    assert "stress_high_reduce_freq" in {rule["rule_name"] for rule in decision["outcomes"]}
    assert decision["action"].startswith("adjust_frequency:")
    assert loop.history() == [decision]
    assert scorer.target_hz == loop.status()["target_frequency"]
    assert scorer.target_hz != before
    assert scorer.samples_added == 3 * SAMPLES
    assert bio.hrv_buffer_len() == len(intervals)
    assert session.status()["adaptation_count"] == 1
    if withdraw:
        session.end_without_record()
        assert session.status()["adaptation_count"] == 0
        assert not session.telemetry()
    else:
        assert session.abort()["adaptation_count"] == 1
    assert not loop.is_running


@pytest.mark.parametrize("attach_loop", [False, True])
def test_entrainment_without_a_new_score(attach_loop: bool) -> None:
    """An RR-only packet and a packet off the selected stream never repeat a score."""
    scorer = EVSScorer(window_seconds=1.0)
    bio = BiometricsAnalyzer()
    session = SessionOrchestrator()
    if attach_loop:
        session.configure(coordinator=ClosedLoopCoordinator())
    session.configure(evs=scorer, bio=bio)
    entrain(session)
    previous = session.status()
    before = scorer.samples_added
    for data in (
        {"hr_rr_ms": 800.0},
        {"rr_intervals_ms": [], "hr_rr_ms": 810.0},
        {"rr_intervals_ms": [820.0, 830.0], "hr_rr_ms": 840.0},
        {**packet(), "sample_rate": 512},
    ):
        event = advance(session, data, "entraining")
        assert "evs_snapshot" not in event and "adaptation" not in event
    assert bio.hrv_buffer_len() == 4
    assert scorer.samples_added == before
    assert session.status()["evs_avg"] == previous["evs_avg"]
    assert session.status()["evs_rate_mismatch"] == 1
    session.abort()


@pytest.mark.parametrize("attach_loop", [False, True])
def test_cooldown_keeps_the_loop_stopped(attach_loop: bool) -> None:
    """On a long cooldown, new ticks neither finish the session nor restart the loop."""
    session = SessionOrchestrator()
    scorer = EVSScorer(window_seconds=1.0)
    loop = ClosedLoopCoordinator()
    if attach_loop:
        session.configure(coordinator=loop)
    session.configure(evs=scorer)
    entrain(session, target_duration_s=PHASE_S, cooldown_s=900)
    assert loop.is_running is attach_loop
    cool(session)
    assert session.state == SessionState.COOLDOWN
    assert not loop.is_running
    samples = scorer.samples_added
    assert "evs_snapshot" not in advance(session, packet(), "cooldown")
    assert scorer.samples_added == samples
    assert session.abort()["aborted"] is True


def test_only_one_packet_can_start_cooldown() -> None:
    """A late packet cannot publish a second transition once the loop has stopped."""
    session = SessionOrchestrator()
    loop = ClosedLoopCoordinator()
    session.configure(evs=EVSScorer(window_seconds=1.0), coordinator=loop)
    entrain(session, target_duration_s=PHASE_S, cooldown_s=900)
    sampled, finish = Event(), Event()

    def channel() -> Iterator[float]:
        """Keep the first input open while a second packet completes."""
        yield from packet()["eeg_channels"][0]
        sampled.set()
        assert finish.wait(120)

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(session.tick, {"eeg_channels": [channel()]})
        try:
            assert sampled.wait(120)
            last = cool(session)
            assert not loop.is_running
            history = session.telemetry()
            assert history[-1] == last
        finally:
            finish.set()
        assert pending.result(timeout=120) is None

    assert session.state == SessionState.COOLDOWN
    assert session.telemetry() == history
    assert session.abort()["telemetry_count"] == len(history)


def test_cooldown_to_complete() -> None:
    """Completion records the last window before the scorer and session are reset."""
    session = SessionOrchestrator()
    scorer = EVSScorer(window_seconds=1.0)
    session.configure(evs=scorer, coordinator=ClosedLoopCoordinator())
    entrain(session, target_duration_s=PHASE_S, cooldown_s=PHASE_S)
    cool(session)
    measured = scorer.session_summary(session.status()["elapsed_s"])
    summary = complete(session)
    assert summary["evs_grade"] == measured["verification_grade"]
    assert summary["aborted"] is False
    assert summary["telemetry_count"] == 3
    assert session.state == SessionState.IDLE
    assert session.session_id is None
    assert scorer.snapshot_count == 0
    assert session.tick({}) is None
