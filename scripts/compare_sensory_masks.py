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
import base64
import json
import os
import sys
import tempfile
import zlib
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING or __package__:
    from scripts.register_sensory_scan import nifti_grid
    from scripts.segment_sensory_ct import ORGANS
else:  # run as a file from scripts/
    from register_sensory_scan import nifti_grid
    from segment_sensory_ct import ORGANS


class AbsentOrganError(ValueError):
    """The selected label has no voxels in at least one volume."""


def pack_surface(indices: np.ndarray, nearest: np.ndarray) -> str:
    """Encode voxel indices and links, without image intensities or world origin."""
    if indices.max() > 65535:
        raise ValueError("Voxel index exceeds map format")
    packed = np.empty(len(indices), dtype=[("ijk", "<u2", 3), ("nearest", "<u4")])
    packed["ijk"] = indices
    packed["nearest"] = nearest
    return base64.b64encode(packed.tobytes()).decode("ascii")


class MapSizeError(ValueError):
    """The encoded HTML exceeds the requested byte budget."""


def write_map(path: Path, data: dict[str, Any], *, max_bytes: int | None = None) -> None:
    """Atomically create a private self-contained review with no patient metadata."""
    template = Path(__file__).with_name("sensory_surface_map.html").read_text(encoding="utf-8")
    encoder = json.JSONEncoder(allow_nan=False, separators=(",", ":"))
    marker = "<!--SURFACE_DATA-->"
    if template.count(marker) != 1:
        raise ValueError("Invalid surface map template")
    before, after = template.split(marker)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        temporary = Path(folder) / "map.html"
        with temporary.open("wb") as stream:
            stream.write(before.encode("utf-8"))
            # Keep only one encoded surface in memory alongside the source data.
            for part in encoder.iterencode(data):
                stream.write(part.replace("<", r"\u003c").encode("ascii"))
                if max_bytes is not None and stream.tell() > max_bytes:
                    raise MapSizeError
            stream.write(after.encode("utf-8"))
            if max_bytes is not None and stream.tell() > max_bytes:
                raise MapSizeError
        temporary.chmod(0o600)
        os.link(temporary, path)


def compare(
    reference: np.ndarray,
    candidate: np.ndarray,
    affine: np.ndarray,
    *,
    surfaces: dict[str, str] | None = None,
) -> dict[str, float | int]:
    """Measure overlap, displacement and surface discrepancies without resampling."""
    nd = import_module("scipy.ndimage")
    tree = import_module("scipy.spatial").cKDTree

    def geometry(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray, int, np.ndarray]:
        spans = [np.flatnonzero(mask.any(axis=axes)) for axes in ((1, 2), (0, 2), (0, 1))]
        if any(not len(axis) for axis in spans):
            raise AbsentOrganError("Selected organ absent in one or both maps")
        start = np.asarray([axis[0] for axis in spans])
        crop = mask[tuple(slice(axis[0], axis[-1] + 1) for axis in spans)]
        boundary = crop & ~nd.binary_erosion(crop)
        if np.count_nonzero(boundary) > 1_000_000:
            raise ValueError("Surface exceeds review limit")
        indices = np.argwhere(boundary) + start
        points = indices @ affine[:3, :3].T
        center = affine[:3, :3] @ (start + nd.center_of_mass(crop))
        return points, center, int(nd.label(crop)[1]), indices

    a, ca, na, ia = geometry(reference)
    b, cb, nb, ib = geometry(candidate)
    ab, nearest_a = tree(a).query(b)
    ba, nearest_b = tree(b).query(a)
    if surfaces is not None:
        surfaces["reference"] = pack_surface(ia, nearest_b)
        surfaces["candidate"] = pack_surface(ib, nearest_a)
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
    parser.add_argument(
        "--surface-map",
        type=Path,
        metavar="NEW.html",
        help="Private offline 3D map with both surfaces and grid indices. Keep local.",
    )
    parser.add_argument(
        "--check-viewer-limits",
        action="store_true",
        help="Require --surface-map to meet the atlas geometry and 48 MiB import limits",
    )
    parser.add_argument(
        "--require-distinct-masks",
        action="store_true",
        help="Reject matching selected organ voxels instead of warning",
    )
    args = parser.parse_args()
    if args.check_viewer_limits and not args.surface_map:
        parser.error("--check-viewer-limits requires --surface-map")
    from nibabel.filebasedimages import ImageFileError
    from nibabel.spatialimages import HeaderDataError

    path = args.surface_map
    try:
        if path and (path.suffix.lower() != ".html" or path.exists() or path.is_symlink()):
            parser.error("Expected a new .html output")
    except OSError:
        parser.error("Cannot inspect surface map destination")
    # Never include decoder or filesystem messages containing participant paths.
    invalid = (ValueError, ImageFileError, HeaderDataError, EOFError, zlib.error)
    try:
        if args.reference.samefile(args.candidate):
            parser.error("Use separate mask files for reference and candidate")
        ref, affine = nifti_grid(args.reference, assume_mm=args.assume_mm, labels=True)
        pred, grid = nifti_grid(args.candidate, assume_mm=args.assume_mm, labels=True)
    except OSError:
        parser.error("Cannot read mask input. Check both NIfTI files")
    except invalid:
        parser.error("Invalid mask input. Check integer labels, units and grid transforms")
    if ref.shape != pred.shape or not np.allclose(affine, grid, rtol=0, atol=1e-5):
        parser.error("Mask grids differ")
    basis = affine[:3, :3].tolist()
    if args.check_viewer_limits:
        # Match readReport's operation order near the determinant threshold.
        (a, b, c), (d, e, f), (g, h, i) = basis
        det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
        if abs(det) <= 1e-12 or np.any(np.abs(affine[:3, :3]) >= 10000):
            parser.error("Grid basis outside atlas import limits")
    report = {}
    organs = {}
    for name in dict.fromkeys(args.organ):
        surfaces: dict[str, str] = {}
        reference = ref == ORGANS[name]
        candidate = pred == ORGANS[name]
        if np.array_equal(reference, candidate) and reference.any():
            message = f"Identical {name} voxels. Verify independent mask provenance"
            if args.require_distinct_masks:
                parser.error(message)
            print(f"Warning: {message}", file=sys.stderr)
        try:
            report[name] = compare(
                reference,
                candidate,
                affine,
                surfaces=surfaces if path else None,
            )
        except AbsentOrganError:
            parser.error(f"{name} absent in one or both masks. Check the selected label")
        except ValueError:
            parser.error(f"Cannot compare {name}. Check surface size and geometry")
        del reference, candidate
        if path:
            if args.check_viewer_limits and report[name]["hausdorff_mm"] > 10000:
                parser.error(f"{name} Hausdorff distance exceeds the atlas limit of 10000 mm")
            organs[name] = {"metrics": report[name], **surfaces}
    try:
        result = json.dumps(report, allow_nan=False, indent=2)
    except ValueError:
        parser.error("Invalid mask metrics. Check the grid geometry")
    if path:
        try:
            write_map(
                path,
                {"basis": basis, "organs": organs},
                max_bytes=48 * 1024 * 1024 if args.check_viewer_limits else None,
            )
        except MapSizeError:
            parser.error("Surface map exceeds the atlas limit of 48 MiB. Select fewer organs")
        except OSError:
            parser.error("Cannot create surface map. Check the destination directory")
        except ValueError:
            parser.error("Invalid surface map template or data")
    print(result)


if __name__ == "__main__":
    main()
