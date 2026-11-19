# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Closed-Loop State Metrics
"""The 0–1 state estimates both closed loops hand to their adaptation rules."""

from __future__ import annotations

import pytest

from fluctara.closedloop.state_metrics import (
    RULE_METRICS,
    arousal_from_heart_rate,
    focus_from_bands,
    stress_from_rmssd,
)


def test_rule_metric_order_matches_the_compiled_default_rules() -> None:
    # AdaptationRuleEvaluator::default_rules: 0 stress, 1 coherence, 2 focus, 3 arousal.
    assert RULE_METRICS == ("stress", "coherence", "focus", "arousal")


@pytest.mark.parametrize(
    ("rmssd_ms", "stress"), [(0.0, 1.0), (25.0, 0.5), (50.0, 0.0), (80.0, 0.0), (-5.0, 1.0)]
)
def test_stress_falls_linearly_with_rmssd_and_stays_in_range(
    rmssd_ms: float, stress: float
) -> None:
    assert stress_from_rmssd(rmssd_ms) == pytest.approx(stress)


@pytest.mark.parametrize(
    ("bpm", "arousal"),
    [(55.0, 0.3), (60.0, 0.5), (70.0, 0.5), (80.0, 0.7), (99.9, 0.7), (100.0, 0.9), (130.0, 0.9)],
)
def test_arousal_bands_follow_heart_rate(bpm: float, arousal: float) -> None:
    assert arousal_from_heart_rate(bpm) == arousal


def test_focus_is_alpha_over_theta_capped_at_one() -> None:
    assert focus_from_bands(0.07, 0.25) == pytest.approx(0.2)
    assert focus_from_bands(5.0, 0.25) == 1.0
