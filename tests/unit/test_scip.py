# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Scip

from __future__ import annotations

from fluctara.personalization.scip import SCIPEngine, SessionOutcome


def _engine():
    return SCIPEngine()


def test_default_recommendation_no_history():
    rec = _engine().recommend("u1", "focus")
    assert rec.protocol_id == "deep_focus"
    assert rec.confidence == 0.0


def test_record_and_recommend():
    eng = _engine()
    eng.record_outcome("u1", SessionOutcome("s1", "deep_focus", 75.0, 90.0, 30.0))
    eng.record_outcome("u1", SessionOutcome("s2", "instant_calm", 60.0, 70.0, 20.0))
    rec = eng.recommend("u1")
    assert rec.protocol_id == "deep_focus"
    assert rec.predicted_evs > 60.0


def test_profile_updates():
    eng = _engine()
    eng.record_outcome("u1", SessionOutcome("s1", "p1", 70.0, 80.0, 30.0))
    eng.record_outcome("u1", SessionOutcome("s2", "p1", 80.0, 90.0, 30.0))
    profile = eng.get_profile("u1")
    assert profile.sessions_analyzed == 2
    assert profile.avg_evs == 75.0
    assert profile.best_protocol == "p1"


def test_learning_curve():
    eng = _engine()
    for i in range(5):
        eng.record_outcome("u1", SessionOutcome(f"s{i}", "p1", 50.0 + i * 5, 70.0, 30.0))
    curve = eng.get_learning_curve("u1")
    assert len(curve) == 5
    assert curve[0]["evs_avg"] == 50.0
    assert curve[4]["running_avg"] > curve[0]["running_avg"]


def test_sensitivity_score():
    eng = _engine()
    eng.record_outcome("u1", SessionOutcome("s1", "p1", 30.0, 50.0, 30.0))
    eng.record_outcome("u1", SessionOutcome("s2", "p1", 90.0, 95.0, 30.0))
    eng.record_outcome("u1", SessionOutcome("s3", "p1", 30.0, 50.0, 30.0))
    profile = eng.get_profile("u1")
    assert profile.sensitivity_score > 0.0


def test_suggest_explores_first():
    eng = _engine()
    eng.record_outcome("u1", SessionOutcome("s1", "instant_calm", 70.0, 80.0, 30.0))
    suggestion = eng.suggest_next_protocol("u1")
    assert suggestion != "instant_calm"


def test_suggest_exploits_after_enough_sessions():
    eng = _engine()
    for i in range(12):
        eng.record_outcome("u1", SessionOutcome(f"s{i}", "deep_focus", 85.0, 90.0, 30.0))
    suggestion = eng.suggest_next_protocol("u1")
    assert suggestion == "deep_focus"


def test_protocol_filter():
    eng = _engine()
    eng.record_outcome("u1", SessionOutcome("s1", "p1", 90.0, 95.0, 30.0))
    eng.record_outcome("u1", SessionOutcome("s2", "p2", 70.0, 80.0, 30.0))
    rec = eng.recommend("u1", available_protocols=["p2", "p3"])
    assert rec.protocol_id == "p2"


def test_empty_profile():
    profile = _engine().get_profile("new_user")
    assert profile.sessions_analyzed == 0
    assert profile.best_protocol is None


def test_optimal_duration():
    eng = _engine()
    eng.record_outcome("u1", SessionOutcome("s1", "p1", 80.0, 90.0, 45.0))
    eng.record_outcome("u1", SessionOutcome("s2", "p1", 75.0, 85.0, 30.0))
    profile = eng.get_profile("u1")
    assert profile.optimal_duration_min > 0
