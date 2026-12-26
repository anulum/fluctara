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
subject identity separately. Run reversed pairs in a separate cohort.
Keep both input and aggregate output private.

The v2 protocol in schemas/fluctara.motion.pairs.v2.schema.json requires
one declared subject per pair, distinct scans and 32 preselected row indices.
Verify provenance outside this tool. Identifiers are local integer codes.

Before observing target coordinates, use --freeze-plan with a reference-only
fluctara.motion.plan.v1 document. Store the resulting receipt independently.
Use --require-plan RECEIPT with the complete v2 pairs to verify the same study
direction, batch order, reference geometry, scan codes and fit membership.
Add --record-run to save a private receipt for the completed v2 input file
and report. Use --verify-run RUN_RECEIPT with the same frozen plan to
reproduce the report. Even formatting changes to the pairs file count.
This cannot certify the date of selection or the origin of the observations.

Legacy inputs select 32 fit points using only reference geometry. Start farthest from the
centroid, then maximise minimum distance to the selected points. Input order
breaks ties. Score all remaining points, including extrapolations. A rejected
fit remains in input order. No coordinates or patient identifiers are exported.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

if not TYPE_CHECKING and not __package__:
    from register_sensory_scan import (
        AmbiguousPoseError,
        LandmarkInputError,
        MotionBoundError,
        fit_motion_field,
        landmark_document,
        solve_pose,
    )
else:
    from .register_sensory_scan import (
        AmbiguousPoseError,
        LandmarkInputError,
        MotionBoundError,
        fit_motion_field,
        landmark_document,
        solve_pose,
    )

FIT_COUNT = 32
# Keep the standalone script valid on Python 3.12 and 3.13.
_INVALID_DATA = (ValueError, RecursionError, np.linalg.LinAlgError)


def points(rows: Any) -> tuple[np.ndarray, bytes]:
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
        raise LandmarkInputError("Expected 33–10000 finite points within ±10000 mm")
    array = np.asarray(rows, dtype=float)
    ordered = np.unique(array, axis=0)
    if len(ordered) != len(array):
        raise LandmarkInputError("Duplicate landmarks")
    # Keep the original order for matching and tie breaks. Normalise signed zero
    # only in the sorted copy used for in-memory equality checks.
    ordered[ordered == 0] = 0
    return array, hashlib.sha256(ordered.tobytes()).digest()


def scores(errors: np.ndarray) -> dict[str, float]:
    """Report Euclidean distances and nearest-rank P95 in millimetres."""
    d = np.sort(np.linalg.norm(errors, axis=1))
    return dict(
        mean=float(d.mean()),
        rms=float(np.sqrt(np.mean(d * d))),
        p95=float(d[math.ceil(0.95 * len(d)) - 1]),
        max=float(d[-1]),
    )


def reference_selection(x: np.ndarray) -> np.ndarray:
    """Reproduce the original geometry-only selection for v1 input."""
    selected = np.zeros(len(x), dtype=bool)
    distance = np.sum((x - x.mean(0)) ** 2, axis=1)
    for i in range(FIT_COUNT):
        index = np.argmax(distance)
        selected[index] = True
        d = np.sum((x - x[index]) ** 2, axis=1)
        distance = d if i == 0 else np.minimum(distance, d)
        distance[selected] = -1
    return selected


def scan_codes(scan: Any, *, measured: bool) -> tuple[int, int]:
    """Allow target coordinates only at evaluation time."""
    keys = {"subject", "acquisition"}
    if measured:
        keys.add("points")
    if not isinstance(scan, dict) or set(scan) != keys:
        raise LandmarkInputError(
            "Expected subject, acquisition and points"
            if measured
            else "Planned target must contain only subject and acquisition"
        )
    subject, acquisition = scan["subject"], scan["acquisition"]
    if type(subject) is not int or not 1 <= subject <= 100:
        raise LandmarkInputError("Expected a subject code from 1 to 100")
    if type(acquisition) is not int or not 1 <= acquisition <= 200:
        raise LandmarkInputError("Expected an acquisition code from 1 to 200")
    return subject, acquisition


