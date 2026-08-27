# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal sensitivity tests
"""Worst-case bounded missingness and carryover refusal."""

from __future__ import annotations

import pytest

from fluctara.causal import assess_missingness
from tests.causal_support import protocol, series


def test_complete_data_has_a_point_sensitivity_interval() -> None:
    causal_protocol = protocol()
    receipts, observations = series(causal_protocol)
    result = assess_missingness(causal_protocol, receipts, observations, 16)
    assert result.missing_decisions == 0
    assert result.lower_effect == pytest.approx(2.0)
    assert result.upper_effect == pytest.approx(2.0)
    assert result.sign_stable


def test_missing_outcomes_expand_to_prespecified_scientific_bounds() -> None:
    causal_protocol = protocol()
    receipts, observations = series(causal_protocol, missing=frozenset({2, 7}))
    result = assess_missingness(causal_protocol, receipts, observations, 16)
    assert result.missing_decisions == 2
    assert result.lower_effect < result.upper_effect
    assert result.lower_effect < 0.0 < result.upper_effect
    assert not result.sign_stable


def test_sensitivity_requires_at_least_three_complete_aligned_rows() -> None:
    causal_protocol = protocol()
    receipts, observations = series(causal_protocol, count=2)
    with pytest.raises(ValueError, match="complete aligned"):
        assess_missingness(causal_protocol, receipts, observations, 2)
