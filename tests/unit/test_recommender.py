# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Recommender
"""Tests for the history-based protocol recommender.

Covers the first-session default, progressive and easier protocol selection
on good and poor grade runs, the recently-used filter that suppresses each
protocol family, the HRV-coherence branch and its rising/falling trend gate,
the maintain-progress fallback when no rule fires, every session-insight
strength/improvement/next-step branch, and a recommend/insight timing budget.

The recommender is pure decision logic with no Rust path.
"""

from __future__ import annotations

import time
from typing import Any

from fluctara.clinical.outcomes import SessionOutcome
from fluctara.intelligence.recommender import ProtocolRecommender
from tests.unit._perf_budget import perf_budget


def _outcome(grade: str = "B", protocol: str = "instant_calm", hrv: Any = None) -> Any:
    return SessionOutcome(
        session_id="x",
        protocol_id=protocol,
        duration_s=600.0,
        evs_grade=grade,
        evs_avg=60.0,
        evs_peak=75.0,
        hrv_metrics=hrv,
        timestamp="2026-01-01",
    )


def _make_outcome(
    grade: Any,
    evs_peak: float = 50.0,
    dur: int = 600,
    adaptation_count: int = 0,
    hrv: Any = None,
    protocol_id: str = "p1",
) -> Any:
    return SessionOutcome(
        session_id="sess1",
        protocol_id=protocol_id,
        duration_s=dur,
        evs_grade=grade,
        evs_avg=evs_peak * 0.8,
        evs_peak=evs_peak,
        adaptation_count=adaptation_count,
        hrv_metrics=hrv,
    )


def test_no_history_returns_default() -> None:
    r = ProtocolRecommender()
    recs = r.recommend([])
    assert len(recs) == 1
    assert recs[0]["protocol_id"] == "instant_calm"


def test_good_grades_suggest_progressive() -> None:
    r = ProtocolRecommender()
    outcomes = [_outcome("A") for _ in range(5)]
    recs = r.recommend(outcomes)
    ids = {rec["protocol_id"] for rec in recs}
    assert "deep_focus" in ids or "gamma_boost" in ids


def test_poor_grades_suggest_easier() -> None:
    r = ProtocolRecommender()
    outcomes = [_outcome("F") for _ in range(5)]
    recs = r.recommend(outcomes)
    ids = {rec["protocol_id"] for rec in recs}
    assert "gentle_relax" in ids or "instant_calm" in ids


def test_variety_avoids_recent() -> None:
    r = ProtocolRecommender()
    outcomes = [_outcome("A", protocol="deep_focus") for _ in range(5)]
    recs = r.recommend(outcomes)
    for rec in recs:
        assert rec["protocol_id"] != "deep_focus"


def test_session_insights() -> None:
    r = ProtocolRecommender()
    o = _outcome("A")
    insights = r.session_insights(o)
    assert "strengths" in insights
    assert "improvements" in insights
    assert "next_steps" in insights
    assert any("Strong" in s for s in insights["strengths"])


