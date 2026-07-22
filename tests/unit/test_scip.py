# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Scip
"""Tests for the self-consistent individualised protocol engine.

Covers default recommendation by intent, history-driven weighted scoring with
the availability filter and the all-filtered-out fallback to the available
default, the learning curve, sensitivity scoring, exploration/exploitation in
the next-protocol suggestion with its instant-calm fallback, the empty profile,
optimal duration, and the no-history profile-update guard.
"""

from __future__ import annotations

from typing import Any

from fluctara.personalization.scip import SCIPRecommender, SessionOutcome


def _engine() -> Any:
    return SCIPRecommender()


def test_default_recommendation_no_history() -> None:
    rec = _engine().recommend("u1", "focus")
    assert rec.protocol_id == "deep_focus"
    assert rec.confidence == 0.0


def test_record_and_recommend() -> None:
    eng = _engine()
    eng.record_outcome("u1", SessionOutcome("s1", "deep_focus", 75.0, 90.0, 30.0))
    eng.record_outcome("u1", SessionOutcome("s2", "instant_calm", 60.0, 70.0, 20.0))
    rec = eng.recommend("u1")
    assert rec.protocol_id == "deep_focus"
    assert rec.predicted_evs > 60.0


def test_profile_updates() -> None:
    eng = _engine()
    eng.record_outcome("u1", SessionOutcome("s1", "p1", 70.0, 80.0, 30.0))
    eng.record_outcome("u1", SessionOutcome("s2", "p1", 80.0, 90.0, 30.0))
    profile = eng.get_profile("u1")
    assert profile.sessions_analyzed == 2
    assert profile.avg_evs == 75.0
    assert profile.best_protocol == "p1"


def test_learning_curve() -> None:
    eng = _engine()
    for i in range(5):
        eng.record_outcome("u1", SessionOutcome(f"s{i}", "p1", 50.0 + i * 5, 70.0, 30.0))
    curve = eng.get_learning_curve("u1")
    assert len(curve) == 5
    assert curve[0]["evs_avg"] == 50.0
    assert curve[4]["running_avg"] > curve[0]["running_avg"]


def test_sensitivity_score() -> None:
    eng = _engine()
    eng.record_outcome("u1", SessionOutcome("s1", "p1", 30.0, 50.0, 30.0))
    eng.record_outcome("u1", SessionOutcome("s2", "p1", 90.0, 95.0, 30.0))
    eng.record_outcome("u1", SessionOutcome("s3", "p1", 30.0, 50.0, 30.0))
    profile = eng.get_profile("u1")
    assert profile.sensitivity_score > 0.0


def test_suggest_explores_first() -> None:
    eng = _engine()
    eng.record_outcome("u1", SessionOutcome("s1", "instant_calm", 70.0, 80.0, 30.0))
    suggestion = eng.suggest_next_protocol("u1")
    assert suggestion != "instant_calm"


def test_suggest_exploits_after_enough_sessions() -> None:
    eng = _engine()
    for i in range(12):
        eng.record_outcome("u1", SessionOutcome(f"s{i}", "deep_focus", 85.0, 90.0, 30.0))
    suggestion = eng.suggest_next_protocol("u1")
    assert suggestion == "deep_focus"


def test_protocol_filter() -> None:
    eng = _engine()
    eng.record_outcome("u1", SessionOutcome("s1", "p1", 90.0, 95.0, 30.0))
    eng.record_outcome("u1", SessionOutcome("s2", "p2", 70.0, 80.0, 30.0))
    rec = eng.recommend("u1", available_protocols=["p2", "p3"])
    assert rec.protocol_id == "p2"


def test_empty_profile() -> None:
    profile = _engine().get_profile("new_user")
    assert profile.sessions_analyzed == 0
    assert profile.best_protocol is None


def test_optimal_duration() -> None:
    eng = _engine()
    eng.record_outcome("u1", SessionOutcome("s1", "p1", 80.0, 90.0, 45.0))
    eng.record_outcome("u1", SessionOutcome("s2", "p1", 75.0, 85.0, 30.0))
    profile = eng.get_profile("u1")
    assert profile.optimal_duration_min > 0


def test_recommend_all_filtered_out_uses_available_default() -> None:
    # History exists but the only available protocol matches nothing recorded,
    # so scoring is empty and the default for the intent — itself unavailable —
    # falls back to the first available protocol.
    eng = _engine()
    eng.record_outcome("u1", SessionOutcome("s1", "p1", 80.0, 90.0, 30.0))
    rec = eng.recommend("u1", "relaxation", available_protocols=["other_only"])
    assert rec.protocol_id == "other_only"
    assert rec.confidence == 0.0


def test_suggest_falls_back_to_instant_calm() -> None:
    eng = _engine()
    all_protocols = [
        "deep_sleep",
        "deep_focus",
        "zen_meditation",
        "instant_calm",
        "morning_energy",
        "creative_flow",
    ]
    # Everything explored and no recorded best protocol → instant_calm default.
    assert eng.suggest_next_protocol("u1", explored_protocols=all_protocols) == "instant_calm"


def test_update_profile_without_history_is_noop() -> None:
    eng = _engine()
    eng._update_profile("ghost")
    assert eng.get_profile("ghost").sessions_analyzed == 0
