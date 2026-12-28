# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session observations during entrainment
"""Exercise optional consumers, glucose validation and ownership of the retained events."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from typing import Any

import pytest

from fluctara.coherencehealing.simulator import CoherenceHealingSimulator
from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder
from fluctara.evs.scorer import EVSScorer
from fluctara.sacredgeometry.visualizer import SacredGeometryVisualizer
from fluctara.sessions.models import StartSessionRequest
from fluctara.sessions.orchestrator import CgmReadingRejected, SessionOrchestrator
from tests.unit._session_signals import adapt, advance, entrain, packet


@pytest.mark.parametrize("active", [True, False])
def test_healing_observations_belong_to_an_active_simulation(active: bool) -> None:
    """Only a live simulation contributes an update and a final readout."""
    session = SessionOrchestrator()
    simulator = CoherenceHealingSimulator()
    opened = simulator.create_session() if active else None
    session.configure(evs=EVSScorer(window_seconds=1.0), lazarus=simulator)
    entrain(session)
    event = advance(session, {**packet(), "coherence": 0.8}, "entraining")
    summary = session.abort()
    assert simulator.session is None
    if opened is None:
        assert "lazarus" not in event
        assert "lazarus" not in summary["insights"]
    else:
        assert event["lazarus"]["phi"] == round(opened.phi, 4)
        result = summary["insights"]["lazarus"]
        assert result["session_id"] == opened.session_id
        assert result["final_phi"] == event["lazarus"]["phi"]


def test_visual_parameters_use_the_score_or_the_unscored_defaults() -> None:
    """A tick without EEG cannot repeat the previous packet's coherence."""
    visual = SacredGeometryVisualizer()
    session = SessionOrchestrator()
    session.configure(evs=EVSScorer(window_seconds=1.0), vibrana=visual)
    entrain(session)
    measured = advance(session, packet(), "entraining")
    snapshot = measured["evs_snapshot"]
    assert measured["vibrana"] == visual.sync_with_entrainment(
        snapshot["target_hz"], measured["evs_score"] / 100
    )
    missing = advance(session, {}, "entraining")
    assert "evs_score" not in missing
    assert missing["vibrana"] == visual.sync_with_entrainment(10.0, 0.0)
    assert missing["vibrana"] != measured["vibrana"]
    session.abort()


@pytest.mark.parametrize(
    ("values", "mean", "in_range", "action"),
    [
        ([100, 110], 105.0, 100.0, "continue"),
        ([20, 600], 310.0, 0.0, "pause"),
        ([53, 100], 76.5, 50.0, "pause"),
        ([54, 250], 152.0, 0.0, "continue"),
        ([100, 251], 175.5, 50.0, "shift_alpha"),
        ([600], 600.0, 0.0, "shift_alpha"),
    ],
)
def test_glucose_observations_are_packet_local(
    values: list[int], mean: float, in_range: float, action: str
) -> None:
    """Use the actual summary at the action boundaries and prefer the low reading."""
    session = SessionOrchestrator()
    session.configure(evs=EVSScorer(window_seconds=1.0), cgm=CGMReportBuilder())
    entrain(session)
    readings = [{"value_mg_dl": value, "device": "meter"} for value in values]
    event = advance(session, {"cgm_readings": readings}, "entraining")
    assert event["cgm"] == {"mean_glucose": mean, "time_in_range_pct": in_range, "action": action}
    empty_packets: tuple[dict[str, Any], ...] = ({}, {"cgm_readings": None}, {"cgm_readings": []})
    for data in empty_packets:
        assert "cgm" not in advance(session, data, "entraining")
    assert "cgm" not in session.abort()["insights"]


@pytest.mark.parametrize(
    "readings",
    [
        pytest.param({"value_mg_dl": 100}, id="not-a-list"),
        pytest.param([100], id="not-an-object"),
        pytest.param([{"glucose": 100}], id="missing-value"),
        pytest.param([{"value_mg_dl": True}], id="boolean"),
        pytest.param([{"value_mg_dl": "100"}], id="text"),
        pytest.param([{"value_mg_dl": 1e200}, {"value_mg_dl": 0}], id="oversized"),
        pytest.param([{"value_mg_dl": 10**400}], id="integer-overflow"),
        pytest.param([{"value_mg_dl": float("inf")}], id="infinite"),
        pytest.param([{"value_mg_dl": float("nan")}], id="nan"),
        pytest.param([{"value_mg_dl": 19.99}], id="too-low"),
        pytest.param([{"value_mg_dl": 100}, {"value_mg_dl": 600.01}], id="late-invalid"),
    ],
)
def test_malformed_glucose_is_refused_before_scoring(readings: object) -> None:
    """Refuse the whole tick without advancing the engine or appending telemetry."""
    session = SessionOrchestrator()
    scorer = EVSScorer(window_seconds=1.0)
    session.configure(evs=scorer, cgm=CGMReportBuilder())
    entrain(session)
    before = scorer.samples_added, scorer.snapshot_count, session.telemetry()
    with pytest.raises(CgmReadingRejected, match="20 to 600"):
        session.tick({**packet(), "cgm_readings": readings})
    assert (scorer.samples_added, scorer.snapshot_count, session.telemetry()) == before
    assert "evs_score" in advance(session, packet(), "entraining")
    session.abort()


