# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Inputs the clinical statistics calculators can answer honestly
"""Checks that keep the clinical statistics calculators from inventing results.

Cohen's d and the t-tests are undefined when the values do not vary, a paired test
needs pairs, and a sample size needs a positive effect and an alpha and power strictly
between 0 and 1. The calculators of the validation suite and of the compatibility
routes run these checks first and refuse such input with one of the fixed sentences
below, instead of answering 0, a near-zero standard error or a floored effect size.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence

NEEDS_TWO_VALUES = "Each group needs at least two values."
"""Refusal for a group too small to have a variance."""
NEEDS_SAME_LENGTH = "Paired scores need the same number of values."
"""Refusal for pairs that do not line up."""
NO_GROUP_SPREAD_D = "Cohen's d is undefined when neither group varies."
"""Refusal for an effect size with a zero pooled standard deviation."""
NO_GROUP_SPREAD_T = "The t-test is undefined when neither group varies."
"""Refusal for an independent t-test with a zero standard error."""
NO_DIFFERENCE_SPREAD = "The paired t-test is undefined when the differences do not vary."
"""Refusal for a paired t-test whose differences are all equal."""
NEEDS_A_PAIR = "A responder rate needs at least one pair of scores."
"""Refusal for a responder rate over no participants."""
THRESHOLD_ABOVE_ZERO = "The responder threshold must be above zero."
"""Refusal for a responder threshold that counts no change as a response."""
EFFECT_ABOVE_ZERO = "The effect size must be above zero."
"""Refusal for a sample size without an effect to detect."""
ALPHA_BETWEEN = "Alpha must lie strictly between 0 and 1."
"""Refusal for a significance level outside (0, 1)."""
POWER_BETWEEN = "Power must lie strictly between 0 and 1."
"""Refusal for a power outside (0, 1)."""


class StatisticsInputError(ValueError):
    """Input a calculator cannot answer honestly; the message is one of the fixed sentences."""


def require_two_groups(first: Sequence[float], second: Sequence[float]) -> None:
    """Refuse a group with fewer than two values."""
    if len(first) < 2 or len(second) < 2:
        raise StatisticsInputError(NEEDS_TWO_VALUES)


def require_group_spread(first: Sequence[float], second: Sequence[float], message: str) -> None:
    """Refuse two groups of at least two values each when neither of them varies."""
    if statistics.variance(first) == 0 and statistics.variance(second) == 0:
        raise StatisticsInputError(message)


def require_pairs(first: Sequence[float], second: Sequence[float], minimum: int) -> None:
    """Refuse pairs that do not line up, or fewer than ``minimum`` of them."""
    if len(first) != len(second):
        raise StatisticsInputError(NEEDS_SAME_LENGTH)
    if len(first) < minimum:
        raise StatisticsInputError(NEEDS_TWO_VALUES if minimum > 1 else NEEDS_A_PAIR)


def require_difference_spread(first: Sequence[float], second: Sequence[float]) -> None:
    """Refuse aligned pairs whose differences are all equal."""
    if statistics.variance([a - b for a, b in zip(first, second, strict=True)]) == 0:
        raise StatisticsInputError(NO_DIFFERENCE_SPREAD)


def require_positive_threshold(threshold: float) -> None:
    """Refuse a responder threshold at or below zero."""
    if not threshold > 0:
        raise StatisticsInputError(THRESHOLD_ABOVE_ZERO)


def require_sample_size_inputs(effect_size: float, alpha: float, power: float) -> None:
    """Refuse a non-positive effect size, or an alpha or power outside (0, 1)."""
    if not effect_size > 0:
        raise StatisticsInputError(EFFECT_ABOVE_ZERO)
    if not 0 < alpha < 1:
        raise StatisticsInputError(ALPHA_BETWEEN)
    if not 0 < power < 1:
        raise StatisticsInputError(POWER_BETWEEN)