class TestProtocolRecommender:
    """Grade-driven recommendation rules and insight branches."""

    def test_good_grades_progressive(self) -> None:
        rec = ProtocolRecommender()
        outcomes = [_make_outcome("A") for _ in range(4)]
        recs = rec.recommend(outcomes)
        assert any(r["protocol_id"] == "deep_focus" for r in recs)

    def test_poor_grades_easier(self) -> None:
        rec = ProtocolRecommender()
        outcomes = [_make_outcome("F") for _ in range(4)]
        recs = rec.recommend(outcomes)
        assert any(r["protocol_id"] == "gentle_relax" for r in recs)

    def test_hrv_improving_coherence(self) -> None:
        rec = ProtocolRecommender()
        outcomes = [
            _make_outcome("C", hrv={"rmssd": 60.0}),
            _make_outcome("C", hrv={"rmssd": 50.0}),
        ]
        recs = rec.recommend(outcomes)
        assert any(r["protocol_id"] == "hrv_coherence" for r in recs)

    def test_no_recommendations_default(self) -> None:
        rec = ProtocolRecommender()
        outcomes = [_make_outcome("C")]
        recs = rec.recommend(outcomes)
        assert recs[0]["protocol_id"] == "instant_calm"
        assert recs[0]["reason"] == "Maintain current progress"

    def test_session_insights_high_peak(self) -> None:
        rec = ProtocolRecommender()
        outcome = _make_outcome("A", evs_peak=80.0)
        insights = rec.session_insights(outcome)
        assert any("Peak EVS" in s for s in insights["strengths"])

    def test_session_insights_long_session(self) -> None:
        rec = ProtocolRecommender()
        outcome = _make_outcome("A", dur=1200)
        insights = rec.session_insights(outcome)
        assert any("20+" in s for s in insights["strengths"])

    def test_session_insights_short_session(self) -> None:
        rec = ProtocolRecommender()
        outcome = _make_outcome("D", dur=200)
        insights = rec.session_insights(outcome)
        assert any("5 minutes" in s for s in insights["improvements"])

    def test_session_insights_high_adaptation(self) -> None:
        rec = ProtocolRecommender()
        outcome = _make_outcome("C", adaptation_count=10)
        insights = rec.session_insights(outcome)
        assert any("adaptation" in s.lower() for s in insights["improvements"])

    def test_hrv_not_improving(self) -> None:
        rec = ProtocolRecommender()
        outcomes = [
            _make_outcome("C", hrv={"rmssd": 40.0}),
            _make_outcome("C", hrv={"rmssd": 50.0}),
        ]
        recs = rec.recommend(outcomes)
        assert not any(r["protocol_id"] == "hrv_coherence" for r in recs)


class TestRecentlyUsedFilter:
    """Each protocol family is suppressed when it was used in the last three sessions."""

    def test_easier_skips_recently_used(self) -> None:
        rec = ProtocolRecommender()
        outcomes = [_make_outcome("F", protocol_id="gentle_relax") for _ in range(4)]
        recs = rec.recommend(outcomes)
        assert all(r["protocol_id"] != "gentle_relax" for r in recs)
        assert any(r["protocol_id"] == "instant_calm" for r in recs)

    def test_coherence_skips_recently_used_falls_back(self) -> None:
        rec = ProtocolRecommender()
        outcomes = [
            _make_outcome("C", hrv={"rmssd": 60.0}, protocol_id="hrv_coherence"),
            _make_outcome("C", hrv={"rmssd": 50.0}, protocol_id="hrv_coherence"),
        ]
        recs = rec.recommend(outcomes)
        assert all(r["protocol_id"] != "hrv_coherence" for r in recs)
        # With the only candidate suppressed, the maintain-progress default fires.
        assert recs[0]["reason"] == "Maintain current progress"


class TestSessionInsightBranches:
    """The grade-B strength path and the two next-step branches."""

    def test_grade_b_strength_and_advanced_next_step(self) -> None:
        insights = ProtocolRecommender().session_insights(_make_outcome("B", evs_peak=60.0))
        assert any("grade B" in s for s in insights["strengths"])
        # Grades A and B both earn the advance-protocol next step.
        assert any("advanced" in s for s in insights["next_steps"])

    def test_low_grade_repeat_next_step(self) -> None:
        # Grades outside A/B fall through to the repeat-with-fewer-distractions step.
        insights = ProtocolRecommender().session_insights(_make_outcome("C"))
        assert any("Repeat" in s for s in insights["next_steps"])

    def test_check_hrv_trend_too_few_values(self) -> None:
        # A single rmssd reading cannot establish a trend.
        rec = ProtocolRecommender()
        outcomes = [_make_outcome("C", hrv={"rmssd": 60.0})]
        recs = rec.recommend(outcomes)
        assert not any(r["protocol_id"] == "hrv_coherence" for r in recs)


class TestRecommenderPerformance:
    """Recommendation runs on every session-complete event; keep it cheap."""

    def test_recommend_and_insights_budget(self) -> None:
        rec = ProtocolRecommender()
        history = [_make_outcome("A", evs_peak=80.0, hrv={"rmssd": 60.0 - i}) for i in range(5)]
        start = time.perf_counter()
        for _ in range(20_000):
            rec.recommend(history)
            rec.session_insights(history[0])
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"recommend+insights too slow: {elapsed:.3f}s"
