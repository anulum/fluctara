# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session results from the compiled EVS scorer
"""Check the session, stored outcome and visual response against the scorer's own readings."""

from __future__ import annotations

import math
import time
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from fluctara.clinical.outcomes import OutcomeTracker
from fluctara.evs.scorer import EVSScorer
from fluctara.sacredgeometry.visualizer import SacredGeometryVisualizer
from fluctara.sessions.models import SessionGoal, StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator


def _packet(hz: float) -> dict[str, Any]:
    """Supply five seconds of a single tone at the default sample rate."""
    return {"eeg_channels": [[20.0 * math.sin(math.tau * hz * i / 256) for i in range(1280)]]}


def _score(session: SessionOrchestrator, scorer: EVSScorer) -> dict[str, Any]:
    """Measure a 10 Hz baseline and follow the 6 Hz opening phase of deep focus."""
    session.configure(evs=scorer)
    session.start(
        StartSessionRequest(
            goal=SessionGoal.FOCUS,
            baseline_duration_s=0.001,
            target_duration_s=0.001,
            cooldown_s=0.001,
        )
    )
    time.sleep(0.002)
    first = session.tick(_packet(10.0))
    assert first is not None and first["state"] == "adapting"
    scored = session.tick(_packet(6.0))
    assert scored is not None and scored["state"] == "entraining"
    time.sleep(0.002)
    last = session.tick(_packet(6.0))
    assert last is not None and last["state"] == "cooldown"
    return last


@pytest.mark.parametrize("abort", [False, True])
def test_session_carries_the_scorer_result_into_the_outcome(tmp_path: Path, abort: bool) -> None:
    """Both exits retain the grade and scores of every window in the scorer's summary."""
    path = tmp_path / "outcomes.sqlite"
    scorer = EVSScorer(window_seconds=1.0)
    session = SessionOrchestrator()
    with closing(OutcomeTracker(path)) as outcomes:
        session.configure(outcome_tracker=outcomes)
        _score(session, scorer)
        measured = scorer.session_summary(session.status()["elapsed_s"])
        assert measured["total_snapshots"] > 2
        assert measured["verification_grade"] == "A"
        assert 0 < measured["avg_evs_score"] < measured["peak_evs_score"]
        time.sleep(0.002)
        result = session.abort() if abort else session.tick({})
        assert result is not None and result["state"] == "complete"
        assert result["aborted"] is abort
        assert result["evs_grade"] == measured["verification_grade"]
        assert result["evs_avg"] == round(measured["avg_evs_score"], 1)
        assert result["evs_peak"] == round(measured["peak_evs_score"], 1)

    with closing(OutcomeTracker(path)) as reopened:
        [record] = reopened.list_recent()
        assert record.protocol_id == "deep_focus"
        assert record.evs_grade == measured["verification_grade"]
        assert record.evs_avg == measured["avg_evs_score"]
        assert record.evs_peak == measured["peak_evs_score"]


def test_visual_sync_follows_the_scored_frequency() -> None:
    """The visual response follows the scored 6 Hz target even on the last packet."""
    visual = SacredGeometryVisualizer()
    session = SessionOrchestrator()
    session.configure(vibrana=visual)
    try:
        event = _score(session, EVSScorer(window_seconds=1.0))
        snapshot = event["evs_snapshot"]
        assert snapshot["target_hz"] == 6.0
        assert event["vibrana"] == visual.sync_with_entrainment(
            snapshot["target_hz"], snapshot["evs_score"] / 100.0
        )
    finally:
        session.end_without_record()