def declared_cases(
    document: dict[str, Any], *, planning: bool
) -> tuple[list[tuple[np.ndarray, np.ndarray, np.ndarray]], dict[str, str]]:
    """Validate the whole cohort. Only complete v2 pairs enter the evaluation batch."""
    digest = hashlib.sha256(b"fluctara.motion.plan.v1\0mm\0")
    for key in ("reference_modality", "target_modality"):
        if document[key] not in ("ct", "mri", "optical"):
            raise LandmarkInputError("Expected ct, mri or optical")
        digest.update(document[key].encode("ascii") + b"\0")
    subjects: set[int] = set()
    scans: set[int] = set()
    clouds: set[bytes] = set()
    prepared = []
    for case in document["cases"]:
        if not isinstance(case, dict) or set(case) != {"reference", "target", "fit_indices"}:
            raise LandmarkInputError("Expected reference, target and fit_indices")
        subject, first = scan_codes(case["reference"], measured=True)
        other, second = scan_codes(case["target"], measured=not planning)
        if subject != other:
            raise LandmarkInputError("Mismatched subjects within a pair")
        if subject in subjects:
            raise LandmarkInputError("Repeated subject across pairs")
        if first == second or scans.intersection((first, second)):
            raise LandmarkInputError("Repeated acquisition")
        x, source = points(case["reference"]["points"])
        if source in clouds:
            raise LandmarkInputError("Repeated landmark cloud")
        clouds.add(source)
        indices = case["fit_indices"]
        if (
            not isinstance(indices, list)
            or len(indices) != FIT_COUNT
            or any(type(i) is not int or not 0 <= i < len(x) for i in indices)
            or len(set(indices)) != FIT_COUNT
        ):
            raise LandmarkInputError("Expected 32 distinct zero-based fit indices within the pair")
        selected = np.zeros(len(x), dtype=bool)
        selected[indices] = True
        # Fixed-width fields and row count delimit the two variable arrays.
        # Bind every reference row, including held-out rows, in correspondence order.
        digest.update(struct.pack("<BBBH", subject, first, second, len(x)))
        canonical = x.astype("<f8", copy=True)
        canonical[canonical == 0] = 0
        digest.update(canonical.tobytes())
        digest.update(selected.astype("u1").tobytes())
        subjects.add(subject)
        scans.update((first, second))
        if not planning:
            y, destination = points(case["target"]["points"])
            if destination in clouds:
                raise LandmarkInputError("Repeated landmark cloud")
            if len(x) != len(y):
                raise LandmarkInputError("Unequal point counts")
            clouds.add(destination)
            prepared.append((x, y, selected))
    return prepared, {"schema": "fluctara.motion.plan-receipt.v1", "sha256": digest.hexdigest()}


