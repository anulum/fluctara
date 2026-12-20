# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local candidate-mask review
"""Compare matched NIfTI masks on one physical grid using TotalSegmentator CT v2 IDs.

Confirm identity, modality and class mapping independently. Distances use the centres
of six-connected boundary voxels, not an interpolated mesh. HD95 is the larger of
the two directional 95th percentiles. No metric establishes clinical acceptability.
"""

from __future__ import annotations

import argparse
import json
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING or not __package__:
    from register_sensory_scan import nifti_grid
    from segment_sensory_ct import ORGANS
else:
    from .register_sensory_scan import nifti_grid
    from .segment_sensory_ct import ORGANS


def compare(
    reference: np.ndarray, candidate: np.ndarray, affine: np.ndarray
) -> dict[str, float | int]:
    """Measure overlap, displacement and surface discrepancies without resampling."""
    nd = import_module("scipy.ndimage")
    tree = import_module("scipy.spatial").cKDTree

    def geometry(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray, int]:
        spans = [np.flatnonzero(mask.any(axis=axes)) for axes in ((1, 2), (0, 2), (0, 1))]
        if any(not len(axis) for axis in spans):
            raise ValueError("Selected organ absent in one or both maps")
        start = np.asarray([axis[0] for axis in spans])
        crop = mask[tuple(slice(axis[0], axis[-1] + 1) for axis in spans)]
        boundary = crop & ~nd.binary_erosion(crop)
        if np.count_nonzero(boundary) > 1_000_000:
            raise ValueError("Surface exceeds review limit")
        points = (np.argwhere(boundary) + start) @ affine[:3, :3].T
        center = affine[:3, :3] @ (start + nd.center_of_mass(crop))
        return points, center, int(nd.label(crop)[1])

    a, ca, na = geometry(reference)
    b, cb, nb = geometry(candidate)
    ab = tree(a).query(b)[0]
    ba = tree(b).query(a)[0]
    return {
        "dice": 2
        * np.count_nonzero(reference & candidate)
        / float(reference.sum() + candidate.sum()),
        "centroid_mm": float(np.linalg.norm(ca - cb)),
        "hd95_mm": float(max(np.percentile(ab, 95), np.percentile(ba, 95))),
        "hausdorff_mm": float(max(ab.max(), ba.max())),
        "reference_components": na,
        "candidate_components": nb,
    }


def main() -> None:
    """Emit per-organ JSON without paths, voxel data or subject identifiers."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--organ", action="append", choices=list(ORGANS), required=True)
    parser.add_argument(
        "--assume-mm", action="store_true", help="Confirm missing units independently"
    )
    args = parser.parse_args()
    ref, affine = nifti_grid(args.reference, assume_mm=args.assume_mm, labels=True)
    pred, grid = nifti_grid(args.candidate, assume_mm=args.assume_mm, labels=True)
    if ref.shape != pred.shape or not np.allclose(affine, grid, rtol=0, atol=1e-5):
        parser.error("Mask grids differ")
    report = {
        name: compare(ref == ORGANS[name], pred == ORGANS[name], affine)
        for name in dict.fromkeys(args.organ)
    }
    print(json.dumps(report, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
