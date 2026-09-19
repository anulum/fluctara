# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Self-rating and fixed-weight rule tests
"""Self-rating directions, trends and extrapolations, and the fixed-weight rule statements."""

from __future__ import annotations

from fluctara.predictive.metrics import MetricDirection
from fluctara.wellness.fixed_weight_rules import (
    BASIS,
    CRISIS_RISK_TYPE,
    METHOD,
    crisis_risk_refusal,
)
from fluctara.wellness.self_ratings import (
    SELF_RATINGS,
    rating_definition,
    rating_extrapolation,
    rating_trend,
)


def test_directions_of_known_ratings() -> None:
    """Stress and anxiety improve downwards; the other ratings upwards; unknown ones are neutral."""
    lower = {k for k, d in SELF_RATINGS.items() if d.direction is MetricDirection.LOWER_IS_BETTER}
    assert lower == {"stress", "anxiety"}
    assert rating_definition("mood") is SELF_RATINGS["mood"]
    assert rating_definition("steps").direction is MetricDirection.NEUTRAL


def test_trend_wording() -> None:
    """Rising stress declines, rising mood improves, a small change is stable."""
    assert rating_trend("stress", [3.0, 5.0, 7.0])["trend"] == "declining"
    assert rating_trend("mood", [3.0, 5.0, 7.0])["trend"] == "improving"
    assert rating_trend("mood", [5.0, 5.1, 5.2])["trend"] == "stable"
    single = rating_trend("mood", [5.0])
    assert (single["trend"], single["change_pct"], single["sample_size"]) == (
        "insufficient_data",
        None,
        1,
    )


def test_extrapolation_is_clamped_and_needs_a_day() -> None:
    """Values are clamped to 0-10; readings within one day give no extrapolation."""
    falling = [
        {"timestamp": f"2025-02-0{d}T12:00:00+00:00", "value": v}
        for d, v in ((1, 4.0), (2, 2.0), (3, 0.5))
    ]
    summary = rating_extrapolation("energy", falling, 2)
    assert summary["predicted_values"] == [0.0, 0.0]
    assert "clamped to 0-10" in summary["basis"]
    same_day = [{"timestamp": f"2025-02-01T0{h}:00:00+00:00", "value": 5.0} for h in (1, 2, 3)]
    assert rating_extrapolation("energy", same_day, 2)["predicted_values"] == []


def test_fixed_weight_statements_and_crisis_refusal() -> None:
    """The method and basis deny fitting and learning; the crisis refusal carries contacts."""
    assert METHOD == "fixed_weight_rule"
    assert "Not fitted to any data" in BASIS and "not a clinical assessment" in BASIS
    assert CRISIS_RISK_TYPE == "crisis"
    refusal = crisis_risk_refusal()
    assert refusal["error"] == "crisis_risk_not_scored"
    assert refusal["crisis_support"]["directory"]["url"] == "https://findahelpline.com/"
