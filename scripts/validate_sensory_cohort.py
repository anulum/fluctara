# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Paired landmark validation
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2,<3"]
# ///
"""Compare rigid and local motion using held-out landmark correspondences.

python scripts/validate_sensory_cohort.py pairs.json > report.json
Supply {"unit":"mm","cases":[{"reference":[[x,y,z],...],"target":[...]}]}.
Each ordered pair needs 33–10000 distinct corresponding points in physical
millimetres with consistent handedness. Verify frames, correspondence and
subject identity separately. Keep both input and aggregate output private.

Select 32 fit points using only reference geometry. Start farthest from the
centroid, then maximise minimum distance to the selected points. Input order
breaks ties. Score all remaining points, including extrapolations. A rejected
fit remains in input order. No coordinates or patient identifiers are exported.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING or not __package__:
    from register_sensory_scan import fit_motion_field, solve_pose
else:
    from .register_sensory_scan import fit_motion_field, solve_pose

FIT_COUNT = 32


def points(rows: Any) -> np.ndarray:
    """Accept only bounded numeric triples, with no duplicate landmarks."""
    if (
        not isinstance(rows, list)
        or not FIT_COUNT < len(rows) <= 10000
        or any(
            not isinstance(row, list)
            or len(row) != 3
            or any(type(x) not in (int, float) or not -10000 <= x <= 10000 for x in row)
            for row in rows
        )
    ):
        raise ValueError("Expected 33–10000 finite points within ±10000 mm")
    array = np.asarray(rows, dtype=float)
    if len(np.unique(array, axis=0)) != len(array):
        raise ValueError("Duplicate landmarks")
    return array


def scores(errors: np.ndarray) -> dict[str, float]:
    """Report Euclidean distances and nearest-rank P95 in millimetres."""
    d = np.sort(np.linalg.norm(errors, axis=1))
    return dict(
        mean=float(d.mean()),
        rms=float(np.sqrt(np.mean(d * d))),
        p95=float(d[math.ceil(0.95 * len(d)) - 1]),
        max=float(d[-1]),
    )


def evaluate(case: Any) -> dict[str, Any]:
    """Retain model refusals without substituting rigid predictions for local ones."""
    if not isinstance(case, dict) or set(case) != {"reference", "target"}:
        raise ValueError("Expected reference and target")
    x, y = points(case["reference"]), points(case["target"])
    if len(x) != len(y):
        raise ValueError("Unequal point counts")
    selected = np.zeros(len(x), dtype=bool)
    distance = np.sum((x - x.mean(0)) ** 2, axis=1)
    for i in range(FIT_COUNT):
        index = np.argmax(distance)
        selected[index] = True
        d = np.sum((x - x[index]) ** 2, axis=1)
        distance = d if i == 0 else np.minimum(distance, d)
        distance[selected] = -1
    fit = np.stack([x[selected], y[selected]], axis=1)
    result: dict[str, Any] = dict(points=len(x), status="pose", rigid=None, local=None)
    try:
        rotation, translation = solve_pose(fit)
    except ValueError as exc:
        if str(exc) != "Ambiguous or mirrored registration":
            raise
        return result
    check = x[~selected]
    target = y[~selected]
    result["rigid"] = scores(check @ rotation + translation - target)
    try:
        field = fit_motion_field(fit)
    except ValueError as exc:
        if str(exc) != "Cannot exclude folding of the motion field":
            raise
        result["status"] = "bound"
        return result
    result.update(status="ok", local=scores(field.predict(check)[1] - target))
    return result


def main() -> None:
    """Validate the entire cohort before emitting a single report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pairs", type=Path)
    args = parser.parse_args()
    try:
        with args.pairs.open("rb") as src:
            data = src.read((64 << 20) + 1)
        if len(data) > 64 << 20:
            raise ValueError("Input exceeds 64 MiB")
        document = json.loads(data)
        if (
            not isinstance(document, dict)
            or set(document) != {"unit", "cases"}
            or document["unit"] != "mm"
        ):
            raise ValueError("Expected cohort in mm")
        cases = document["cases"]
        if not isinstance(cases, list) or not 1 <= len(cases) <= 100:
            raise ValueError("Expected 1–100 pairs")
        report = dict(
            schema="fluctara.motion.cohort.v1",
            unit="mm",
            fit_count=FIT_COUNT,
            cases=[evaluate(case) for case in cases],
        )
        print(json.dumps(report, allow_nan=False))
    except (OSError, ValueError, RecursionError, np.linalg.LinAlgError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
