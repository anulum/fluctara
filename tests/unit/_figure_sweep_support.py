# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared helpers of the per-family figure sweep tests
"""Cases and the comparison of the live figure sweep against the committed report.

The 180-point sweep is split into one test module per figure family group, so the
CI planner can spread it over shards and the exact-coverage gate can run the groups
in parallel processes. Every group uses these helpers; ``test_figure_sweep.py``
proves the groups cover every declared family exactly once.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
import tools.sweep_figures as figure_sweep

from fluctara.cymatics.parameter_space import (
    FIGURE_PARAMETER_SPACES,
    FigureParameterSpace,
    ParameterPoint,
    parameter_points,
)

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "operations/catalogue/figure_safe_regions.json"
WIDE = 16 / 9
#: The family groups, one per sweep module; together they hold every family once.
SWEEP_GROUPS: dict[str, tuple[str, ...]] = {
    "chladni": ("chladni",),
    "spiral_right": ("spiral-right",),
    "spiral_left": ("spiral-left",),
    "tunnel_faraday": ("tunnel", "faraday"),
    "membrane_concentric": ("membrane", "concentric"),
    "double_spiral": ("double-spiral",),
}


def load_committed_report() -> figure_sweep.SweepReport:
    """Read the catalogue baseline the sweep is compared with."""
    return cast(figure_sweep.SweepReport, json.loads(REPORT.read_text(encoding="utf-8")))


def sweep_cases(group: str) -> list[Any]:
    """Return one pytest case per parameter point of the families in ``group``."""
    families = SWEEP_GROUPS[group]
    return [
        pytest.param(space, index, point, id=f"{space.figure}-{index + 1}")
        for space in FIGURE_PARAMETER_SPACES
        if space.figure in families
        for index, point in enumerate(parameter_points(space))
    ]


def assert_point_matches(
    space: FigureParameterSpace,
    index: int,
    point: ParameterPoint,
    committed_report: figure_sweep.SweepReport,
) -> None:
    """Screen one parameter point for real and require its exact committed entry."""
    outcome = figure_sweep.evaluate(space, point, WIDE)
    assert (
        figure_sweep.PointResult(parameters=point, **outcome)
        == (committed_report["figures"][space.figure]["points"][index])
    )
