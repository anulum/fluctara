# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Performance Budget Helper
"""Instrumentation- and hosted-CI-aware budgets for wall-clock timing tests.

Underscore-prefixed so pytest does not collect it. Coverage tracing inflates
wall-clock time several-fold, so a budget tuned for an uninstrumented run
spuriously fails under ``pytest --cov``. Hosted runners can also deschedule the
test process for seconds at a time. The measured operation is still exercised;
only the timing threshold is calibrated for those two explicit environments.
"""

from __future__ import annotations

import os

#: Multiplier applied to a budget when a coverage tracer is active.
_COVERAGE_MULTIPLIER = 4.0
#: Multiplier for wall-clock checks on variably scheduled hosted CI runners.
_CI_MULTIPLIER = 2.0


def _under_coverage() -> bool:
    """Return whether a coverage.py tracer is currently active."""
    try:
        import coverage
    except ImportError:
        return False
    return coverage.Coverage.current() is not None


def _in_ci() -> bool:
    """Return whether a conventional CI environment flag is enabled."""
    return os.environ.get("CI", "").lower() in {"1", "true", "yes"}


def perf_budget(
    base_seconds: float,
    *,
    coverage_multiplier: float = _COVERAGE_MULTIPLIER,
    ci_multiplier: float = _CI_MULTIPLIER,
) -> float:
    """Return ``base_seconds`` scaled for instrumentation or hosted CI.

    Parameters
    ----------
    base_seconds:
        The wall-clock budget for an uninstrumented run.
    coverage_multiplier:
        Factor the budget is multiplied by when coverage is active.
    ci_multiplier:
        Factor applied on variably scheduled hosted CI runners. Coverage and CI
        factors are alternatives; the larger one wins rather than compounding.
    """
    multiplier = max(
        coverage_multiplier if _under_coverage() else 1.0, ci_multiplier if _in_ci() else 1.0
    )
    return base_seconds * multiplier
