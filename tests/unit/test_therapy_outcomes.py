# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy questionnaire scores and progress
"""Exercise therapy questionnaire scores and progress through the public interface."""

from __future__ import annotations

import pytest

from fluctara.therapy.suite import (
    OutcomeScorer,
)

# --- OutcomeScorer ---


def test_outcome_get_assessment_phq9() -> None:
    """The PHQ-9 definition carries its items, range and bands."""
    os_sys = OutcomeScorer()
    assessment = os_sys.get_assessment("phq9")
    assert assessment["name"] == "PHQ-9"
    assert assessment["max"] == 27
    assert len(assessment["items"]) == 9
    assert assessment["bands"][3] == {
        "id": "moderately_severe",
        "label": "Moderately severe",
        "min": 15,
        "max": 19,
    }


def test_outcome_get_assessment_invalid_raises() -> None:
    """An unknown questionnaire raises KeyError."""
    os_sys = OutcomeScorer()
    with pytest.raises(KeyError):
        os_sys.get_assessment("nonexistent")


def test_outcome_score_assessment_severity_levels() -> None:
    """PHQ-9 totals fall in the published bands."""
    os_sys = OutcomeScorer()
    result = os_sys.score_assessment("phq9", [0, 0, 0, 1, 0, 0, 0, 0, 0], "u1")
    assert (result["score"], result["band"], result["severity"]) == (1, "minimal", "Minimal")

    result = os_sys.score_assessment("phq9", [2, 2, 2, 2, 2, 0, 0, 0, 0], "u1")
    assert (result["score"], result["severity"]) == (10, "Moderate")

    result = os_sys.score_assessment("phq9", [3, 3, 3, 3, 3, 0, 0, 0, 0], "u1")
    assert (result["score"], result["band"]) == (15, "moderately_severe")
    assert result["safety_flags"] == []
    assert "crisis_support" not in result


def test_outcome_score_assessment_invalid_measure_raises() -> None:
    """Scoring an unknown questionnaire raises KeyError."""
    os_sys = OutcomeScorer()
    with pytest.raises(KeyError):
        os_sys.score_assessment("bogus", [1, 2], "u1")


def test_outcome_progress_insufficient_data() -> None:
    """Fewer than two results give no trend."""
    os_sys = OutcomeScorer()
    progress = os_sys.get_progress("u1", "phq9")
    assert progress["trend"] == "insufficient_data"


def test_outcome_progress_improving() -> None:
    """A falling PHQ-9 total is improving."""
    os_sys = OutcomeScorer()
    # PHQ-9: lower is better, so declining total = improving
    os_sys.score_assessment("phq9", [3, 3, 3, 3, 3, 3, 3, 3, 3], "u1")  # 27
    os_sys.score_assessment("phq9", [1, 1, 1, 1, 1, 1, 1, 1, 1], "u1")  # 9
    progress = os_sys.get_progress("u1", "phq9")
    assert progress["trend"] == "improving"
    assert progress["delta"] == -18


def test_outcome_progress_declining() -> None:
    """A rising PHQ-9 total is declining."""
    os_sys = OutcomeScorer()
    # PHQ-9: lower is better, so rising total = declining
    os_sys.score_assessment("phq9", [0, 0, 0, 0, 0, 0, 0, 0, 0], "u1")  # 0
    os_sys.score_assessment("phq9", [3, 3, 3, 3, 3, 3, 3, 3, 3], "u1")  # 27
    progress = os_sys.get_progress("u1", "phq9")
    assert progress["trend"] == "declining"
    assert progress["delta"] == 27


def test_outcome_progress_wemwbs_higher_is_better() -> None:
    """Stored WEMWBS results trend upwards as improving when rescored."""
    os_sys = OutcomeScorer()
    # WEMWBS can no longer be scored (no licence); results stored before are still read,
    # rescored with higher totals meaning better wellbeing, and invalid ones are left out.
    records = [
        {"measure_id": "wemwbs", "responses": [1] * 14, "date": "2026-09-01T00:00:00+00:00"},
        {"measure_id": "wemwbs", "responses": [0] * 14, "date": "2026-09-02T00:00:00+00:00"},
        {"measure_id": "wemwbs", "responses": [4] * 14, "date": "2026-09-03T00:00:00+00:00"},
    ]
    os_sys._store("outcome", "u1", {"records": records}, user_id="u1")
    progress = os_sys.get_progress("u1", "wemwbs")
    assert progress["trend"] == "improving"
    assert progress["delta"] == 42
    assert progress["excluded_records"] == 1
    assert [e["band"] for e in progress["entries"]] == [None, None]
