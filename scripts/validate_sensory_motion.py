# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline phase mask validation
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2,<3", "nibabel>=5.3,<6", "scipy>=1.13,<2"]
# ///
"""Evaluate one preselected motion fit against independently supplied phase masks.

Example: python scripts/validate_sensory_motion.py motion.json --label 2
--reference 10=ref.nii --target 50=target.nii --hold-out 5 10 --margin-mm 10
Supply integer NIfTI masks on the same physical grid and atlas landmarks
in OBJ axes (left, superior, anterior) in mm. Verify subject, coordinate frame,
phase identity and label meaning independently. Keep inputs and results private.

Each internal face between a label and another voxel contributes one midpoint.
Image edges are never closed artificially. In each direction, score only faces
at least the specified margin from the original grid edges. Match against all
observed faces in the other phase. The source and target query sets stay fixed
across models. Report the average of both directed means and the larger of the
two nearest-rank 95th percentiles. These are face-sampled distances, not
area-weighted distances, tissue correspondence or whole-organ volumes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING or __package__:
    from scripts.register_sensory_scan import (
        MotionField,
        fit_motion_field,
        landmark_document,
        motion_series_landmarks,
        nifti_grid,
    )
else:  # run as a file from scripts/
    from register_sensory_scan import (
        MotionField,
        fit_motion_field,
        landmark_document,
        motion_series_landmarks,
        nifti_grid,
    )


@dataclass
class Boundary:
    points: np.ndarray
    score: np.ndarray
    touches_edge: bool

    def summary(self) -> dict[str, Any]:
        return {
            "faces": len(self.points),
            "scored": int(self.score.sum()),
            "touches_edge": self.touches_edge,
        }


def boundary(mask: np.ndarray, affine: np.ndarray, margin: float) -> Boundary:
    """Use only real label transitions, with physical edge distances for oblique grids."""
    counts = [int(np.count_nonzero(np.diff(mask, axis=i))) for i in range(3)]
    if not 0 < sum(counts) <= 2_000_000:
        raise ValueError("Missing or oversized visible boundary")
    points = np.empty((sum(counts), 3))
    start = 0
    for i, n in enumerate(counts):
        batch = points[start : start + n]
        batch[:] = np.argwhere(np.diff(mask, axis=i))
        batch[:, i] += 0.5
        start += n
    distances = np.minimum(points + 0.5, np.array(mask.shape) - 0.5 - points)
    spacing = 1 / np.linalg.norm(np.linalg.inv(affine[:3, :3]), axis=1)
    score = (distances * spacing >= margin).all(1)
    if not score.any():
        raise ValueError("No visible boundary remains inside the margin")
    touches = any(mask.take([0, -1], axis=i).any() for i in range(3))
    ras = points @ affine[:3, :3].T + affine[:3, 3]
    return Boundary(ras[:, [0, 2, 1]] * [-1, 1, 1], score, touches)


def pair(value: str) -> tuple[str, Path]:
    phase, _, filename = value.partition("=")
    if len(phase) != 2 or not phase.isascii() or not phase.isdecimal() or not filename:
        raise argparse.ArgumentTypeError("Use PHASE=mask.nii")
    return phase, Path(filename)


def distances(tree: Any, query: np.ndarray) -> dict[str, float]:
    errors = tree.query(query)[0]
    return {
        "mean_mm": float(errors.mean()),
        "p95_mm": float(np.sort(errors)[int(np.ceil(0.95 * len(errors))) - 1]),
    }


def compare_phase(
    ref: Boundary, observed: Boundary, field: MotionField, check: np.ndarray
) -> dict[str, Any]:
    """Score the three predictions of one phase against its visible boundary.

    Parameters
    ----------
    ref, observed : Boundary
        Boundary of the label in the reference phase and in the target phase.
    field : MotionField
        Motion fitted to the landmarks of the target phase.
    check : numpy.ndarray
        Held-out landmarks in mm, shape ``(n, 2, 3)``: reference position, then target.

    Returns
    -------
    dict
        Summary of the target and, per model, the distances in mm in both directions.
    """
    tree = import_module("scipy.spatial").cKDTree
    rigid = np.empty_like(ref.points)
    predicted = np.empty_like(ref.points)
    for start in range(0, len(ref.points), 8192):
        batch = slice(start, start + 8192)
        rigid[batch], predicted[batch] = field.predict(ref.points[batch])
    target_tree = tree(observed.points)
    models = {}
    checks = [check[:, 0], *field.predict(check[:, 0])]
    for name, points, landmarks in zip(
        ("unchanged", "rigid", "rigid_plus_local"),
        (ref.points, rigid, predicted),
        checks,
        strict=True,
    ):
        forward = distances(target_tree, points[ref.score])
        reverse = distances(tree(points), observed.points[observed.score])
        models[name] = {
            "forward": forward,
            "reverse": reverse,
            "mean_mm": (forward["mean_mm"] + reverse["mean_mm"]) / 2,
            "hd95_mm": max(forward["p95_mm"], reverse["p95_mm"]),
            "held_out_mean_mm": float(np.linalg.norm(landmarks - check[:, 1], axis=1).mean()),
        }
    return {"target": observed.summary(), "models": models}


def validation_report(
    reference: str,
    label: int,
    margin: float,
    held_out: list[int],
    source: Boundary,
    phases: dict[str, Any],
) -> dict[str, Any]:
    """Put the scores of every phase under the name and version of the report format.

    Parameters
    ----------
    reference : str
        Key of the reference phase.
    label : int
        Label of the structure in the masks.
    margin : float
        Distance from the image edge, in mm, within which no boundary is scored.
    held_out : list of int
        Numbers of the landmarks kept out of the fit, counted from one.
    source : Boundary
        Boundary in the reference phase.
    phases : dict
        Result of :func:`compare_phase` for each target phase.

    Returns
    -------
    dict
        The report as ``schemas/fluctara.motion.validation.v1.schema.json`` defines it.
    """
    return {
        "schema": "fluctara.motion.validation.v1",
        "reference": reference,
        "label": label,
        "margin_mm": margin,
        "held_out": held_out,
        "source": source.summary(),
        "phases": phases,
    }


def _digest(value: object) -> str:
    """Hash compact, sorted JSON with non-finite values rejected."""
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def main(arguments: Sequence[str] | None = None) -> None:
    """Keep target masks out of training and retain poor fits in the report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("series", type=Path)
    parser.add_argument("--reference", type=pair, required=True)
    parser.add_argument("--target", type=pair, action="append", required=True)
    parser.add_argument("--label", type=int, required=True)
    parser.add_argument("--hold-out", type=int, nargs="+", required=True)
    parser.add_argument("--margin-mm", type=float, required=True)
    parser.add_argument(
        "--require-distinct-masks",
        action="store_true",
        help="Reject identical selected-label voxels across phases instead of warning",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--record-run",
        action="store_true",
        help="Emit a private replay receipt instead of the phase report",
    )
    mode.add_argument(
        "--verify-run",
        type=Path,
        metavar="RECEIPT",
        help="Emit the phase report only when inputs and results match a previous run",
    )
    args = parser.parse_args(arguments)
    if args.label <= 0 or not 0 < args.margin_mm < float("inf"):
        parser.error("Specify a positive label and a finite positive edge margin")
    from nibabel.filebasedimages import ImageFileError
    from nibabel.spatialimages import HeaderDataError

    # File and decoder exceptions can include the participant directory.
    invalid = (ValueError, RecursionError, ImageFileError, HeaderDataError, np.linalg.LinAlgError)
    try:
        _evaluate(parser, args)
    except OSError:
        parser.error("Cannot read motion input. Check the series, masks and receipt")
    except invalid:
        parser.error("Invalid motion input. Check landmarks, mask geometry, labels and receipt")


