# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Figure safe-region sweep: membrane and concentric
"""Screen every membrane and concentric point against the committed report."""

from __future__ import annotations

import pytest
import tools.sweep_figures as figure_sweep

from fluctara.cymatics.parameter_space import FigureParameterSpace, ParameterPoint
from tests.unit._figure_sweep_support import (
    assert_point_matches,
    load_committed_report,
    sweep_cases,
)
from tests.unit._perf_budget import perf_budget

GROUP = "membrane_concentric"


@pytest.fixture(scope="module")
def committed_report() -> figure_sweep.SweepReport:
    """Read the catalogue baseline once for this group."""
    return load_committed_report()


# Each case traces the full 24-angle, four-distance scan for one parameter point.
@pytest.mark.timeout(perf_budget(30.0))
@pytest.mark.parametrize(("space", "index", "point"), sweep_cases(GROUP))
def test_real_sweep_matches_the_committed_safe_region_report(
    space: FigureParameterSpace,
    index: int,
    point: ParameterPoint,
    committed_report: figure_sweep.SweepReport,
) -> None:
    """Compare a live screening result with its exact catalogue entry."""
    assert_point_matches(space, index, point, committed_report)
