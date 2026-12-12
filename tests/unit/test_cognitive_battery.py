# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cognitive Battery

"""Check cognitive scoring, per-account history and baseline comparisons."""

from __future__ import annotations

from fluctara.clinical.cognitive_battery import CognitiveBattery
from fluctara.clinical.cognitive_battery import TestType as AssessmentType


def _battery() -> CognitiveBattery:
    """Start each scoring case with an empty assessment history."""
    return CognitiveBattery()


def test_face_name_perfect() -> None:
    """Recall of every pair earns the maximum percentage and rating."""
    r = _battery().score_face_name("u1", 8, 8)
    assert r.normalized_score == 100.0
    assert r.interpretation == "excellent"


def test_face_name_half() -> None:
    """Four recalled pairs out of eight score fifty percent."""
    r = _battery().score_face_name("u1", 4, 8)
    assert r.normalized_score == 50.0


def test_digit_span_forward() -> None:
    """A forward span of seven reaches the top rating."""
    r = _battery().score_digit_span("u1", 7, "forward")
    assert r.test_type == AssessmentType.DIGIT_SPAN_FORWARD
    assert r.interpretation == "excellent"


def test_digit_span_backward() -> None:
    """A backward span of four uses the backward task thresholds."""
    r = _battery().score_digit_span("u1", 4, "backward")
    assert r.test_type == AssessmentType.DIGIT_SPAN_BACKWARD
    assert r.interpretation == "average"


def test_n_back_uses_real_non_target_count_from_total() -> None:
    # 20 targets, 5 false alarms; 50 total trials → 30 real non-target trials.
    # The supplied total gives a lower false-alarm rate (5/30) than the
    # balanced-design fallback (5/20), so a higher d-prime.
    """Count all non-target trials when computing the false-alarm rate."""
    battery = _battery()
    with_total = battery.score_n_back("u1", 18, 2, 5, n_level=2, total_trials=50)
    balanced = battery.score_n_back("u1", 18, 2, 5, n_level=2)
    assert with_total.test_type == AssessmentType.N_BACK
    assert with_total.raw_score > balanced.raw_score
    # d' is the probit sensitivity Φ⁻¹(hit) − Φ⁻¹(fa): balanced 1.96, fabricated
    # denominator (fa+targets=25) 2.12, real total 2.25 — the real total beats
    # the fabricated denominator that would sit between the two.
    assert with_total.raw_score > 2.2


def test_trail_making_a_fast() -> None:
    """A twenty-second completion beats the task A reference mean."""
    r = _battery().score_trail_making("u1", 20.0, 0, "A")
    assert r.normalized_score > 60.0


def test_trail_making_b_with_errors() -> None:
    """Two errors add ten seconds to the recorded time for task B."""
    r = _battery().score_trail_making("u1", 80.0, 2, "B")
    assert r.raw_score == 90.0


def test_verbal_fluency_good() -> None:
    """Eighteen words in one minute qualify for the good rating."""
    r = _battery().score_verbal_fluency("u1", 18, 60.0)
    assert r.interpretation == "good"


def test_verbal_fluency_low() -> None:
    """Five words in one minute fall below the average band."""
    r = _battery().score_verbal_fluency("u1", 5, 60.0)
    assert r.interpretation == "below average"


def test_baseline_tracking() -> None:
    """Compare improved recall against the first recorded percentage."""
    bat = _battery()
    r1 = bat.score_face_name("u1", 5, 8)
    assert r1.baseline_score is None
    r2 = bat.score_face_name("u1", 7, 8)
    assert r2.baseline_score == r1.normalized_score
    assert r2.change_pct is not None
    assert r2.change_pct > 0


def test_get_results() -> None:
    """Keep assessments in submission order across tasks for one account."""
    bat = _battery()
    recall = bat.score_face_name("u1", 6, 8)
    span = bat.score_digit_span("u1", 6, "forward")
    results = bat.get_results("u1")
    assert results == [recall, span]
    results.clear()
    assert bat.get_results("u1") == [recall, span]
    assert bat.get_results("u2") == []


def test_zero_baseline_stays_first_without_percentage_change() -> None:
    """Keep the original zero score even after subsequent improvements."""
    battery = _battery()
    first = battery.score_face_name("u1", 0)
    battery.score_face_name("u1", 4)
    latest = battery.score_face_name("u1", 8)
    assert battery.get_baseline("u1", AssessmentType.FACE_NAME) == first
    assert latest.baseline_score == 0.0
    assert latest.change_pct is None