def _evaluate(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Compare the requested phases after command-line validation."""
    key, path = args.reference
    inputs = [args.reference, *args.target]
    if len(inputs) > 12 or len({phase for phase, _ in inputs}) != len(inputs):
        parser.error("Use distinct phase keys")
    if len({(p.stat().st_dev, p.stat().st_ino) for _, p in inputs}) != len(inputs):
        parser.error("Use separate mask files for every phase")
    seen: dict[bytes, str] = {}
    masks: dict[str, object] = {}
    track = args.record_run or args.verify_run is not None

    def observe(phase: str, mask: np.ndarray, grid: np.ndarray) -> Boundary:
        # Compare only the selected label on the common grid. File encoding,
        # storage layout and other labels do not identify a new observation.
        digest = hashlib.sha256(np.ascontiguousarray(mask.T)).digest()
        if track:
            masks[phase] = [mask.shape, grid.tolist(), digest.hex()]
        if digest in seen:
            message = f"Identical selected mask in phases {seen[digest]} and {phase}"
            if args.require_distinct_masks:
                parser.error(message)
            print(f"Warning: {message}. Verify phase provenance.", file=sys.stderr)
        else:
            seen[digest] = phase
        return boundary(mask, grid, args.margin_mm)

    splits, reference = motion_series_landmarks(
        args.series, [phase for phase, _ in args.target], args.hold_out
    )
    if key != reference:
        parser.error("Reference phase differs from the landmark series")

    data, affine = nifti_grid(path, assume_mm=False, labels=True)
    shape = data.shape
    ref = observe(key, data == args.label, affine)
    del data
    phases = {}
    for phase, target in args.target:
        fit, check = splits[phase]
        # Match the registered OBJ axes used by the motion exporter. External
        # landmarks can sit outside the image, but disjoint frames are invalid.
        for points in (fit[:, 0], fit[:, 1]):
            ras = points[:, [0, 2, 1]] * [-1, 1, 1]
            ijk = (ras - affine[:3, 3]) @ np.linalg.inv(affine[:3, :3]).T
            if np.any(ijk.max(0) < -0.5) or np.any(ijk.min(0) >= np.array(shape) - 0.5):
                parser.error("Landmark bounds do not overlap the mask grid")
        field = fit_motion_field(fit)
        data, transform = nifti_grid(target, assume_mm=False, labels=True)
        if data.shape != shape or not np.allclose(transform, affine, atol=1e-5, rtol=0):
            parser.error("Phase masks must share one physical grid")
        observed = observe(phase, data == args.label, transform)
        del data
        phases[phase] = compare_phase(ref, observed, field, check)
    report = validation_report(key, args.label, args.margin_mm, args.hold_out, ref, phases)
    if track:
        # Bind the evaluated arrays, without reopening inputs or retaining volumes.
        receipt = {
            "schema": "fluctara.motion.validation-receipt.v1",
            "inputs_sha256": _digest(
                {
                    "reference": key,
                    "label": args.label,
                    "margin_mm": args.margin_mm,
                    "held_out": args.hold_out,
                    "require_distinct_masks": args.require_distinct_masks,
                    "masks": masks,
                    "landmarks": {
                        phase: [fit.tolist(), check.tolist()]
                        for phase, (fit, check) in splits.items()
                    },
                }
            ),
            "report_sha256": _digest(report),
        }
        if args.record_run:
            print(json.dumps(receipt))
            return
        with args.verify_run.open("rb") as stream:
            raw = stream.read(1025)
        if len(raw) > 1024 or landmark_document(raw.decode("utf-8")) != receipt:
            parser.error("Motion inputs or report differ from the recorded run")
    print(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    main()
