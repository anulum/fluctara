#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Map where each figure may be sold.
"""Sweep every figure's parameters and report the region that clears screening.

A gallery of generative patterns shows you a shape. What we need next to a shape
is **where it is safe** — at which parameters, and at which viewing distances. No
aesthetic library carries that, and for us it is the part that decides whether a
figure can be sold at all.

**Why this is a tool rather than an analysis.** The tunnel and spiral parameters
were searched by hand, in ad-hoc code, in the middle of a working session. The
result was correct and completely unrepeatable: the next figure would have had
the whole thing done again from nothing, and the reasoning behind a chosen
constant lived only in a commit message.

**Why viewing geometry is swept and not fixed.** Cycles per degree is a property
of how far away somebody sits, not of the file. A figure safe *above* the
provocative band falls into it as the viewer moves closer; one safe *below* it
rises into the band as they move away. Screening at one distance answers a
question nobody asked. Only the area rule is invariant, which is why it is the
robust exit and the others are not.

**Two honest limits.** Screening measures geometry, never luminance — a figure
that clears here has not been shown to be safe, only not to fail on the axes that
can be measured without knowing the display. And several figures are shaped by
module constants rather than call arguments; the sweep sets and restores those,
which is legitimate for an offline search and is the reason this is a tool and
not part of the renderer.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import sys
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import NotRequired, TypedDict

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

import fluctara.cymatics.fields as fields  # noqa: E402
from fluctara.cymatics.parameter_space import (  # noqa: E402
    FIGURE_PARAMETER_SPACES,
    FigureParameterSpace,
    ParameterBinding,
    ParameterPoint,
    ParameterValue,
    parameter_points,
)
from fluctara.visualization.photosensitivity import screen_cycle  # noqa: E402

REPORT_PATH = REPO / "operations/catalogue/figure_safe_regions.json"

#: Horizontal field of view, in degrees, for geometries a buyer plausibly uses.
#:
#: Larger means the frame fills more of the visual field, which means *fewer*
#: cycles per degree. So the risk runs in both directions: a coarse figure is
#: most dangerous on the television across a room, a fine one in the hand.
VIEWING_GEOMETRIES: dict[str, float] = {
    "phone in hand": 60.0,
    "phone at arm's length": 40.6,
    "laptop at a desk": 30.0,
    "television across a room": 20.0,
}

SWEEP_RESOLUTION = 192


class GeometryVerdict(TypedDict):
    """JSON representation of one viewing geometry's screening result."""

    passes: bool
    lit_fraction: float
    stripe_pairs: int
    area_swing: float
    in_band: float
    concerns: list[str]


class EvaluationResult(TypedDict):
    """JSON representation of one built or rejected parameter point."""

    built: bool
    reason: NotRequired[str]
    geometries: dict[str, GeometryVerdict]
    safe_everywhere: NotRequired[bool]
    safe_at: NotRequired[list[str]]


class PointResult(EvaluationResult):
    """One parameter point together with its screening result."""

    parameters: ParameterPoint


class FigureResult(TypedDict):
    """Aggregate and point-level results for one declared figure."""

    searched: int
    safe_everywhere: int
    safe_somewhere: int
    points: list[PointResult]


class SweepReport(TypedDict):
    """Versioned safe-region report emitted by the sweep."""

    schema_id: str
    resolution: int
    aspect: float
    geometries: dict[str, float]
    figures: dict[str, FigureResult]


class FigureSweepError(RuntimeError):
    """The declared sweep registry cannot be applied to the field builders."""


MODULE_PARAMETER_NAMES = frozenset(
    {
        "SPIRAL_WIND",
        "SPIRAL_ARMS",
        "SPIRAL_CORE",
        "TUNNEL_TURNS",
        "TUNNEL_LOG_OFFSET",
    }
)


