# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline rigid registration for same-subject OBJ surfaces
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2,<3", "nibabel>=5.3,<6", "scikit-image>=0.25,<0.27", "pydicom>=3,<4"]
# ///
"""Register segmented organs to one person's skin, in millimetres.

Supply triangulated OBJ files with positive vertex indices. Both frames use
X anatomical left, Y superior and Z anterior. Use --aligned only for a common
physical frame. Otherwise --pairs takes JSON arrays "fit" and "check" of
[source_xyz, target_xyz] pairs and --tolerance-mm sets the maximum error
on every correspondence. Use distinct landmarks measured on both scans.
The rigid transform cannot compensate for changes in posture or breathing.
For a segmented CT or MRI, use uv run --script scripts/register_sensory_scan.py
skin.obj output.obj --aligned --volume scan.nii.gz --labels mask.nii.gz
--organ Heart=51 (example label only). Confirm label IDs against your source.
Alternatively pass --volume DIRECTORY with only one uncompressed classic
CT or MR series (at least three parallel single-frame slices). Provide the
segmentation separately as a NIfTI label map. The image validates the grid,
not the segmentation. DICOM axes may be reordered or reversed in the label
map if physical voxel positions match. No intensity-based segmentation or
DICOM SEG decoding is performed. The volume and mask must share a grid.
NIfTI RAS millimetres are converted
to the OBJ axes above before applying any landmark transform. Pair coordinates
must already use those OBJ axes. Confirm subject, laterality, units and pose
independently. Matching grids do not establish identity. Keep scans local.
This is a visualization tool. Never use the output to direct treatment.
"""

from __future__ import annotations

import argparse
import json
from itertools import product
from pathlib import Path

import numpy as np

ORGANS = (
    "Heart",
    "Liver",
    "LeftKidney",
    "RightKidney",
    "Spleen",
    "LeftLung",
    "RightLung",
    "Brain",
    "Bladder",
    "Spine",
)


def rigid(fit: np.ndarray, check: np.ndarray, tolerance: float) -> tuple[np.ndarray, np.ndarray]:
    """Fit a proper rotation without rescaling. Require independent validation."""
    if not 0 < tolerance < float("inf"):
        raise ValueError("Provide a finite positive tolerance in mm")
    for rows, n in ((fit, 4), (check, 1)):
        if (
            rows.ndim != 3
            or rows.shape[1:] != (2, 3)
            or len(rows) < n
            or not np.isfinite(rows).all()
        ):
            raise ValueError("Need four 3D fit pairs and at least one check pair")
    all_pairs = np.concatenate([fit, check])
    for frame in (0, 1):
        if len(np.unique(all_pairs[:, frame], axis=0)) != len(all_pairs):
            raise ValueError("Repeated landmark")
    src, dst = fit[:, 0], fit[:, 1]
    a, b = src.mean(0), dst.mean(0)
    u, s, vh = np.linalg.svd((src - a).T @ (dst - b))
    rotation = u @ vh
    if s[-1] <= s[0] * 1e-6 or np.linalg.det(rotation) < 0:
        raise ValueError("Ambiguous or mirrored registration")
    translation = b - a @ rotation
    for label, rows in (("fit", fit), ("check", check)):
        residual = np.linalg.norm(rows[:, 0] @ rotation + translation - rows[:, 1], axis=1)
        if residual.max() > tolerance:
            raise ValueError(f"{label} exceeds tolerance")
        print(f"{label} maximum error {residual.max():.4f} mm")
    return rotation, translation