def legacy_cases(cases: list[Any]) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Keep repeated follow-up observations possible for legacy pair comparisons."""
    seen: dict[frozenset[bytes], int] = {}
    prepared = []
    for case_number, case in enumerate(cases, 1):
        if not isinstance(case, dict) or set(case) != {"reference", "target"}:
            raise LandmarkInputError("Expected reference and target")
        (x, source), (y, destination) = points(case["reference"]), points(case["target"])
        if len(x) != len(y):
            raise LandmarkInputError("Unequal point counts")
        key = frozenset((source, destination))
        if key in seen:
            raise LandmarkInputError(
                f"Repeated landmark clouds in cases {seen[key]} and {case_number}"
            )
        seen[key] = case_number
        prepared.append((x, y, reference_selection(x)))
    return prepared


def evaluate(x: np.ndarray, y: np.ndarray, selected: np.ndarray) -> dict[str, Any]:
    """Retain model refusals without substituting rigid predictions for local ones."""
    fit = np.stack([x[selected], y[selected]], axis=1)
    result: dict[str, Any] = dict(points=len(x), status="pose", rigid=None, local=None)
    try:
        rotation, translation = solve_pose(fit)
    except AmbiguousPoseError:
        return result
    check = x[~selected]
    target = y[~selected]
    result["rigid"] = scores(check @ rotation + translation - target)
    try:
        field = fit_motion_field(fit)
    except MotionBoundError:
        result["status"] = "bound"
        return result
    result.update(status="ok", local=scores(field.predict(check)[1] - target))
    return result


def check_receipt(path: Path, expected: dict[str, str], message: str) -> None:
    """Compare a bounded private receipt without including its contents in errors."""
    with path.open("rb") as stream:
        raw = stream.read(1025)
    if len(raw) > 1024 or landmark_document(raw) != expected:
        raise LandmarkInputError(message)


def main() -> None:
    """Validate the entire cohort before emitting a single report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pairs", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--freeze-plan", action="store_true", help="Emit a receipt from a reference-only v1 plan"
    )
    mode.add_argument(
        "--require-plan",
        type=Path,
        metavar="RECEIPT",
        help="Check a frozen receipt before fitting v2 pairs",
    )
    replay = parser.add_mutually_exclusive_group()
    replay.add_argument(
        "--record-run", action="store_true", help="Emit a private receipt for the completed study"
    )
    replay.add_argument(
        "--verify-run",
        type=Path,
        metavar="RUN_RECEIPT",
        help="Release the report only if the completed input and results match",
    )
    args = parser.parse_args()
    if (args.record_run or args.verify_run) and not args.require_plan:
        parser.error("Recording or verifying a study requires --require-plan")
    try:
        with args.pairs.open("rb") as src:
            data = src.read((64 << 20) + 1)
        if len(data) > 64 << 20:
            raise LandmarkInputError("Input exceeds 64 MiB")
        document = landmark_document(data)
        if document.get("unit") != "mm" or "cases" not in document:
            raise LandmarkInputError("Expected cohort in mm")
        cases = document["cases"]
        if not isinstance(cases, list) or not 1 <= len(cases) <= 100:
            raise LandmarkInputError("Expected 1–100 pairs")
        report: dict[str, Any] = dict(
            schema="fluctara.motion.cohort.v1", unit="mm", fit_count=FIT_COUNT
        )
        if set(document) == {"unit", "cases"}:
            if args.freeze_plan or args.require_plan:
                raise LandmarkInputError("Legacy pairs cannot use a frozen plan")
            batch = legacy_cases(cases)
        else:
            expected = "fluctara.motion.plan.v1" if args.freeze_plan else "fluctara.motion.pairs.v2"
            if (
                set(document)
                != {"schema", "unit", "cases", "reference_modality", "target_modality"}
                or document["schema"] != expected
            ):
                raise LandmarkInputError("Unknown landmark cohort format for the selected mode")
            batch, receipt = declared_cases(document, planning=args.freeze_plan)
            if args.freeze_plan:
                print(json.dumps(receipt))
                return
            if args.require_plan:
                check_receipt(args.require_plan, receipt, "Cohort does not match the frozen plan")
            report["schema"] = "fluctara.motion.cohort.v2"
            report["reference_modality"] = document["reference_modality"]
            report["target_modality"] = document["target_modality"]
        report["cases"] = [evaluate(*pair) for pair in batch]
        output = json.dumps(report, allow_nan=False)
        if args.record_run or args.verify_run:
            # Bind the same bytes we parsed, including target rows from rejected fits.
            run = {
                "schema": "fluctara.motion.cohort-receipt.v1",
                "inputs_sha256": hashlib.sha256(data).hexdigest(),
                "report_sha256": hashlib.sha256(output.encode("ascii")).hexdigest(),
            }
            if args.record_run:
                print(json.dumps(run))
                return
            check_receipt(args.verify_run, run, "Cohort does not match the recorded run")
        print(output)
    except LandmarkInputError as exc:
        parser.error(exc.detail)
    except OSError:
        parser.error("Cannot read the cohort input or receipt")
    except _INVALID_DATA:
        parser.error("Invalid landmark data or receipt")


if __name__ == "__main__":
    main()
