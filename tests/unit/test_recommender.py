# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.clinical.outcomes import SessionOutcome
from fluctara.intelligence.recommender import ProtocolRecommender


def _outcome(grade="B", protocol="instant_calm", hrv=None):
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


def test_no_history_returns_default():
    r = ProtocolRecommender()
    recs = r.recommend([])
    assert len(recs) == 1
    assert recs[0]["protocol_id"] == "instant_calm"


def test_good_grades_suggest_progressive():
    r = ProtocolRecommender()
    outcomes = [_outcome("A") for _ in range(5)]
    recs = r.recommend(outcomes)
    ids = {rec["protocol_id"] for rec in recs}
    assert "deep_focus" in ids or "gamma_boost" in ids


def test_poor_grades_suggest_easier():
    r = ProtocolRecommender()
    outcomes = [_outcome("F") for _ in range(5)]
    recs = r.recommend(outcomes)
    ids = {rec["protocol_id"] for rec in recs}
    assert "gentle_relax" in ids or "instant_calm" in ids


def test_variety_avoids_recent():
    r = ProtocolRecommender()
    outcomes = [_outcome("A", protocol="deep_focus") for _ in range(5)]
    recs = r.recommend(outcomes)
    for rec in recs:
        assert rec["protocol_id"] != "deep_focus"


def test_session_insights():
    r = ProtocolRecommender()
    o = _outcome("A")
    insights = r.session_insights(o)
    assert "strengths" in insights
    assert "improvements" in insights
    assert "next_steps" in insights
    assert any("Strong" in s for s in insights["strengths"])