def test_erase_user_resets_only_the_selected_accounts_baselines() -> None:
    """Erase every task once and start a fresh history on the next assessment."""
    battery = _battery()
    battery.score_face_name("u1", 4)
    other = battery.score_face_name("u2", 2)
    battery.score_digit_span("u1", 6)

    assert battery.erase_user("u1") == 2
    assert battery.erase_user("u1") == 0
    assert battery.get_results("u1") == []
    assert battery.get_baseline("u1", AssessmentType.FACE_NAME) is None
    assert battery.get_baseline("u1", AssessmentType.DIGIT_SPAN_FORWARD) is None
    assert battery.get_results("u2") == [other]
    assert battery.score_face_name("u2", 4).change_pct == 100.0

    fresh = battery.score_face_name("u1", 6)
    assert fresh.baseline_score is None
    assert fresh.change_pct is None
    assert battery.get_baseline("u1", AssessmentType.FACE_NAME) == fresh


class TestStroop:
    """Check how delay and errors affect the interference score."""

    def test_normal_performance(self) -> None:
        """Ten seconds of interference scores above the midpoint."""
        bat = _battery()
        r = bat.score_stroop("u1", congruent_time_s=20.0, incongruent_time_s=30.0)
        assert r.test_type == AssessmentType.STROOP
        # 10s interference < 12s mean → above average
        assert r.normalized_score > 50.0
        assert "excellent" in r.interpretation or "good" in r.interpretation

    def test_high_interference(self) -> None:
        """A delay of twenty-five seconds scores below the midpoint."""
        bat = _battery()
        r = bat.score_stroop("u1", congruent_time_s=20.0, incongruent_time_s=45.0)
        # 25s interference, well above 12s mean
        assert r.normalized_score < 50.0

    def test_errors_reduce_score(self) -> None:
        """Penalise errors even when response times are unchanged."""
        bat = _battery()
        r1 = bat.score_stroop("u1", 20.0, 30.0, errors=0)
        r2 = bat.score_stroop("u2", 20.0, 30.0, errors=5)
        assert r2.normalized_score < r1.normalized_score


class TestNBack:
    """Check sensitivity to targets and false alarms."""

    def test_good_performance(self) -> None:
        """Report the requested task level alongside the score."""
        bat = _battery()
        r = bat.score_n_back("u1", hits=18, misses=2, false_alarms=1, n_level=2)
        assert r.test_type == AssessmentType.N_BACK
        assert r.normalized_score > 50.0
        assert "2-back" in r.interpretation

    def test_chance_performance(self) -> None:
        """Equal hit and false-alarm rates score below the midpoint."""
        bat = _battery()
        r = bat.score_n_back("u1", hits=10, misses=10, false_alarms=10)
        assert r.normalized_score < 50.0

    def test_raw_is_d_prime(self) -> None:
        """Perfect discrimination yields high sensitivity."""
        bat = _battery()
        r = bat.score_n_back("u1", hits=20, misses=0, false_alarms=0)
        assert r.raw_score > 3.0  # d' should be high


class TestClockDrawing:
    """Check the six scoring criteria and their combined rating."""

    def test_perfect_score(self) -> None:
        """Meeting all six criteria earns the maximum percentage."""
        bat = _battery()
        r = bat.score_clock_drawing("u1", True, True, True, True, True, True)
        assert r.test_type == AssessmentType.CLOCK_DRAWING
        assert r.raw_score == 6.0
        assert r.normalized_score == 100.0
        assert r.interpretation == "normal"

    def test_impaired(self) -> None:
        """Three satisfied criteria map to the mild impairment band."""
        bat = _battery()
        r = bat.score_clock_drawing("u1", True, True, False, False, True, False)
        assert r.raw_score == 3.0
        assert "mild impairment" in r.interpretation


class TestADASCog:
    """Check the sum of item scores and its inverse normalisation."""

    def test_normal_cognition(self) -> None:
        """Three single-point items fall in the normal band."""
        bat = _battery()
        r = bat.score_adas_cog("u1", 1, 0, 0, 1, 0, 0, 1)
        assert r.test_type == AssessmentType.ADAS_COG
        assert r.raw_score == 3.0
        assert "normal" in r.interpretation

    def test_severe(self) -> None:
        """A total of 54 selects the severe band."""
        bat = _battery()
        r = bat.score_adas_cog("u1", 10, 8, 5, 7, 6, 8, 10)
        assert r.raw_score == 54.0
        assert "severe" in r.interpretation

    def test_inverted_normalization(self) -> None:
        """Zero raw points correspond to the highest normalised score."""
        bat = _battery()
        r = bat.score_adas_cog("u1", 0, 0, 0, 0, 0, 0, 0)
        assert r.normalized_score == 100.0


class TestCDRSB:
    """Check severity ratings for whole and fractional box scores."""

    def test_no_impairment(self) -> None:
        """Six zero scores select the no-impairment label."""
        bat = _battery()
        r = bat.score_cdr_sb("u1", 0, 0, 0, 0, 0, 0)
        assert r.raw_score == 0.0
        assert r.interpretation == "no impairment"

    def test_mild(self) -> None:
        """Preserve half points when assigning the severity band."""
        bat = _battery()
        r = bat.score_cdr_sb("u1", 1.0, 1.0, 1.0, 1.0, 1.0, 0.5)
        assert r.raw_score == 5.5
        assert "mild" in r.interpretation
