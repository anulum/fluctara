# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Performance Budget Calibration Tests
"""Tests for deterministic local, hosted-CI and coverage timing budgets."""

from __future__ import annotations

from pytest import MonkeyPatch

from tests.unit import _perf_budget as budgets


def test_local_budget_is_unscaled(monkeypatch: MonkeyPatch) -> None:
    """Local uninstrumented checks retain the declared base budget."""
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(budgets, "_under_coverage", lambda: False)

    assert budgets.perf_budget(3.0) == 3.0


def test_ci_budget_accounts_for_hosted_runner_scheduling(monkeypatch: MonkeyPatch) -> None:
    """Truthy conventional CI flags apply the bounded hosted-runner factor."""
    monkeypatch.setenv("CI", "TRUE")
    monkeypatch.setattr(budgets, "_under_coverage", lambda: False)

    assert budgets.perf_budget(3.0) == 6.0


def test_false_ci_flag_does_not_scale_budget(monkeypatch: MonkeyPatch) -> None:
    """An explicit false flag is not mistaken for an enabled CI context."""
    monkeypatch.setenv("CI", "false")
    monkeypatch.setattr(budgets, "_under_coverage", lambda: False)

    assert budgets.perf_budget(3.0) == 3.0


def test_coverage_factor_dominates_without_compounding(monkeypatch: MonkeyPatch) -> None:
    """Coverage keeps its larger factor and does not multiply it by CI."""
    monkeypatch.setenv("CI", "yes")
    monkeypatch.setattr(budgets, "_under_coverage", lambda: True)

    assert budgets.perf_budget(3.0) == 12.0
