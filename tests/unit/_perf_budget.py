# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Performance Budget Helper
"""Coverage-aware wall-clock performance budgets for the timing tests.

Underscore-prefixed so pytest does not collect it. Coverage tracing inflates
wall-clock time several-fold, so a budget tuned for an uninstrumented run
spuriously fails under ``pytest --cov`` on a slow CI runner. The measured
operation is still exercised (coverage preserved); only the timing threshold is
relaxed when a coverage tracer is active.
"""

from __future__ import annotations

#: Multiplier applied to a budget when a coverage tracer is active.
_COVERAGE_MULTIPLIER = 4.0


def _under_coverage() -> bool:
    """Return whether a coverage.py tracer is currently active."""
    try:
        import coverage
    except ImportError:
        return False
    return coverage.Coverage.current() is not None


def perf_budget(base_seconds: float, *, coverage_multiplier: float = _COVERAGE_MULTIPLIER) -> float:
    """Return ``base_seconds``, scaled up when running under coverage.

    Parameters
    ----------
    base_seconds:
        The wall-clock budget for an uninstrumented run.
    coverage_multiplier:
        Factor the budget is multiplied by when coverage is active.
    """
    return base_seconds * coverage_multiplier if _under_coverage() else base_seconds
