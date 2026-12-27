# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Performance Budget Helper
"""Budgets for the processor time that the product may spend on one piece of work.

Underscore-prefixed so pytest does not collect it. A budget is compared with the
processor time the work used, never with the time that passed: on a busy computer
the same work takes many times longer although it costs the same.

- Work that stays in the calling thread is measured with :func:`time.thread_time`.
  That includes native code which releases the interpreter lock but starts no thread.
- A request through the test client runs in threads of its own. Measure it with
  :func:`tests.request_cost_support.request_cost`, which also names what it waited for.

Coverage tracing makes the same work several times more expensive, and the processors
of hosted runners are slower and shared. The budget grows for those two environments;
the measured operation stays the same.
"""

from __future__ import annotations

import os

#: Multiplier applied to a budget when a coverage tracer is active.
_COVERAGE_MULTIPLIER = 4.0
#: Multiplier for the slower, shared processors of hosted CI runners.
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
        The processor time allowed in an uninstrumented run.
    coverage_multiplier:
        Factor the budget is multiplied by when coverage is active.
    ci_multiplier:
        Factor applied on hosted CI runners. Coverage and CI
        factors are alternatives; the larger one wins rather than compounding.
    """
    multiplier = max(
        coverage_multiplier if _under_coverage() else 1.0, ci_multiplier if _in_ci() else 1.0
    )
    return base_seconds * multiplier
