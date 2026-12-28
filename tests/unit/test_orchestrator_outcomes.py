# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session persistence and measured insights
"""Check stored sessions, outcomes and summaries across completion, abort and withdrawal."""

from __future__ import annotations

import sys
import time
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path

import pytest

from fluctara.atlas.body_atlas import BodyAtlas
from fluctara.biometrics.processing import BiometricsAnalyzer
from fluctara.clinical.outcomes import OutcomeTracker
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.coherencehealing.simulator import CoherenceHealingSimulator
from fluctara.db.sessions import SessionStore
from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.entrainment.runner import ProtocolRunner
from fluctara.evs.scorer import EVSScorer
from fluctara.intelligence.recommender import ProtocolRecommender
from fluctara.predictive.health import PredictiveHealth
from fluctara.sacredgeometry.visualizer import SacredGeometryVisualizer
from fluctara.sessions.models import SessionState, StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator
from fluctara.sleep.suite import SleepSuite
from fluctara.spaceweather.observation import SpaceWeatherObservation
from fluctara.spaceweather.provider import SpaceWeatherProvider
from fluctara.temporal import TemporalAnalyzer
from fluctara.voiceai.suite import VoiceAI
from tests.device_python import device_path_without_engine, run_device_python
from tests.unit._session_signals import (
    PHASE_S,
    adapt,
    advance,
    complete,
    cool,
    entrain,
    packet,
    run,
)


def test_finalize_persists_to_session_store(tmp_path: Path) -> None:
    """Exactly one record survives reopening the store after completion."""
    path = tmp_path / "sessions.sqlite"
    session = SessionOrchestrator()
    with closing(SessionStore(path)) as store:
        session.configure(session_store=store, evs=EVSScorer(window_seconds=1.0))
        entrain(session, target_duration_s=PHASE_S, cooldown_s=PHASE_S)
        cool(session)
        assert store.list_recent() == []
        summary = complete(session)
        assert summary["protocol_id"] == "instant_calm"
        assert summary["telemetry_count"] == 3
        assert summary["aborted"] is False
        assert session.tick(packet()) is None
    with closing(SessionStore(path)) as reopened:
        [record] = reopened.list_recent()
        assert record.protocol_id == summary["protocol_id"]
        assert record.state == {"telemetry_count": 3, "aborted": False}


def test_session_store_distinguishes_abort_from_withdrawal(tmp_path: Path) -> None:
    """An abort after selection writes to both stores, a withdrawal writes to neither."""
    path = tmp_path / "sessions.sqlite"
    outcomes = tmp_path / "outcomes.sqlite"
    session = SessionOrchestrator()
    with closing(SessionStore(path)) as store, closing(OutcomeTracker(outcomes)) as tracker:
        session.configure(session_store=store, outcome_tracker=tracker)
        session.start(StartSessionRequest(baseline_duration_s=900))
        assert session.abort()["aborted"] is True
        assert store.list_recent() == []
        assert tracker.list_recent() == []

        adapt(session)
        session.end_without_record()
        assert session.telemetry() == []
        assert store.list_recent() == []
        assert tracker.list_recent() == []
        assert session.state == SessionState.IDLE

        adapt(session)
        assert session.abort()["aborted"] is True
        assert session.state == SessionState.IDLE

    with closing(SessionStore(path)) as reopened, closing(OutcomeTracker(outcomes)) as history:
        [record] = reopened.list_recent()
        [outcome] = history.list_recent()
        assert record.protocol_id == outcome.protocol_id == "instant_calm"
        assert record.state == {"telemetry_count": 1, "aborted": True}
        assert outcome.evs_grade == "F"
        assert outcome.evs_avg == outcome.evs_peak == 0.0


def test_session_without_the_native_engine_leaves_no_record(tmp_path: Path) -> None:
    """A Python-only installation cannot select the protocol and keeps its store empty."""
    run_device_python(
        __file__, str(tmp_path / "sessions.sqlite"), pythonpath=device_path_without_engine(tmp_path)
    )


