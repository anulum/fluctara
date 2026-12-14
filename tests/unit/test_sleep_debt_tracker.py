# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sleep Debt Tracker
"""Tests for the cumulative sleep-debt tracker (Borbély two-process model).

Covers the initial no-debt state, deficit accumulation, the diminishing-returns
partial recovery from oversleep, the non-negative floor, and the session
adjustment across all three debt bands (normal, moderate, severe), plus reset.

This is the dedicated per-class test surface for ``SleepDebtTracker`` in
``sleep/suite.py`` (the sleep suite proper is owned by test_sleep.py).
Relocated from the dissolved test_wave2_features.py bucket, which was the only
cover of this class.
"""

from __future__ import annotations

from typing import cast

import pytest

from fluctara.sleep.suite import SleepDebtTracker


def test_no_debt_initially() -> None:
    """A freshly constructed tracker reports zero hours of accumulated debt."""
    assert SleepDebtTracker().current_debt_hours == 0.0


def test_deficit_accumulates() -> None:
    """Nights shorter than the target add their shortfall to running debt."""
    t = SleepDebtTracker(target_hours=8.0)
    t.log_sleep(6.0)
    assert t.current_debt_hours == 2.0
    t.log_sleep(5.0)
    assert t.current_debt_hours == 5.0


def test_partial_recovery_from_oversleep() -> None:
    """Oversleep recovers debt at 0.7x of the surplus and clamps at zero."""
    t = SleepDebtTracker(target_hours=8.0)
    assert t.log_sleep(4.0) == 4.0  # +4h debt
    assert t.log_sleep(10.0) == 2.6  # -2h surplus × 0.7 recovery = -1.4h
    assert t.current_debt_hours == 2.6
    assert t.log_sleep(12.0) == 0.0  # -4h surplus × 0.7 = -2.8h, clamped at 0.0


def test_debt_never_negative() -> None:
    """Surplus sleep when already at zero debt never produces negative debt."""
    t = SleepDebtTracker(target_hours=8.0)
    t.log_sleep(12.0)  # surplus with no prior debt
    assert t.current_debt_hours == 0.0


def test_adjustment_normal_band() -> None:
    """Normal debt keeps full intensity and recommends no forced protocol."""
    # Debt within the normal range → full intensity, no forced protocol.
    adj = SleepDebtTracker().recommended_session_adjustment()
    assert adj["intensity_factor"] == 1.0
    assert adj["recommended_protocol"] is None


def test_adjustment_moderate_band() -> None:
    """Debt between 5 and 10 hours recommends relaxation at 0.8 intensity."""
    # Debt between 5 and 10 hours → calming protocol at reduced intensity.
    t = SleepDebtTracker(target_hours=8.0)
    t.log_sleep(5.0)
    t.log_sleep(5.0)  # debt = 6.0
    adj = t.recommended_session_adjustment()
    assert adj["intensity_factor"] == 0.8
    assert adj["recommended_protocol"] == "relaxation"


def test_adjustment_severe_band() -> None:
    """Debt above 10 hours recommends the sleep protocol at reduced intensity."""
    t = SleepDebtTracker()
    for _ in range(10):
        t.log_sleep(3.0)
    adj = t.recommended_session_adjustment()
    assert adj["recommended_protocol"] == "sleep"
    assert adj["intensity_factor"] < 0.7


def test_reset() -> None:
    """Reset clears accumulated debt back to zero."""
    t = SleepDebtTracker()
    t.log_sleep(4.0)
    t.reset()
    assert t.current_debt_hours == 0.0


def test_rejects_boolean_non_finite_and_out_of_range_hours() -> None:
    """Constructor and log_sleep reject booleans, non-finite inputs and out-of-range values."""
    bad_targets: tuple[float, ...] = (
        0.0,
        -1.0,
        24.5,
        float("nan"),
        float("inf"),
        cast(float, True),
        cast(float, "8"),
    )
    for bad_target in bad_targets:
        with pytest.raises(ValueError):
            SleepDebtTracker(target_hours=bad_target)

    bad_decays: tuple[float, ...] = (
        -0.01,
        1.01,
        float("nan"),
        float("-inf"),
        cast(float, False),
        cast(float, "0.1"),
    )
    for bad_decay in bad_decays:
        with pytest.raises(ValueError):
            SleepDebtTracker(decay_rate=bad_decay)

    tracker = SleepDebtTracker(target_hours=24.0, decay_rate=0.0)
    bad_hours_values: tuple[float, ...] = (
        -0.1,
        24.1,
        float("nan"),
        float("inf"),
        float("-inf"),
        cast(float, True),
        cast(float, False),
        cast(float, "7"),
    )
    for bad_hours in bad_hours_values:
        with pytest.raises(ValueError):
            tracker.log_sleep(bad_hours)
    assert tracker.current_debt_hours == 0.0

    edge = SleepDebtTracker(target_hours=8.0, decay_rate=1.0)
    assert edge.log_sleep(0.0) == 8.0
    assert edge.log_sleep(24.0) == 0.0
