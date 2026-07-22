# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Reproducibility
"""Tests for the response-reproducibility coefficient (ICC(1,1) proxy).

Covers ``compute_reproducibility`` across perfect, low, insufficient-sample and
zero-mean inputs; ``classify_reproducibility`` over every band; and the
``should_rotate_protocol`` threshold decision.

Relocated from the dissolved test_wave2_features.py bucket (the only cover of
this module — there was no test_reproducibility.py) and extended to 100%.
"""

from __future__ import annotations

from fluctara.intelligence.reproducibility import (
    classify_reproducibility,
    compute_reproducibility,
    should_rotate_protocol,
)


def test_perfect_reproducibility() -> None:
    assert compute_reproducibility([70.0, 70.0, 70.0, 70.0, 70.0]) > 0.99


def test_low_reproducibility() -> None:
    assert compute_reproducibility([20.0, 80.0, 10.0, 90.0, 30.0]) < 0.5


def test_insufficient_data_returns_zero() -> None:
    assert compute_reproducibility([50.0, 60.0]) == 0.0


def test_zero_mean_returns_zero() -> None:
    # Three-plus samples but a (near-)zero mean short-circuits to 0.0 rather
    # than dividing by zero in the coefficient of variation.
    assert compute_reproducibility([0.0, 0.0, 0.0]) == 0.0


def test_classify_all_bands() -> None:
    assert classify_reproducibility(0.9) == "excellent"
    assert classify_reproducibility(0.7) == "good"
    assert classify_reproducibility(0.5) == "moderate"
    assert classify_reproducibility(0.3) == "poor"
    assert classify_reproducibility(0.1) == "unreliable"


def test_should_rotate_protocol() -> None:
    assert should_rotate_protocol([20.0, 80.0, 10.0, 90.0, 30.0])
    assert not should_rotate_protocol([70.0, 72.0, 68.0, 71.0])
