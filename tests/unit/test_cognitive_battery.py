# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cognitive Battery

from __future__ import annotations

from typing import Any

from fluctara.clinical.cognitive_battery import CognitiveBattery, TestType


def _battery() -> Any:
    return CognitiveBattery()


def test_face_name_perfect() -> None:
    r = _battery().score_face_name("u1", 8, 8)
    assert r.normalized_score == 100.0
    assert r.interpretation == "excellent"


def test_face_name_half() -> None:
    r = _battery().score_face_name("u1", 4, 8)
    assert r.normalized_score == 50.0


def test_digit_span_forward() -> None:
    r = _battery().score_digit_span("u1", 7, "forward")
    assert r.test_type == TestType.DIGIT_SPAN_FORWARD
    assert r.interpretation == "excellent"


def test_digit_span_backward() -> None:
    r = _battery().score_digit_span("u1", 4, "backward")
    assert r.test_type == TestType.DIGIT_SPAN_BACKWARD
    assert r.interpretation == "average"


def test_n_back_uses_real_non_target_count_from_total() -> None:
    # 20 targets, 5 false alarms; 50 total trials → 30 real non-target trials.
    # The supplied total gives a lower false-alarm rate (5/30) than the
    # balanced-design fallback (5/20), so a higher d-prime.
    battery = _battery()
    with_total = battery.score_n_back("u1", 18, 2, 5, n_level=2, total_trials=50)
    balanced = battery.score_n_back("u1", 18, 2, 5, n_level=2)
    assert with_total.test_type == TestType.N_BACK
    assert with_total.raw_score > balanced.raw_score
    # d' is the probit sensitivity Φ⁻¹(hit) − Φ⁻¹(fa): balanced 1.96, fabricated
    # denominator (fa+targets=25) 2.12, real total 2.25 — the real total beats
    # the fabricated denominator that would sit between the two.
    assert with_total.raw_score > 2.2


def test_trail_making_a_fast() -> None:
    r = _battery().score_trail_making("u1", 20.0, 0, "A")
    assert r.normalized_score > 60.0


def test_trail_making_b_with_errors() -> None:
    r = _battery().score_trail_making("u1", 80.0, 2, "B")
    assert r.raw_score == 90.0


def test_verbal_fluency_good() -> None:
    r = _battery().score_verbal_fluency("u1", 18, 60.0)
    assert r.interpretation == "good"


def test_verbal_fluency_low() -> None:
    r = _battery().score_verbal_fluency("u1", 5, 60.0)
    assert r.interpretation == "below average"


def test_baseline_tracking() -> None:
    bat = _battery()
    r1 = bat.score_face_name("u1", 5, 8)
    assert r1.baseline_score is None
    r2 = bat.score_face_name("u1", 7, 8)
    assert r2.baseline_score == r1.normalized_score
    assert r2.change_pct is not None
    assert r2.change_pct > 0


def test_get_results() -> None:
    bat = _battery()
    bat.score_face_name("u1", 6, 8)
    bat.score_digit_span("u1", 6, "forward")
    assert len(bat.get_results("u1")) == 2
    assert len(bat.get_results("u2")) == 0


class TestStroop:
    def test_normal_performance(self) -> None:
        bat = _battery()
        r = bat.score_stroop("u1", congruent_time_s=20.0, incongruent_time_s=30.0)
        assert r.test_type == TestType.STROOP
        # 10s interference < 12s mean → above average
        assert r.normalized_score > 50.0
        assert "excellent" in r.interpretation or "good" in r.interpretation

    def test_high_interference(self) -> None:
        bat = _battery()
        r = bat.score_stroop("u1", congruent_time_s=20.0, incongruent_time_s=45.0)
        # 25s interference, well above 12s mean
        assert r.normalized_score < 50.0

    def test_errors_reduce_score(self) -> None:
        bat = _battery()
        r1 = bat.score_stroop("u1", 20.0, 30.0, errors=0)
        r2 = bat.score_stroop("u2", 20.0, 30.0, errors=5)
        assert r2.normalized_score < r1.normalized_score


class TestNBack:
    def test_good_performance(self) -> None:
        bat = _battery()
        r = bat.score_n_back("u1", hits=18, misses=2, false_alarms=1, n_level=2)
        assert r.test_type == TestType.N_BACK
        assert r.normalized_score > 50.0
        assert "2-back" in r.interpretation

    def test_chance_performance(self) -> None:
        bat = _battery()
        r = bat.score_n_back("u1", hits=10, misses=10, false_alarms=10)
        assert r.normalized_score < 50.0

    def test_raw_is_d_prime(self) -> None:
        bat = _battery()
        r = bat.score_n_back("u1", hits=20, misses=0, false_alarms=0)
        assert r.raw_score > 3.0  # d' should be high


class TestClockDrawing:
    def test_perfect_score(self) -> None:
        bat = _battery()
        r = bat.score_clock_drawing("u1", True, True, True, True, True, True)
        assert r.test_type == TestType.CLOCK_DRAWING
        assert r.raw_score == 6.0
        assert r.normalized_score == 100.0
        assert r.interpretation == "normal"

    def test_impaired(self) -> None:
        bat = _battery()
        r = bat.score_clock_drawing("u1", True, True, False, False, True, False)
        assert r.raw_score == 3.0
        assert "mild impairment" in r.interpretation


class TestADASCog:
    def test_normal_cognition(self) -> None:
        bat = _battery()
        r = bat.score_adas_cog("u1", 1, 0, 0, 1, 0, 0, 1)
        assert r.test_type == TestType.ADAS_COG
        assert r.raw_score == 3.0
        assert "normal" in r.interpretation

    def test_severe(self) -> None:
        bat = _battery()
        r = bat.score_adas_cog("u1", 10, 8, 5, 7, 6, 8, 10)
        assert r.raw_score == 54.0
        assert "severe" in r.interpretation

    def test_inverted_normalization(self) -> None:
        bat = _battery()
        r = bat.score_adas_cog("u1", 0, 0, 0, 0, 0, 0, 0)
        assert r.normalized_score == 100.0


class TestCDRSB:
    def test_no_impairment(self) -> None:
        bat = _battery()
        r = bat.score_cdr_sb("u1", 0, 0, 0, 0, 0, 0)
        assert r.raw_score == 0.0
        assert r.interpretation == "no impairment"

    def test_mild(self) -> None:
        bat = _battery()
        r = bat.score_cdr_sb("u1", 1.0, 1.0, 1.0, 1.0, 1.0, 0.5)
        assert r.raw_score == 5.5
        assert "mild" in r.interpretation
