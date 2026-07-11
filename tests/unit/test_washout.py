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
slope), the Rust delegation contract, ``effect_remaining`` with and without an
estimable half-life, and ``reset``. The pure-Python path runs because
``fluctara_engine`` ships no ``py_estimate_half_life`` in this build.

Relocated from the dissolved test_wave2_features.py bucket (the only cover of
this module — there was no test_washout.py) and extended to the reachable
ceiling (the Rust-import success block stays uncovered without a compiled build).
"""

from __future__ import annotations

import fluctara.intelligence.washout as wo_mod
from fluctara.intelligence.washout import WashoutTracker


def test_no_data_returns_none():
    assert WashoutTracker().estimate_half_life() is None


def test_no_peak_returns_none():
    w = WashoutTracker()
    w.record_baseline(50, 2.0)
    w.record_baseline(40, 4.0)
    assert w.estimate_half_life() is None


def test_decay_estimation():
    w = WashoutTracker()
    w.set_peak(80.0)
    w.record_baseline(60.0, 2.0)
    w.record_baseline(40.0, 6.0)
    w.record_baseline(20.0, 12.0)
    hl = w.estimate_half_life()
    assert hl is not None
    assert hl > 0


def test_too_few_valid_observations_returns_none():
    # A zero-time observation is filtered out, leaving fewer than two usable
    # points for the regression.
    w = WashoutTracker()
    w.set_peak(80.0)
    w.record_baseline(60.0, 0.0)  # t=0 → dropped
    w.record_baseline(40.0, 6.0)
    assert w.estimate_half_life() is None


def test_degenerate_denominator_returns_none():
    # Two observations at the SAME time make the regression denominator zero.
    w = WashoutTracker()
    w.set_peak(80.0)
    w.record_baseline(60.0, 2.0)
    w.record_baseline(40.0, 2.0)
    assert w.estimate_half_life() is None


def test_increasing_effect_returns_none():
    # In-range ratios that rise over time give a non-negative slope → no decay.
    w = WashoutTracker()
    w.set_peak(100.0)
    w.record_baseline(40.0, 2.0)  # ratio 0.4
    w.record_baseline(60.0, 4.0)  # ratio 0.6, later and higher → slope ≥ 0
    assert w.estimate_half_life() is None


def test_effects_above_peak_are_excluded_and_return_none():
    # Baselines above the recorded peak give ratios ≥ 1, which are excluded from
    # the log-linear fit; with none left in range the estimate is None.
    w = WashoutTracker()
    w.set_peak(50.0)
    w.record_baseline(60.0, 2.0)  # ratio 1.2 → excluded
    w.record_baseline(70.0, 4.0)  # ratio 1.4 → excluded
    assert w.estimate_half_life() is None


def test_estimate_half_life_delegates_to_rust(monkeypatch):
    monkeypatch.setattr(wo_mod, "_HAS_RUST", True)
    monkeypatch.setattr(wo_mod, "_rust_half_life", lambda peak, times, effects: 12.5, raising=False)
    w = WashoutTracker()
    w.set_peak(80.0)
    w.record_baseline(60.0, 2.0)
    w.record_baseline(40.0, 6.0)
    assert w.estimate_half_life() == 12.5


def test_effect_remaining_with_decay():
    w = WashoutTracker()
    w.set_peak(80.0)
    w.record_baseline(60.0, 2.0)
    w.record_baseline(40.0, 6.0)
    assert w.effect_remaining(0.0) > 0


def test_effect_remaining_without_half_life_is_zero():
    # No estimable half-life → no remaining-effect prediction.
    assert WashoutTracker().effect_remaining(4.0) == 0.0


def test_reset():
    w = WashoutTracker()
    w.set_peak(80.0)
    w.record_baseline(60.0, 2.0)
    w.reset()
    assert w.estimate_half_life() is None
