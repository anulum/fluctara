# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cognitive Battery

from __future__ import annotations

from fluctara.clinical.cognitive_battery import CognitiveBattery, TestType


def _battery():
    return CognitiveBattery()


def test_face_name_perfect():
    r = _battery().score_face_name("u1", 8, 8)
    assert r.normalized_score == 100.0
    assert r.interpretation == "excellent"


def test_face_name_half():
    r = _battery().score_face_name("u1", 4, 8)
    assert r.normalized_score == 50.0


def test_digit_span_forward():
    r = _battery().score_digit_span("u1", 7, "forward")
    assert r.test_type == TestType.DIGIT_SPAN_FORWARD
    assert r.interpretation == "excellent"


def test_digit_span_backward():
    r = _battery().score_digit_span("u1", 4, "backward")
    assert r.test_type == TestType.DIGIT_SPAN_BACKWARD
    assert r.interpretation == "average"


def test_n_back_uses_real_non_target_count_from_total():
    # 20 targets, 5 false alarms; 50 total trials → 30 real non-target trials.
    # The supplied total gives a lower false-alarm rate (5/30) than the
    # balanced-design fallback (5/20), so a higher d-prime.
    battery = _battery()
    with_total = battery.score_n_back("u1", 18, 2, 5, n_level=2, total_trials=50)
    balanced = battery.score_n_back("u1", 18, 2, 5, n_level=2)
    assert with_total.test_type == TestType.N_BACK
    assert with_total.raw_score > balanced.raw_score
    # The old fabricated denominator (false_alarms + targets = 25) sat between
    # the two; the real total must beat it.
    assert with_total.raw_score > 3.5


def test_trail_making_a_fast():
    r = _battery().score_trail_making("u1", 20.0, 0, "A")
    assert r.normalized_score > 60.0


def test_trail_making_b_with_errors():
    r = _battery().score_trail_making("u1", 80.0, 2, "B")
    assert r.raw_score == 90.0


def test_verbal_fluency_good():
    r = _battery().score_verbal_fluency("u1", 18, 60.0)
    assert r.interpretation == "good"


def test_verbal_fluency_low():
    r = _battery().score_verbal_fluency("u1", 5, 60.0)
    assert r.interpretation == "below average"


def test_baseline_tracking():
    bat = _battery()
    r1 = bat.score_face_name("u1", 5, 8)
    assert r1.baseline_score is None
    r2 = bat.score_face_name("u1", 7, 8)
    assert r2.baseline_score == r1.normalized_score
    assert r2.change_pct is not None
    assert r2.change_pct > 0


def test_get_results():
    bat = _battery()
    bat.score_face_name("u1", 6, 8)
    bat.score_digit_span("u1", 6, "forward")
    assert len(bat.get_results("u1")) == 2
    assert len(bat.get_results("u2")) == 0