def _module_constant(name: str) -> ParameterValue:
    """Return one supported numeric field constant or fail closed."""

    if name not in MODULE_PARAMETER_NAMES:
        raise FigureSweepError(f"unsupported module parameter {name!r}")
    value: object = getattr(fields, name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FigureSweepError(f"module parameter {name!r} is not numeric")
    return value


@contextlib.contextmanager
def module_constants(values: Mapping[str, ParameterValue]) -> Iterator[None]:
    """Set module-level figure constants for one build, then put them back."""

    original = {name: _module_constant(name) for name in values}
    try:
        for name, value in values.items():
            setattr(fields, name, value)
        yield
    finally:
        for name, value in original.items():
            setattr(fields, name, value)


def evaluate(
    space: FigureParameterSpace,
    point: ParameterPoint,
    aspect: float,
) -> EvaluationResult:
    """Screen one parameter point at every viewing geometry."""

    constant_names = {
        axis.name for axis in space.axes if axis.binding is ParameterBinding.MODULE_CONSTANT
    }
    constants = {k: v for k, v in point.items() if k in constant_names}
    call = {k: v for k, v in point.items() if k not in constant_names}
    try:
        builder = fields.FIELD_BUILDERS[space.figure]
    except KeyError as error:
        raise FigureSweepError(f"no field builder declared for {space.figure!r}") from error

    verdicts: dict[str, GeometryVerdict] = {}
    with module_constants(constants):
        try:
            pair = builder(resolution=SWEEP_RESOLUTION, aspect=aspect, **call)
        except fields.FieldError as error:
            return {"built": False, "reason": str(error), "geometries": {}}
        for label, degrees in VIEWING_GEOMETRIES.items():
            screening = screen_cycle(pair, degrees_across=degrees)
            verdicts[label] = {
                "passes": screening.passes,
                "lit_fraction": round(screening.lit_fraction, 4),
                "stripe_pairs": screening.stripe_pairs,
                "area_swing": round(screening.area_swing, 3),
                "in_band": round(screening.fraction_in_provocative_band, 3),
                "concerns": list(screening.concerns),
            }
    passing = [label for label, v in verdicts.items() if v["passes"]]
    return {
        "built": True,
        "geometries": verdicts,
        "safe_everywhere": len(passing) == len(VIEWING_GEOMETRIES),
        "safe_at": passing,
    }


def sweep(aspect: float) -> SweepReport:
    """Search every figure's parameter space and return the safe regions."""

    report: SweepReport = {
        "schema_id": "fluctara.figure-safe-regions.v1",
        "resolution": SWEEP_RESOLUTION,
        "aspect": aspect,
        "geometries": VIEWING_GEOMETRIES,
        "figures": {},
    }
    for space in FIGURE_PARAMETER_SPACES:
        points: list[PointResult] = []
        for point in parameter_points(space):
            outcome = evaluate(space, point, aspect)
            result = PointResult(parameters=point, **outcome)
            points.append(result)
        everywhere = [p for p in points if p.get("safe_everywhere")]
        somewhere = [p for p in points if p.get("safe_at") and not p.get("safe_everywhere")]
        report["figures"][space.figure] = {
            "searched": len(points),
            "safe_everywhere": len(everywhere),
            "safe_somewhere": len(somewhere),
            "points": points,
        }
        print(
            f"  {space.figure:16} {len(points):4d} points  "
            f"{len(everywhere):3d} safe at every distance  "
            f"{len(somewhere):3d} safe at some"
        )
    return report


def _positive_aspect(value: str) -> float:
    """Parse one finite positive frame aspect for ``argparse``."""

    try:
        aspect = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("aspect must be a number") from error
    if not math.isfinite(aspect) or aspect <= 0:
        raise argparse.ArgumentTypeError("aspect must be finite and positive")
    return aspect


def main(argv: Sequence[str] | None = None) -> int:
    """Command line entry point."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--aspect",
        type=_positive_aspect,
        default=16 / 9,
        help="Frame aspect ratio",
    )
    parser.add_argument("--write", action="store_true", help="Write the report to the catalogue")
    arguments = parser.parse_args(argv)

    print(
        f"sweeping at {SWEEP_RESOLUTION}px, aspect {arguments.aspect:.3f}, "
        f"{len(VIEWING_GEOMETRIES)} viewing geometries"
    )
    report = sweep(arguments.aspect)

    total = sum(f["searched"] for f in report["figures"].values())
    everywhere = sum(f["safe_everywhere"] for f in report["figures"].values())
    if arguments.write:
        REPORT_PATH.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(f"written: {REPORT_PATH.relative_to(REPO)}")
    print(f"figure-sweep: {total} parameter points, {everywhere} safe at every viewing distance")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
