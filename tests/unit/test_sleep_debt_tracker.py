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

from fluctara.sleep.suite import SleepDebtTracker


def test_no_debt_initially() -> None:
    assert SleepDebtTracker().current_debt_hours == 0.0


def test_deficit_accumulates() -> None:
    t = SleepDebtTracker(target_hours=8.0)
    t.log_sleep(6.0)
    assert t.current_debt_hours == 2.0
    t.log_sleep(5.0)
    assert t.current_debt_hours == 5.0


def test_partial_recovery_from_oversleep() -> None:
    t = SleepDebtTracker(target_hours=8.0)
    t.log_sleep(4.0)  # +4h debt
    t.log_sleep(10.0)  # -2h surplus × 0.7 recovery
    assert t.current_debt_hours < 4.0


def test_debt_never_negative() -> None:
    t = SleepDebtTracker(target_hours=8.0)
    t.log_sleep(12.0)  # surplus with no prior debt
    assert t.current_debt_hours == 0.0


def test_adjustment_normal_band() -> None:
    # Debt within the normal range → full intensity, no forced protocol.
    adj = SleepDebtTracker().recommended_session_adjustment()
    assert adj["intensity_factor"] == 1.0
    assert adj["recommended_protocol"] is None


def test_adjustment_moderate_band() -> None:
    # Debt between 5 and 10 hours → calming protocol at reduced intensity.
    t = SleepDebtTracker(target_hours=8.0)
    t.log_sleep(5.0)
    t.log_sleep(5.0)  # debt = 6.0
    adj = t.recommended_session_adjustment()
    assert adj["intensity_factor"] == 0.8
    assert adj["recommended_protocol"] == "relaxation"


def test_adjustment_severe_band() -> None:
    t = SleepDebtTracker()
    for _ in range(10):
        t.log_sleep(3.0)
    adj = t.recommended_session_adjustment()
    assert adj["recommended_protocol"] == "sleep"
    assert adj["intensity_factor"] < 0.7


def test_reset() -> None:
    t = SleepDebtTracker()
    t.log_sleep(4.0)
    t.reset()
    assert t.current_debt_hours == 0.0