def _check_without_engine(path: Path) -> None:
    """Use the interpreter's actual import path and a fresh recording store."""
    assert find_spec("fluctara_engine") is None
    session = SessionOrchestrator()
    with closing(SessionStore(path)) as store:
        session.configure(session_store=store)
        session.start(StartSessionRequest(baseline_duration_s=900))
        advance(session, {}, "baseline")
        session.end_without_record()
        assert not session.telemetry()
        session.start(StartSessionRequest(baseline_duration_s=PHASE_S))
        time.sleep(PHASE_S)
        with pytest.raises(RuntimeError, match="ProtocolRunner requires the Rust engine"):
            session.tick(packet())
        session.end_without_record()
        assert not store.list_recent()


def test_finalize_merges_internal_and_recommender_insights() -> None:
    """Exercise every configured subsystem together and retain both sources of insights."""
    session = SessionOrchestrator()
    temporal = TemporalAnalyzer()
    healing = CoherenceHealingSimulator()
    opened = healing.create_session()
    loop = ClosedLoopCoordinator()
    devices = DeviceOrchestrator()
    recommender = ProtocolRecommender()
    with (
        closing(SessionStore()) as store,
        closing(OutcomeTracker()) as tracker,
    ):
        components = {
            "evs": EVSScorer(window_seconds=1.0),
            "bio": BiometricsAnalyzer(),
            "entrainment": ProtocolRunner(),
            "coordinator": loop,
            "recommender": recommender,
            "device_manager": devices,
            "session_store": store,
            "outcome_tracker": tracker,
            "lazarus": healing,
            "vibrana": SacredGeometryVisualizer(),
            "atlas": BodyAtlas(),
            "temporal": temporal,
            "voiceai": VoiceAI(),
            "spaceweather": SpaceWeatherProvider(
                recording=SpaceWeatherObservation.unavailable("No local measurement")
            ),
            "cgm": CGMReportBuilder(),
        }
        # Include the two retained configuration slots with no effect on the output.
        for name in components:
            assert getattr(session, f"_{name}") is None
        session.configure(**components)
        for name, component in components.items():
            assert getattr(session, f"_{name}") is component
        assert session.coordinator is loop
        try:
            summary = run(session)
            assert not devices.status()["connections"] and not loop.is_running
            [outcome] = tracker.list_recent()
            [stored] = store.list_recent()
            assert outcome.protocol_id == stored.protocol_id == summary["protocol_id"]
            assert summary["recommendations"] == recommender.recommend([outcome])
            assert summary["recommendations"]
            insights = summary["insights"]
            for key, value in recommender.session_insights(outcome).items():
                assert insights[key] == value
            assert "strengths" in insights
            assert insights["evs_trend"] == temporal.detect_trend("evs_score")
            assert temporal.buffer_size("evs_score") == 2
            assert insights["lazarus"]["session_id"] == opened.session_id
            assert healing.session is None
            assert "spaceweather" not in insights
            assert "chakra_activations" not in insights
            assert "cgm" not in insights
        finally:
            session.end_without_record()


def test_finalize_temporal_evs_trend() -> None:
    """The analyser receives each packet score once and has enough data for a slope."""
    session = SessionOrchestrator()
    temporal = TemporalAnalyzer()
    session.configure(evs=EVSScorer(window_seconds=1.0), temporal=temporal)
    first = entrain(session)
    scores = [first["evs_score"]]
    for frequency in (10, 10, 10, 8, 7, 6, 5, 4, 4, 4, 4):
        event = advance(session, packet(frequency), "entraining")
        scores.append(event["evs_score"])
    summary = session.abort()
    samples, timestamps = temporal.tail("evs_score", 100)
    assert samples == scores
    assert timestamps == list(range(len(scores)))
    trend = summary["insights"]["evs_trend"]
    assert trend == temporal.detect_trend("evs_score")
    assert trend["slope"] < 0


@pytest.mark.parametrize("configured", [False, True])
def test_finalize_makes_no_circadian_or_forecast_claim(configured: bool) -> None:
    """The session does not consume the sleep and predictive services as result sources."""
    session = SessionOrchestrator()
    session.configure(evs=EVSScorer(window_seconds=1.0), cgm=CGMReportBuilder(), atlas=BodyAtlas())
    if configured:
        session.configure(sleep=SleepSuite(), predictive=PredictiveHealth())
    summary = run(session)
    assert summary["insights"] == {}
    assert summary["recommendations"] == []


if __name__ == "__main__":
    _check_without_engine(Path(sys.argv[1]))
