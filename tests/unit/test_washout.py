# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Washout Tracker
"""Tests for the post-session washout / half-life tracker.

Covers ``estimate_half_life`` across the log-linear regression path and every
guard that returns ``None`` (no peak, too few observations, too few valid
in-range ratios, a degenerate regression denominator, a non-decaying positive
slope), ``effect_remaining`` with and without an estimable half-life, and
``reset``. CI runs the same public contract with and without the compiled
engine.

Relocated from the dissolved test_wave2_features.py bucket and converted into
the dedicated module contract.
"""

from __future__ import annotations

from fluctara.intelligence.washout import WashoutTracker


def test_no_data_returns_none() -> None:
    assert WashoutTracker().estimate_half_life() is None


def test_no_peak_returns_none() -> None:
    w = WashoutTracker()
    w.record_baseline(50, 2.0)
    w.record_baseline(40, 4.0)
    assert w.estimate_half_life() is None


def test_decay_estimation() -> None:
    w = WashoutTracker()
    w.set_peak(80.0)
    w.record_baseline(60.0, 2.0)
    w.record_baseline(40.0, 6.0)
    w.record_baseline(20.0, 12.0)
    hl = w.estimate_half_life()
    assert hl is not None
    assert hl > 0


def test_too_few_valid_observations_returns_none() -> None:
    # A zero-time observation is filtered out, leaving fewer than two usable
    # points for the regression.
    w = WashoutTracker()
    w.set_peak(80.0)
    w.record_baseline(60.0, 0.0)  # t=0 → dropped
    w.record_baseline(40.0, 6.0)
    assert w.estimate_half_life() is None


def test_degenerate_denominator_returns_none() -> None:
    # Two observations at the SAME time make the regression denominator zero.
    w = WashoutTracker()
    w.set_peak(80.0)
    w.record_baseline(60.0, 2.0)
    w.record_baseline(40.0, 2.0)
    assert w.estimate_half_life() is None


def test_increasing_effect_returns_none() -> None:
    # In-range ratios that rise over time give a non-negative slope → no decay.
    w = WashoutTracker()
    w.set_peak(100.0)
    w.record_baseline(40.0, 2.0)  # ratio 0.4
    w.record_baseline(60.0, 4.0)  # ratio 0.6, later and higher → slope ≥ 0
    assert w.estimate_half_life() is None


def test_effects_above_peak_are_excluded_and_return_none() -> None:
    # Baselines above the recorded peak give ratios ≥ 1, which are excluded from
    # the log-linear fit; with none left in range the estimate is None.
    w = WashoutTracker()
    w.set_peak(50.0)
    w.record_baseline(60.0, 2.0)  # ratio 1.2 → excluded
    w.record_baseline(70.0, 4.0)  # ratio 1.4 → excluded
    assert w.estimate_half_life() is None


def test_effect_remaining_with_decay() -> None:
    w = WashoutTracker()
    w.set_peak(80.0)
    w.record_baseline(60.0, 2.0)
    w.record_baseline(40.0, 6.0)
    assert w.effect_remaining(0.0) > 0


def test_effect_remaining_without_half_life_is_zero() -> None:
    # No estimable half-life → no remaining-effect prediction.
    assert WashoutTracker().effect_remaining(4.0) == 0.0


def test_reset() -> None:
    w = WashoutTracker()
    w.set_peak(80.0)
    w.record_baseline(60.0, 2.0)
    w.reset()
    assert w.estimate_half_life() is None


def test_serialized_decay_observations_round_trip_through_the_public_tracker_contract() -> None:
    original = WashoutTracker()
    original.set_peak(90.0)
    original.record_baseline(70.0, 2.0)
    original.record_baseline(45.0, 8.0)

    restored = WashoutTracker.from_dict(original.to_dict())

    assert restored.to_dict() == original.to_dict()
    assert restored.estimate_half_life() == original.estimate_half_life()


def test_empty_serialized_decay_state_restores_an_empty_tracker() -> None:
    restored = WashoutTracker.from_dict({})

    assert restored.to_dict() == {"peak_effect": 0.0, "observations": []}
    assert restored.estimate_half_life() is None