def mesh(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Read only vertices and triangular faces, ignoring external resources."""
    points = []
    faces = []
    with path.open() as stream:
        for line in stream:
            parts = line.partition("#")[0].split()
            if not parts:
                continue
            if parts[0] == "v":
                points.append([float(x) for x in parts[1:4]])
            elif parts[0] == "f":
                faces.append([int(x.split("/")[0]) for x in parts[1:]])
    v = np.asarray(points)
    f = np.asarray(faces)
    if (
        not points
        or not faces
        or v.shape[1] != 3
        or f.shape[1] != 3
        or f.min() < 1
        or f.max() > len(v)
        or not np.isfinite(v).all()
    ):
        raise ValueError("Invalid triangular OBJ")
    return v, f


def dicom_grid(folder: Path) -> tuple[tuple[int, int, int], np.ndarray]:
    """Validate one classic single-frame series, retaining only its RAS grid."""
    from pydicom import dcmread
    from pydicom.errors import InvalidDicomError
    from pydicom.uid import CTImageStorage, MRImageStorage

    files = [f for f in folder.iterdir() if f.is_file() and not f.name.startswith(".")]
    if not 3 <= len(files) <= 4096:
        raise ValueError("Expected 3 to 4096 DICOM slices in a dedicated directory")
    seen = set()
    positions = []
    identity = None
    for path in files:
        if path.is_symlink() or path.stat().st_size > 64 * 1024**2:
            raise ValueError("Unsupported DICOM file")
        try:
            ds = dcmread(path)
            sop = ds.SOPInstanceUID
            if (
                ds.SOPClassUID != {"MR": MRImageStorage, "CT": CTImageStorage}.get(ds.Modality)
                or ds.file_meta.MediaStorageSOPClassUID != ds.SOPClassUID
                or ds.file_meta.MediaStorageSOPInstanceUID != sop
                or ds.file_meta.TransferSyntaxUID.is_compressed
                or int(ds.get("NumberOfFrames", 1)) != 1
                or ds.SamplesPerPixel != 1
                or ds.PhotometricInterpretation not in ("MONOCHROME1", "MONOCHROME2")
                or ds.BitsAllocated not in (8, 16)
                or ds.get("AnatomicalOrientationType", "BIPED") != "BIPED"
                or {"LOCALIZER", "MOSAIC", "SCOUT"}.intersection(ds.get("ImageType", []))
            ):
                raise ValueError("Unsupported DICOM image type")
            size = (int(ds.Columns), int(ds.Rows), len(files))
            if min(size) < 2 or max(size) > 4096 or np.prod(size) > 134_217_728:
                raise ValueError("Unsupported DICOM volume size")
            ids = (ds.StudyInstanceUID, ds.SeriesInstanceUID, ds.FrameOfReferenceUID)
            if not all(uid and uid.is_valid for uid in (*ids, sop)) or sop in seen:
                raise ValueError("Invalid or repeated DICOM identifiers")
            seen.add(sop)
            key = (
                ids,
                ds.Modality,
                ds.get("PatientID"),
                size,
                ds.BitsAllocated,
                ds.BitsStored,
                ds.PixelRepresentation,
                ds.PhotometricInterpretation,
                ds.get("TemporalPositionIdentifier"),
                ds.get("EchoNumbers"),
                ds.get("SpacingBetweenSlices"),
            )
            direction = np.asarray(ds.ImageOrientationPatient, dtype=float)
            pitch = np.asarray(ds.PixelSpacing, dtype=float)
            origin = np.asarray(ds.ImagePositionPatient, dtype=float)
            if (
                direction.shape != (6,)
                or pitch.shape != (2,)
                or origin.shape != (3,)
                or not np.isfinite(np.concatenate([direction, pitch, origin])).all()
                or np.any(pitch <= 0)
            ):
                raise ValueError("Invalid DICOM geometry")
            if identity is None:
                identity, axes, spacing = key, direction, pitch
            elif (
                key != identity
                or not np.allclose(direction, axes, rtol=0, atol=1e-6)
                or not np.allclose(pitch, spacing, rtol=0, atol=1e-6)
            ):
                raise ValueError("Mixed DICOM series or inconsistent slice geometry")
            positions.append(origin)
            expected = size[0] * size[1] * (ds.BitsAllocated // 8)
            if len(ds.PixelData) != expected + expected % 2 or ds.pixel_array.shape != size[1::-1]:
                raise ValueError("Invalid DICOM pixel data")
        except (AttributeError, InvalidDicomError, TypeError, OverflowError) as exc:
            raise ValueError("Missing or invalid DICOM fields") from exc

    # PixelSpacing is row then column. Sort on the physical normal, never filenames.
    x, y = axes.reshape(2, 3)
    if not np.allclose(axes.reshape(2, 3) @ axes.reshape(2, 3).T, np.eye(2), rtol=0, atol=1e-5):
        raise ValueError("Invalid DICOM direction cosines")
    normal = np.cross(x, y)
    normal /= np.linalg.norm(normal)
    ordered = np.array(sorted(positions, key=lambda p: float(p @ normal)))
    step = float((ordered[-1] - ordered[0]) @ normal) / (len(files) - 1)
    predicted = ordered[0] + np.arange(len(files))[:, None] * step * normal
    if (
        step <= 0
        or not np.allclose(ordered, predicted, atol=min(1e-3, step / 10), rtol=0)
        or (
            "SpacingBetweenSlices" in ds
            and not np.isclose(float(ds.SpacingBetweenSlices), step, atol=1e-3, rtol=0)
        )
    ):
        raise ValueError("Duplicate, tilted or irregular DICOM slices")
    affine = np.eye(4)
    affine[:3, :] = np.column_stack((x * spacing[1], y * spacing[0], normal * step, ordered[0]))
    affine[:2, :] *= -1  # Patient LPS to NIfTI RAS.
    return size, affine


def same_dicom_grid(
    size: tuple[int, int, int], affine: np.ndarray, shape: tuple[int, ...], transform: np.ndarray
) -> bool:
    """Allow lossless axis permutations and flips, with no interpolation."""
    mapping = np.linalg.solve(affine, transform)
    axes = np.rint(mapping[:3, :3])
    if not np.array_equal(axes.T @ axes, np.eye(3)):
        return False
    if not np.array_equal(abs(axes) @ np.array(shape), size):
        return False
    # Compare all corners in millimetres so rounding cannot accumulate unnoticed.
    corners = np.array(list(product(*[(0, n - 1) for n in shape])))
    expected = corners @ axes.T + np.where(axes.sum(axis=1) < 0, np.array(size) - 1, 0)
    delta = (corners @ transform[:3, :3].T + transform[:3, 3]) - (
        expected @ affine[:3, :3].T + affine[:3, 3]
    )
    return bool(np.max(np.linalg.norm(delta, axis=1)) <= 1e-3)


def nifti_grid(path: Path, *, assume_mm: bool, labels: bool) -> tuple[np.ndarray, np.ndarray]:
    """Read one scalar volume with explicit, unambiguous spatial geometry."""
    import nibabel as nib

    if not path.name.lower().endswith((".nii", ".nii.gz")):
        raise ValueError("Expected a single-file NIfTI volume")
    image = nib.load(str(path))
    if not isinstance(image, (nib.Nifti1Image, nib.Nifti2Image)) or len(image.shape) != 3:
        raise ValueError("Expected a 3D NIfTI volume")
    if (
        min(image.shape) < 2
        or max(image.shape) > 4096
        or np.prod(image.shape) * max(4, image.get_data_dtype().itemsize) > 536870912
    ):
        raise ValueError("Unsupported volume size")
    unit = image.header.get_xyzt_units()[0]
    if unit != "mm" and not (unit == "unknown" and assume_mm):
        raise ValueError(
            "Expected mm units. Confirm unknown units independently before --assume-mm"
        )
    sform, _ = image.get_sform(coded=True)
    qform, _ = image.get_qform(coded=True)
    if sform is None and qform is None:
        raise ValueError("Missing coded NIfTI transform")
    if sform is not None and qform is not None and not np.allclose(sform, qform, rtol=0, atol=1e-4):
        raise ValueError("Conflicting NIfTI transforms")
    affine = sform if sform is not None else qform
    if not np.isfinite(affine).all() or np.linalg.matrix_rank(affine[:3, :3]) < 3:
        raise ValueError("Invalid NIfTI transform")
    if image.get_data_dtype().kind not in ("iu" if labels else "iuf"):
        raise ValueError("Expected scalar image and integer labels")
    data = np.asarray(image.dataobj)
    if labels and (data.dtype.kind not in "iu" or data.min() < 0):
        raise ValueError("Expected unscaled nonnegative labels")
    if not np.isfinite(data).all():
        raise ValueError("Non-finite voxel")
    return data, affine


def label_surface(
    data: np.ndarray, affine: np.ndarray, label: int
) -> tuple[np.ndarray, np.ndarray]:
    """Extract the half-voxel boundary and map RAS to left, superior, anterior."""
    from skimage.measure import marching_cubes

    mask = data == label
    if not mask.any():
        raise ValueError("Missing organ label")
    # Crop without resampling or closing a truncated organ at the field edge.
    spans = [np.flatnonzero(mask.any(axis=axes)) for axes in ((1, 2), (0, 2), (0, 1))]
    if any(a[0] == 0 or a[-1] == size - 1 for a, size in zip(spans, mask.shape, strict=True)):
        raise ValueError("Organ touches volume boundary")
    start = np.array([a[0] - 1 for a in spans])
    crop = tuple(slice(a[0] - 1, a[-1] + 2) for a in spans)
    region = mask[crop]
    # Every sign change on a lattice edge contributes a surface vertex.
    if sum(np.count_nonzero(np.diff(region, axis=i)) for i in range(3)) > 250_000:
        raise ValueError("Organ exceeds viewer limits")
    points, faces, _, _ = marching_cubes(
        region, 0.5, allow_degenerate=False, gradient_direction="ascent"
    )
    ras = (points + start) @ affine[:3, :3].T + affine[:3, 3]
    if np.linalg.det(affine[:3, :3]) < 0:
        faces = faces[:, ::-1]
    return ras[:, [0, 2, 1]] * [-1, 1, 1], faces + 1


def main() -> None:
    """Write one local, millimetre-scale scan without patient identifiers."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skin", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--organ",
        action="append",
        required=True,
        metavar="Name=file.obj|label",
        help=", ".join(ORGANS),
    )
    parser.add_argument("--regional", action="store_true")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--aligned", action="store_true")
    mode.add_argument("--pairs", type=Path)
    parser.add_argument("--tolerance-mm", type=float, default=0)
    parser.add_argument("--volume", type=Path, help="NIfTI file or single-series DICOM directory")
    parser.add_argument(
        "--labels", type=Path, help="Matching NIfTI segmentation. Use --organ Name=integer"
    )
    parser.add_argument(
        "--assume-mm",
        action="store_true",
        help="Confirm independently verified mm for missing units only",
    )
    args = parser.parse_args()
    if bool(args.volume) != bool(args.labels) or (args.assume_mm and not args.volume):
        parser.error("Provide both --volume and --labels for volume input")
    label_grid = None
    used_labels: set[int] = set()
    if args.volume:
        dicom = args.volume.is_dir()
        if dicom:
            shape, affine = dicom_grid(args.volume)
        else:
            image, affine = nifti_grid(args.volume, assume_mm=args.assume_mm, labels=False)
            shape = image.shape
            del image
        label_grid, transform = nifti_grid(args.labels, assume_mm=args.assume_mm, labels=True)
        matches = (
            same_dicom_grid(shape, affine, label_grid.shape, transform)
            if dicom
            else label_grid.shape == shape and np.allclose(affine, transform, rtol=0, atol=1e-5)
        )
        if not matches:
            parser.error("Image and label grids differ")
    rotation, translation = np.eye(3), np.zeros(3)
    if args.pairs:
        data = json.loads(args.pairs.read_text())
        rotation, translation = rigid(
            np.array(data["fit"], float), np.array(data["check"], float), args.tolerance_mm
        )
    surface, tri = mesh(args.skin)
    parts = {"Region" if args.regional else "Skin": (surface, tri)}
    for item in args.organ:
        name, _, path = item.partition("=")
        if name not in ORGANS or name in parts:
            parser.error("Unknown or repeated organ")
        if label_grid is None:
            points, faces = mesh(Path(path))
        else:
            if not path.isdecimal() or int(path) < 1 or int(path) in used_labels:
                parser.error("Expected distinct positive label IDs")
            used_labels.add(int(path))
            points, faces = label_surface(label_grid, transform, int(path))
        aligned = points @ rotation + translation
        if np.any(aligned < surface.min(0)) or np.any(aligned > surface.max(0)):
            parser.error(f"{name} outside the skin bounds")
        parts[name] = (aligned, faces)
        if sum(len(v) for v, _ in parts.values()) > 250_000:
            parser.error("Scan exceeds viewer limits")
    if label_grid is not None:
        for organ in ("Kidney", "Lung"):
            left, right = "Left" + organ, "Right" + organ
            if (
                left in parts
                and right in parts
                and parts[left][0][:, 0].mean() <= parts[right][0][:, 0].mean()
            ):
                parser.error("Check left/right orientation before export")
    offset = 0
    lines = []
    if sum(len(f) for _, f in parts.values()) > 500000:
        parser.error("Too many triangles")
    for name, (v, f) in parts.items():
        lines.append("o FLUCTARA-" + name)
        lines.extend("v {:.5f} {:.5f} {:.5f}".format(*p) for p in v)
        lines.extend("f {} {} {}".format(*t) for t in f + offset)
        offset += len(v)
    output = "\n".join(lines) + "\n"
    if offset > 250000 or len(output) > 24 * 1024 * 1024:
        parser.error("Scan exceeds viewer limits")
    with args.output.open("x", encoding="ascii", newline="\n") as out:
        out.write(output)


if __name__ == "__main__":
    main()
