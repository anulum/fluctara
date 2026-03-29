# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Adaptive Engine

from __future__ import annotations

from fluctara.intelligence.adaptive import (
    AdaptiveProtocolEngine,
    BayesianOptimizer,
    OptimizationGoal,
    SessionRecord,
)


def test_optimizer_random_before_threshold():
    opt = BayesianOptimizer({"x": (0.0, 1.0), "y": (0.0, 1.0)})
    s = opt.suggest()
    assert s.rationale == "exploration (insufficient data)"
    assert 0.0 <= s.params["x"] <= 1.0


def test_optimizer_tracks_best():
    opt = BayesianOptimizer({"x": (0.0, 10.0)})
    opt.add_observation({"x": 3.0}, 0.5)
    opt.add_observation({"x": 7.0}, 0.9)
    best_params, best_score = opt.best
    assert best_score == 0.9
    assert best_params["x"] == 7.0


def test_optimizer_suggest_after_threshold():
    opt = BayesianOptimizer({"x": (0.0, 10.0)})
    for i in range(6):
        opt.add_observation({"x": float(i)}, float(i) / 10.0)
    s = opt.suggest(exploration=0.3)
    assert "UCB" in s.rationale
    assert s.confidence > 0


def test_adaptive_engine_record():
    eng = AdaptiveProtocolEngine(OptimizationGoal.MAXIMIZE_ENTRAINMENT)
    rec = SessionRecord(
        params={
            "beat_hz": 10.0,
            "carrier_hz": 300.0,
            "intensity": 0.7,
            "duration_min": 30.0,
            "noise_ratio": 0.2,
        },
        peak_entrainment=0.85,
        avg_entrainment=0.72,
    )
    eng.record_session(rec)
    assert eng.sessions_analyzed == 1


def test_adaptive_engine_suggest():
    eng = AdaptiveProtocolEngine(OptimizationGoal.MAXIMIZE_COHERENCE)
    for i in range(6):
        rec = SessionRecord(
            params={
                "beat_hz": 5.0 + i,
                "carrier_hz": 250.0 + i * 10,
                "intensity": 0.5 + i * 0.05,
                "duration_min": 20.0 + i,
                "noise_ratio": 0.1 + i * 0.02,
            },
            peak_coherence=0.3 + i * 0.1,
        )
        eng.record_session(rec)
    s = eng.suggest_next()
    assert s.params is not None
    assert "beat_hz" in s.params


def test_goal_scoring_balance():
    eng = AdaptiveProtocolEngine(OptimizationGoal.BALANCE_COMFORT)
    rec = SessionRecord(
        params={
            "beat_hz": 10.0,
            "carrier_hz": 300.0,
            "intensity": 0.7,
            "duration_min": 30.0,
            "noise_ratio": 0.2,
        },
        avg_entrainment=0.8,
        user_comfort=0.9,
    )
    eng.record_session(rec)
    _, score = eng.get_best()
    assert score == 0.8 * 0.5 + 0.9 * 0.5


def test_goal_minimize_time():
    eng = AdaptiveProtocolEngine(OptimizationGoal.MINIMIZE_TIME)
    rec = SessionRecord(
        params={
            "beat_hz": 10.0,
            "carrier_hz": 300.0,
            "intensity": 0.7,
            "duration_min": 10.0,
            "noise_ratio": 0.2,
        },
        avg_entrainment=0.8,
        duration_min=10.0,
    )
    eng.record_session(rec)
    _, score = eng.get_best()
    assert score == (0.8 / 10.0) * 100.0
