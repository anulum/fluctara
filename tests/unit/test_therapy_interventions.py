# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy interventions
"""Exercise therapy interventions through the public interface."""

from __future__ import annotations

from fluctara.therapy.suite import (
    EmotionalState,
    InterventionRecommender,
    TherapyFramework,
)

# --- InterventionRecommender ---


def test_intervention_recommend_cbt() -> None:
    """CBT exercises are recommended for a neutral state."""
    engine = InterventionRecommender()
    results = engine.recommend("u1", EmotionalState.NEUTRAL, TherapyFramework.CBT)
    assert isinstance(results, list)
    assert len(results) > 0
    assert all(r["framework"] == TherapyFramework.CBT for r in results)


def test_intervention_recommend_low_state_filters() -> None:
    """A low state keeps only regulation exercises."""
    engine = InterventionRecommender()
    results = engine.recommend("u1", EmotionalState.LOW, TherapyFramework.DBT)
    assert isinstance(results, list)
    for r in results:
        assert r["category"] in ("distress_tolerance", "mindfulness", "behavioral")


def test_intervention_recommend_act() -> None:
    """ACT exercises are recommended for ACT."""
    engine = InterventionRecommender()
    results = engine.recommend("u1", EmotionalState.GOOD, TherapyFramework.ACT)
    assert isinstance(results, list)
    assert all(r["framework"] == TherapyFramework.ACT for r in results)


def test_intervention_recommend_max_four() -> None:
    """At most four exercises are recommended."""
    engine = InterventionRecommender()
    results = engine.recommend("u1", EmotionalState.NEUTRAL, TherapyFramework.CBT)
    assert len(results) <= 4
