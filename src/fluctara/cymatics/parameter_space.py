# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Declared figure parameter spaces
"""Parameter spaces searched before a signal-driven figure may be delivered.

A figure name is not a deliverability decision. The same construction can clear
the measured envelope at one setting and fail it at another, so each field
builder has an explicit finite search space. The offline sweep consumes this
registry and measures every Cartesian point; renderers continue to consume the
separate delivered settings selected from those results.

Some inherited builders still expose a shape parameter as a module constant.
That binding is declared rather than inferred so the sweep can set and restore
it around one build. It is an offline compatibility boundary, not mutable
runtime configuration.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TypeAlias

ParameterValue: TypeAlias = int | float
ParameterPoint: TypeAlias = dict[str, ParameterValue]


class ParameterBinding(StrEnum):
    """How one declared parameter reaches its field builder."""

    ARGUMENT = "argument"
    MODULE_CONSTANT = "module_constant"


@dataclass(frozen=True)
class ParameterAxis:
    """One named parameter and the finite values the sweep must measure."""

    name: str
    values: tuple[ParameterValue, ...]
    binding: ParameterBinding = ParameterBinding.ARGUMENT


@dataclass(frozen=True)
class FigureParameterSpace:
    """The complete declared search space for one signal-driven figure."""

    figure: str
    axes: tuple[ParameterAxis, ...] = field(default_factory=tuple)


def parameter_points(space: FigureParameterSpace) -> Iterator[ParameterPoint]:
    """Yield every Cartesian point in a figure's declared parameter space."""

    if not space.axes:
        yield {}
        return
    names = tuple(axis.name for axis in space.axes)
    for values in itertools.product(*(axis.values for axis in space.axes)):
        yield dict(zip(names, values, strict=True))


#: Every field builder's bounded offline search space. Ranges stop at the
#: field module's supported modal orders. Spiral and tunnel axes bracket their
#: delivered values and include the settings rejected during the original hand
#: search, so a report records the region rather than only the chosen point.
FIGURE_PARAMETER_SPACES: tuple[FigureParameterSpace, ...] = (
    FigureParameterSpace(
        "chladni",
        (
            ParameterAxis("m", tuple(range(1, 7))),
            ParameterAxis("n", tuple(range(1, 7))),
        ),
    ),
    FigureParameterSpace(
        "faraday",
        (ParameterAxis("frequency", (30.0, 45.0, 60.0, 80.0, 110.0)),),
    ),
    FigureParameterSpace(
        "membrane",
        (
            ParameterAxis("m", tuple(range(0, 5))),
            ParameterAxis("n", tuple(range(1, 6))),
        ),
    ),
    FigureParameterSpace(
        "concentric",
        (ParameterAxis("n", tuple(range(1, 7))),),
    ),
    FigureParameterSpace(
        "spiral-right",
        (
            ParameterAxis(
                "SPIRAL_WIND",
                (7.0, 9.0, 11.0, 14.0),
                ParameterBinding.MODULE_CONSTANT,
            ),
            ParameterAxis(
                "SPIRAL_ARMS",
                (2, 3, 4),
                ParameterBinding.MODULE_CONSTANT,
            ),
            ParameterAxis(
                "SPIRAL_CORE",
                (0.0, 0.10, 0.20),
                ParameterBinding.MODULE_CONSTANT,
            ),
        ),
    ),
    FigureParameterSpace(
        "spiral-left",
        (
            ParameterAxis(
                "SPIRAL_WIND",
                (7.0, 9.0, 11.0, 14.0),
                ParameterBinding.MODULE_CONSTANT,
            ),
            ParameterAxis(
                "SPIRAL_ARMS",
                (2, 3, 4),
                ParameterBinding.MODULE_CONSTANT,
            ),
            ParameterAxis(
                "SPIRAL_CORE",
                (0.0, 0.10, 0.20),
                ParameterBinding.MODULE_CONSTANT,
            ),
        ),
    ),
    FigureParameterSpace(
        "double-spiral",
        (
            ParameterAxis(
                "SPIRAL_WIND",
                (7.0, 9.0, 11.0, 14.0),
                ParameterBinding.MODULE_CONSTANT,
            ),
            ParameterAxis(
                "SPIRAL_CORE",
                (0.0, 0.10, 0.20),
                ParameterBinding.MODULE_CONSTANT,
            ),
        ),
    ),
    FigureParameterSpace(
        "tunnel",
        (
            ParameterAxis(
                "TUNNEL_TURNS",
                (1.5, 2.0, 3.0, 4.0, 5.0, 7.0),
                ParameterBinding.MODULE_CONSTANT,
            ),
            ParameterAxis(
                "TUNNEL_LOG_OFFSET",
                (0.045, 0.15, 0.25, 0.35),
                ParameterBinding.MODULE_CONSTANT,
            ),
        ),
    ),
)