@pytest.mark.parametrize("incomplete", [True, False])
def test_glucose_lost_while_the_eeg_channel_streams(incomplete: bool) -> None:
    """The caller reuses its glucose buffer while a real EEG iterator is in flight."""
    session = SessionOrchestrator()
    session.configure(evs=EVSScorer(window_seconds=1.0), cgm=CGMReportBuilder())
    entrain(session)
    opened, resume = Event(), Event()

    def samples() -> Iterator[float]:
        """Wait for the producer to release the samples after validation."""
        opened.set()
        assert resume.wait(120)
        yield from packet()["eeg_channels"][0]

    reading: dict[str, Any] = {"value_mg_dl": 100}
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(
            session.tick, {"eeg_channels": [samples()], "cgm_readings": [reading]}
        )
        try:
            assert opened.wait(120)
            if incomplete:
                reading.clear()
            else:
                reading["value_mg_dl"] = None
        finally:
            resume.set()
        result = pending.result(timeout=120)
    assert result is not None and result["state"] == "entraining"
    assert "evs_score" in result
    assert "cgm" not in result
    session.abort()


def test_caller_edits_cannot_rewrite_a_retained_event() -> None:
    """Editing a tick result or a telemetry read cannot alter recorded measurements."""
    session = SessionOrchestrator()
    session.configure(evs=EVSScorer(window_seconds=1.0), cgm=CGMReportBuilder())
    entrain(session)
    data = {**packet(), "cgm_readings": [{"value_mg_dl": 100.0}]}
    event = advance(session, data, "entraining")
    alpha = event["evs_snapshot"]["band_powers"]["alpha"]
    event["state"] = "idle"
    event["cgm"]["action"] = "pause"
    event["evs_snapshot"]["band_powers"]["alpha"] = -1.0
    [saved] = session.telemetry(1)
    assert saved["state"] == "entraining"
    assert saved["cgm"]["action"] == "continue"
    assert saved["evs_snapshot"]["band_powers"]["alpha"] == alpha > 0
    saved["evs_snapshot"]["target_hz"] = 999
    saved["cgm"].clear()
    [again] = session.telemetry(1)
    assert again["evs_snapshot"]["target_hz"] == 10.0
    assert again["cgm"]["action"] == "continue"
    session.end_without_record()
    assert session.telemetry() == []


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("phase", ["baseline", "entraining"])
def test_withdrawal_discards_a_late_packet_and_its_score(phase: str, restart: bool) -> None:
    """A packet completing after withdrawal cannot populate an idle or later session."""
    session = SessionOrchestrator()
    scorer = EVSScorer(window_seconds=1.0)
    session.configure(evs=scorer)
    if phase == "baseline":
        session.start(StartSessionRequest(baseline_duration_s=900))
    else:
        entrain(session)
    sampled, finish = Event(), Event()

    def samples() -> Iterator[float]:
        """Hold the producer open after submitting a full window."""
        yield from packet()["eeg_channels"][0]
        sampled.set()
        assert finish.wait(120)

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(session.tick, {"eeg_channels": [samples()]})
        try:
            assert sampled.wait(120)
            session.end_without_record()
            expected = [adapt(session)] if restart else []
            count = scorer.samples_added
        finally:
            finish.set()
        assert pending.result(timeout=120) is None
    assert session.telemetry() == expected
    status = session.status()
    assert status["state"] == ("adapting" if restart else "idle")
    assert status["evs_avg"] == status["evs_peak"] == 0.0
    assert status["telemetry_count"] == len(expected)
    assert scorer.samples_added == count
    session.end_without_record()


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("phase", ["baseline", "adapting", "entraining"])
def test_late_samples_do_not_reach_a_reset_scorer(phase: str, restart: bool) -> None:
    """A channel spanning withdrawal cannot fill a later window, even in the same phase."""
    session = SessionOrchestrator()
    scorer = EVSScorer(window_seconds=1.0)
    session.configure(evs=scorer)

    def begin() -> None:
        """Start in the phase in which the delayed data will be delivered."""
        if phase == "baseline":
            session.start(StartSessionRequest(baseline_duration_s=900))
        elif phase == "adapting":
            adapt(session)
        else:
            entrain(session)

    begin()
    ready, resume = Event(), Event()

    def channel() -> Iterator[float]:
        """Deliver the remainder of the window after the session boundary."""
        yield 1.0
        ready.set()
        assert resume.wait(120)
        yield from packet()["eeg_channels"][0]

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(session.tick, {"eeg_channels": [channel()]})
        try:
            assert ready.wait(120)
            session.end_without_record()
            if restart:
                begin()
            before = scorer.samples_added, scorer.snapshot_count, session.telemetry()
        finally:
            resume.set()
        assert pending.result(timeout=120) is None
    assert (scorer.samples_added, scorer.snapshot_count, session.telemetry()) == before
    assert session.state.value == (phase if restart else "idle")
    session.end_without_record()
