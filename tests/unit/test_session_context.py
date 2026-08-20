# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session readiness context tests
"""Public readiness scoring and recommendation contracts."""

from __future__ import annotations

import pytest

from fluctara.intelligence.session_context import (
    SessionContext,
    compute_readiness_score,
    readiness_recommendation,
)


def test_default_context_produces_a_bounded_score() -> None:
    assert 0.0 <= compute_readiness_score(SessionContext()) <= 100.0


def test_good_conditions_score_above_poor_conditions() -> None:
    good = SessionContext(
        prior_sleep_quality=90.0,
        pre_hrv_rmssd=50.0,
        chronotype_alignment=1.0,
        estimated_stress=0.1,
        days_since_last_session=1.5,
        total_session_count=30,
    )
    poor = SessionContext(
        prior_sleep_quality=20.0,
        pre_hrv_rmssd=10.0,
        chronotype_alignment=0.2,
        estimated_stress=0.9,
        days_since_last_session=0.1,
        total_session_count=1,
    )

    assert compute_readiness_score(good) > 60.0
    assert compute_readiness_score(poor) < 40.0
    assert compute_readiness_score(good) > compute_readiness_score(poor)


def test_unknown_sleep_and_hrv_use_neutral_baselines() -> None:
    score = compute_readiness_score(
        SessionContext(
            prior_sleep_quality=0.0,
            pre_hrv_rmssd=0.0,
            chronotype_alignment=0.0,
            estimated_stress=1.0,
            days_since_last_session=0.0,
            total_session_count=0,
        )
    )

    assert score == pytest.approx(27.5)


def test_inputs_are_clamped_before_scoring() -> None:
    score = compute_readiness_score(
        SessionContext(
            prior_sleep_quality=500.0,
            pre_hrv_rmssd=500.0,
            chronotype_alignment=5.0,
            estimated_stress=-2.0,
            days_since_last_session=1.5,
            total_session_count=100,
        )
    )

    assert score == pytest.approx(100.0)


def test_excellent_readiness_has_an_actionable_recommendation() -> None:
    assert readiness_recommendation(80.0).startswith("Excellent")


def test_good_readiness_has_an_actionable_recommendation() -> None:
    assert readiness_recommendation(60.0).startswith("Good")


def test_suboptimal_readiness_has_an_actionable_recommendation() -> None:
    assert readiness_recommendation(40.0).startswith("Suboptimal")


def test_poor_readiness_has_an_actionable_recommendation() -> None:
    assert readiness_recommendation(20.0).startswith("Poor")


def test_unsafe_readiness_recommends_skipping_the_session() -> None:
    assert readiness_recommendation(19.9).startswith("Not recommended")
