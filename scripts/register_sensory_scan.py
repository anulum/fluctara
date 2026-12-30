# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline rigid registration for same-subject OBJ surfaces
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2,<2.5", "scipy>=1.13,<2",
#                 "nibabel>=5.3,<6", "scikit-image>=0.25,<0.27", "pydicom>=3,<4"]
# ///
# scikit-image 0.26 assigns array.shape in marching cubes, deprecated by NumPy 2.5.
"""Register segmented organs to one person's skin, in millimetres.

Use a new output path in a private folder on a filesystem supporting hard
links. The final name appears only after the complete OBJ has been written.

Supply triangulated OBJ files with positive vertex indices. Both frames use
X anatomical left, Y superior and Z anterior. Use --aligned only for a common
physical frame. Otherwise --pairs takes JSON arrays "fit" and "check" of
[source_xyz, target_xyz] pairs and --tolerance-mm sets the maximum error
on every correspondence. Use distinct landmarks measured on both scans.
Add --stability-json with 5 to 64 fit pairs to emit an aggregate JSON report
on stdout after successful export. Example: append --stability-json > report.json
to a --pairs command. Keep reports private. Each omission must leave a
nondegenerate fit. Indices in the report start at 1 in input fit order.
Only the full fit and check residuals gate the tolerance. The omitted-point
experiments measure sensitivity to landmark choice, not clinical accuracy,
a confidence interval or a bound on sensor error. They never move the export.
The rigid transform alone cannot compensate for local motion.
For a research preview of one phase append --motion-series motion.json
--phase 50 --hold-out 1 2 3 --motion-tolerance-mm T (replace T with your
predefined positive limit). Supply a Motion across phases atlas series
in the registered skin OBJ frame, same subject and reference pose. The
program cannot verify identity or correspondence. Reserve one-based point
indices before fitting. A single rigid + local field moves skin and organs.
The Gaussian residual uses width 60 mm and regularisation 0.05. Output is
always regional with sensor estimates off. JSON on stdout compares fit and
held-out residuals and counts vertices outside the fit convex hull. These
vertices extrapolate. Interior vertices are also model predictions.
Add --motion-interior with --labels or --seg to evaluate the same forward
field at every selected voxel centre. The JSON interior report groups results by
organ and zero-based slice k on the label grid. Predicted volume sums positive
Jacobian determinants times voxel volume, including centres that move outside
the original grid (voxel edges at -0.5 and size-0.5, upper edge excluded).
Overlapping segments are reported independently. Do not sum organ volumes.
This estimates a geometric change. No intensities or labels are resampled.
Pre-existing zero-area faces are omitted and counted. A newly collapsed
face stops export. Keep reports local. Neither landmark agreement nor a smooth field validates
internal anatomy or rules out intersections of the exported mesh.
For a segmented CT or MRI, use uv run --script scripts/register_sensory_scan.py
skin.obj output.obj --aligned --volume scan.nii.gz --labels mask.nii.gz
--organ Heart=51 (example label only). Confirm label IDs against your source.
Alternatively pass --volume DIRECTORY with one classic CT or MR series (at least
three parallel single-frame slices, native or RLE Lossless). Each slice
is validated and discarded after reading its geometry. Source intensities
are not used to identify organs. Provide the
segmentation as a NIfTI label map or replace --labels with --seg mask.dcm
and use --organ Name=SegmentNumber. Use BINARY, FRACTIONAL or LABELMAP SEG
(uncompressed or RLE Lossless, one fragment per frame)
with one explicit source instance per frame and unchanged pixel geometry
only. LABELMAP accepts unsigned 8-bit or 16-bit labels, including zero.
PixelPaddingValue identifies background and cannot be exported as an organ.
Use stored segment numbers, even for PALETTE COLOR. Each voxel has one label.
For FRACTIONAL, specify --seg-threshold TYPE RATIO with the file's
PROBABILITY (presence likelihood) or OCCUPANCY (volume fraction) type.
The binary surface includes samples whose stored value divided by Maximum
Fractional Value meets or exceeds RATIO (0 < RATIO <= 1). This applies to
all selected segments. OBJ cannot preserve fractional values. Retain
the original and record the threshold. Verify segment numbers independently.
Omitted slices are treated as empty. The image validates the grid, not the segmentation.
Only NIfTI masks may reorder or reverse axes while preserving physical
voxel positions. No automatic segmentation is performed.
Invalid transform codes, spacing or handedness in a coded NIfTI frame
require review of the original header before import.
NIfTI RAS millimetres are converted to the OBJ axes above before
applying any landmark transform. Pair coordinates
must already use those OBJ axes. Confirm subject, laterality, units and pose
independently. For bilateral kidney and lung surfaces, the area-weighted
centre of the left surface must be farther along +X than the right one.
This consistency check cannot determine laterality for a single organ.
Unused vertices and zero-area triangles do not extend the skin bounds.
The bounding box is checked again at export precision. It does not prove
containment inside the skin. Matching grids do not establish identity.
Keep scans local.
This is a visualization tool. Never use the output to direct treatment.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
import tempfile
import warnings
import zlib
from collections.abc import Callable, Sequence
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from io import BufferedIOBase, StringIO
from itertools import product
from pathlib import Path
from typing import Any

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


class LandmarkInputError(ValueError):
    """A validation message written for the operator, without paths or scan values."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def landmark_document(data: str | bytes) -> dict[str, Any]:
    """Read local JSON with unique member names, including nested phase keys."""

    def distinct(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = dict(pairs)
        if len(result) != len(pairs):
            raise LandmarkInputError("Duplicate landmark document key")
        return result

    document = json.loads(data, object_pairs_hook=distinct)
    if not isinstance(document, dict):
        raise LandmarkInputError("Expected a landmark document")
    return document


def rigid_pairs(rows: Any) -> np.ndarray:
    """Reject numeric strings and booleans before NumPy can coerce them."""
    if not isinstance(rows, list) or any(
        not isinstance(pair, list)
        or len(pair) != 2
        or any(
            not isinstance(point, list)
            or len(point) != 3
            or any(type(x) not in (int, float) for x in point)
            for point in pair
        )
        for pair in rows
    ):
        raise ValueError("Expected pairs of numeric XYZ triples")
    try:
        return np.asarray(rows, dtype=float)
    except OverflowError as exc:
        raise ValueError("Coordinate exceeds floating-point range") from exc


class AmbiguousPoseError(ValueError):
    """Landmarks cannot determine a unique proper rotation."""


class MotionBoundError(ValueError):
    """The continuous field lacks a sufficient bound against folding."""


def solve_pose(fit: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Recover a proper rotation and translation from distinct correspondences."""
    src, dst = fit[:, 0], fit[:, 1]
    a, b = src.mean(0), dst.mean(0)
    u, s, vh = np.linalg.svd((src - a).T @ (dst - b))
    rotation = u @ vh
    if s[-1] <= s[0] * 1e-6 or np.linalg.det(rotation) < 0:
        raise AmbiguousPoseError("Ambiguous or mirrored registration")
    translation = b - a @ rotation
    return rotation, translation


def rigid(
    fit: np.ndarray, check: np.ndarray, tolerance: float, *, report: dict[str, Any] | None = None
) -> tuple[np.ndarray, np.ndarray]:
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
    rotation, translation = solve_pose(fit)
    for label, rows in (("fit", fit), ("check", check)):
        residual = np.linalg.norm(rows[:, 0] @ rotation + translation - rows[:, 1], axis=1)
        if not np.isfinite(residual).all() or residual.max() > tolerance:
            raise ValueError(f"{label} exceeds tolerance")
        if report is None:
            print(f"{label} maximum error {residual.max():.4f} mm")
        else:
            report[label] = {
                "count": len(rows),
                "max_mm": float(residual.max()),
                "rms_mm": float(np.sqrt(np.mean(residual**2))),
            }
    return rotation, translation


def omission_poses(fit: np.ndarray, report: dict[str, Any]) -> list[tuple[np.ndarray, np.ndarray]]:
    """Refit without each landmark. Never use check points to estimate a pose."""
    poses = []
    errors = []
    for i, (source, target) in enumerate(fit):
        try:
            rotation, translation = solve_pose(np.delete(fit, i, axis=0))
        except ValueError as exc:
            raise ValueError(f"Cannot assess stability without fit pair {i + 1}") from exc
        errors.append(float(np.linalg.norm(source @ rotation + translation - target)))
        poses.append((rotation, translation))
    report["omitted_pair_error_mm"] = errors
    return poses


def surface_stability(
    points: np.ndarray, aligned: np.ndarray, poses: list[tuple[np.ndarray, np.ndarray]]
) -> dict[str, Any]:
    """Measure displacement of corresponding vertices relative to the full pose."""
    maxima = []
    for rotation, translation in poses:
        shifts = np.linalg.norm(points @ rotation + translation - aligned, axis=1)
        maxima.append(float(shifts.max()))
    return {
        "vertices": len(points),
        "max_shift_mm_by_omission": maxima,
        "max_shift_mm": max(maxima),
        "most_influential_pair": maxima.index(max(maxima)) + 1,
    }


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


@dataclass(repr=False)
class SourceSeries:
    """Source geometry and private identifiers used only for matching SEG frames."""

    shape: tuple[int, int, int]
    affine: np.ndarray
    study: str
    series: str
    frame: str
    patient: str | None
    sop_class: str
    slices: dict[str, int]


@dataclass
class BinarySegments:
    """Keep sparse frames separate even when two segments share voxels."""

    pixels: np.ndarray
    frames: dict[int, dict[int, int]]

    def mask(self, segment: int, shape: tuple[int, int, int]) -> np.ndarray:
        """Expand one requested segment in source column, row, slice order."""
        if not self.frames.get(segment):
            raise ValueError("Missing DICOM segment")
        mask = np.zeros(shape, dtype=bool)
        for z, index in self.frames[segment].items():
            mask[:, :, z] = self.pixels[index].T
        return mask


@dataclass
class LabelSegments:
    """Keep a single slice index for all mutually exclusive labels."""

    pixels: np.ndarray
    slices: dict[int, int]
    labels: set[int]

    def mask(self, segment: int, shape: tuple[int, int, int]) -> np.ndarray:
        """Compare stored labels before expanding sparse slices into the source grid."""
        if segment not in self.labels:
            raise ValueError("Missing or background DICOM segment")
        mask = np.zeros(shape, dtype=bool)
        for z, index in self.slices.items():
            mask[:, :, z] = segment == self.pixels[index].T
        return mask


def segment_cutoff(ds: Any, threshold: Sequence[str] | None) -> tuple[int, int]:
    """Return sample width and inclusive stored cutoff for a native SEG."""
    if ds.SegmentationType == "BINARY":
        if threshold is not None:
            raise ValueError("Do not threshold a binary DICOM SEG")
        return 1, 1
    if ds.SegmentationType != "FRACTIONAL" or threshold is None:
        raise ValueError("Expected BINARY or FRACTIONAL SEG with --seg-threshold TYPE RATIO")
    kind, raw = threshold
    if kind not in ("PROBABILITY", "OCCUPANCY") or kind != ds.SegmentationFractionalType:
        raise ValueError("Threshold type must match PROBABILITY or OCCUPANCY in DICOM SEG")
    ratio = float(raw)
    maximum = ds.MaximumFractionalValue
    if not 0 < ratio <= 1 or not 1 <= maximum <= 255:
        raise ValueError("Invalid DICOM SEG ratio or maximum")
    # Compare normalized levels directly to avoid rounding up e.g. 0.07 * 100.
    return 8, next(i for i in range(1, maximum + 1) if i / maximum >= ratio)


def rle_plane(data: memoryview, rows: int, columns: int) -> np.ndarray:
    """Decode one PS3.5 G.3 byte plane without expanding beyond a scanline."""
    plane = bytearray(rows * columns)
    pos = written = 0
    if len(data) % 2:
        raise ValueError("Odd DICOM RLE segment length")
    for end in range(columns, len(plane) + 1, columns):
        while written < end:
            if pos >= len(data):
                raise ValueError("Truncated DICOM RLE segment")
            control = data[pos]
            pos += 1
            if control == 128:
                continue
            count = control + 1 if control < 128 else 257 - control
            size = count if control < 128 else 1
            if written + count > end or pos + size > len(data):
                raise ValueError("Invalid DICOM RLE scanline")
            if control < 128:
                plane[written : written + count] = data[pos : pos + size]
            else:
                plane[written : written + count] = bytes([data[pos]]) * count
            written += count
            pos += size
    if pos != len(data) and (pos + 1 != len(data) or data[pos] != 0):
        raise ValueError("Invalid DICOM RLE padding")
    return np.frombuffer(plane, dtype=np.uint8).reshape(rows, columns)


def rle_pixels(ds: Any, frames: int, bits: int) -> np.ndarray:
    """Validate encapsulation and decode one monochrome or indexed frame per fragment."""
    planes = 2 if bits == 16 else 1
    if (
        frames * ds.Rows * ds.Columns * planes > 128 * 1024**2
        or "PixelData" not in ds
        or not ds["PixelData"].is_undefined_length
    ):
        raise ValueError("Invalid or oversized DICOM RLE payload")
    data = memoryview(ds.PixelData)
    item = b"\xfe\xff\x00\xe0"

    def fragment(offset: int) -> memoryview:
        if offset + 8 > len(data) or data[offset : offset + 4] != item:
            raise ValueError("Missing DICOM RLE item")
        length = int.from_bytes(data[offset + 4 : offset + 8], "little")
        if length % 2 or offset + 8 + length > len(data):
            raise ValueError("Invalid DICOM RLE item length")
        return data[offset + 8 : offset + 8 + length]

    table = fragment(0)
    start = pos = 8 + len(table)
    offsets = lengths = None
    if "ExtendedOffsetTable" in ds or "ExtendedOffsetTableLengths" in ds:
        if table or any(
            len(ds.get(key, b"")) != frames * 8
            for key in ("ExtendedOffsetTable", "ExtendedOffsetTableLengths")
        ):
            raise ValueError("Invalid DICOM RLE extended tables")
        offsets = np.frombuffer(ds.ExtendedOffsetTable, dtype="<u8")
        lengths = np.frombuffer(ds.ExtendedOffsetTableLengths, dtype="<u8")
    elif table:
        if len(table) != frames * 4:
            raise ValueError("Invalid DICOM RLE basic offsets")
        offsets = np.frombuffer(table, dtype="<u4")

    pixels = np.empty((frames, ds.Rows, ds.Columns), dtype=np.uint16 if planes == 2 else np.uint8)
    for index in range(frames):
        frame = fragment(pos)
        if (
            len(frame) < 64
            or (offsets is not None and offsets[index] != pos - start)
            or (lengths is not None and lengths[index] != len(frame))
        ):
            raise ValueError("Invalid DICOM RLE frame reference")
        header = np.frombuffer(frame, dtype="<u4", count=16)
        if header[0] != planes or header[1] != 64 or header[planes + 1 :].any():
            raise ValueError("Invalid DICOM RLE frame header")
        bounds = [int(n) for n in header[1 : planes + 1]] + [len(frame)]
        for layer, (left, right) in enumerate(zip(bounds[:-1], bounds[1:], strict=True)):
            if not left < right <= len(frame):
                raise ValueError("Invalid DICOM RLE segment offsets")
            plane = rle_plane(frame[left:right], ds.Rows, ds.Columns)
            if layer == 0:
                pixels[index] = plane
            else:
                pixels[index] <<= 8
                pixels[index] |= plane
        pos += 8 + len(frame)
    if pos != len(data) or (bits == 1 and int(pixels.max()) > 1):
        raise ValueError("Unexpected DICOM RLE data or nonbinary values")
    return pixels


def read_seg(
    path: Path, source: SourceSeries, threshold: Sequence[str] | None = None
) -> BinarySegments | LabelSegments:
    """Require native or RLE segmentation frames with explicit, congruent source references."""
    from pydicom import dcmread
    from pydicom.errors import InvalidDicomError
    from pydicom.uid import RLELossless, SegmentationStorage

    def one(items: Sequence[Any]) -> Any:
        if len(items) != 1:
            raise ValueError("Expected exactly one DICOM SEG reference or geometry item")
        return items[0]

    if path.stat().st_size > 128 * 1024**2:
        raise ValueError("DICOM SEG file too large")
    try:
        ds = dcmread(path)
        labelmap = ds.SegmentationType == "LABELMAP"
        storage: str = SegmentationStorage
        if labelmap:
            # PS3.4 B.5.1.25. The UID is absent from pydicom 3.0's dictionary.
            storage = "1.2.840.10008.5.1.4.1.1.66.7"
            bits = ds.BitsAllocated
            if (
                threshold is not None
                or bits not in (8, 16)
                or ds.get("SegmentsOverlap", "NO") != "NO"
                or "PixelPaddingRangeLimit" in ds
            ):
                raise ValueError("Invalid LABELMAP encoding or threshold")
        else:
            bits, cutoff = segment_cutoff(ds, threshold)
        rle = ds.file_meta.TransferSyntaxUID == RLELossless
        frames = int(ds.NumberOfFrames)
        if (
            ds.Modality != "SEG"
            or ds.SOPClassUID != storage
            or ds.file_meta.MediaStorageSOPClassUID != storage
            or ds.file_meta.MediaStorageSOPInstanceUID != ds.SOPInstanceUID
            or (ds.file_meta.TransferSyntaxUID.is_compressed and not rle)
            or ds.SamplesPerPixel != 1
            or (
                ds.PhotometricInterpretation != "MONOCHROME2"
                and not (labelmap and ds.PhotometricInterpretation == "PALETTE COLOR")
            )
            or (ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation)
            != (bits, bits, bits - 1, 0)
            or not 1 <= frames <= 65536
            or frames * ds.Rows * ds.Columns > 134_217_728
            or (ds.Columns, ds.Rows) != source.shape[:2]
            or frames != len(ds.PerFrameFunctionalGroupsSequence)
        ):
            raise ValueError("Expected native or RLE DICOM SEG on the source grid")
        series = one(ds.ReferencedSeriesSequence)
        if (
            ds.StudyInstanceUID != source.study
            or ds.FrameOfReferenceUID != source.frame
            or series.SeriesInstanceUID != source.series
            or ds.get("PatientID") != source.patient
        ):
            raise ValueError("DICOM SEG does not match source series")
        referenced = set()
        for item in series.ReferencedInstanceSequence:
            uid = item.ReferencedSOPInstanceUID
            if (
                uid not in source.slices
                or item.ReferencedSOPClassUID != source.sop_class
                or uid in referenced
            ):
                raise ValueError("Invalid DICOM SEG source instance")
            referenced.add(uid)
        numbers = [int(item.SegmentNumber) for item in ds.SegmentSequence]
        if (
            not numbers
            or len(set(numbers)) != len(numbers)
            or min(numbers) < (0 if labelmap else 1)
        ):
            raise ValueError("Invalid DICOM segment numbers")
        indices: dict[int, dict[int, int]] = {} if labelmap else {n: {} for n in numbers}
        slices: dict[int, int] = {}
        shared = one(ds.SharedFunctionalGroupsSequence)
        for index, group in enumerate(ds.PerFrameFunctionalGroupsSequence):

            def functional(key: str, frame: Any = group) -> Any:
                values = [getattr(obj, key) for obj in (shared, frame) if key in obj]
                return one(one(values))

            if labelmap:
                if any("SegmentIdentificationSequence" in obj for obj in (shared, group)):
                    raise ValueError("Unexpected LABELMAP segment identification")
                planes = slices
            else:
                n = int(functional("SegmentIdentificationSequence").ReferencedSegmentNumber)
                if n not in indices:
                    raise ValueError("Unknown DICOM SEG segment")
                planes = indices[n]
            ref = one(functional("DerivationImageSequence").SourceImageSequence)
            uid = ref.ReferencedSOPInstanceUID
            if (
                uid not in referenced
                or ref.ReferencedSOPClassUID != source.sop_class
                or ref.get("SpatialLocationsPreserved", "YES") != "YES"
                or "ReferencedFrameNumber" in ref
            ):
                raise ValueError("Missing or incompatible DICOM SEG slice reference")
            z = source.slices[uid]
            if z in planes:
                raise ValueError("Repeated DICOM SEG frame")
            origin = np.asarray(functional("PlanePositionSequence").ImagePositionPatient, float)
            axes = np.asarray(functional("PlaneOrientationSequence").ImageOrientationPatient, float)
            pitch = np.asarray(functional("PixelMeasuresSequence").PixelSpacing, float)
            if (
                origin.shape != (3,)
                or axes.shape != (6,)
                or pitch.shape != (2,)
                or not np.all(pitch > 0)
            ):
                raise ValueError("Invalid DICOM SEG frame geometry")
            # Check all four pixel-centre corners, including the referenced slice offset.
            corners = np.array(list(product((0, ds.Columns - 1), (0, ds.Rows - 1))))
            actual = origin + (corners * pitch[::-1]) @ axes.reshape(2, 3)
            expected = (
                source.affine[:3, 3] + source.affine[:3, 2] * z + corners @ source.affine[:3, :2].T
            )
            if not np.allclose(actual * [-1, -1, 1], expected, rtol=0, atol=1e-3):
                raise ValueError("DICOM SEG frame geometry differs from its source slice")
            planes[z] = index
        if rle:
            pixels = rle_pixels(ds, frames, bits)
        else:
            byte_count = (bits * frames * ds.Rows * ds.Columns + 7) // 8
            if len(ds.PixelData) != byte_count + byte_count % 2:
                raise ValueError("Invalid DICOM SEG pixel length")
            pixels = ds.pixel_array.reshape(frames, ds.Rows, ds.Columns)
        if labelmap:
            labels = set(numbers)
            padding = ds.get("PixelPaddingValue")
            if max(numbers) >= 1 << bits or (padding is not None and padding not in labels):
                raise ValueError("Invalid LABELMAP segment or padding value")
            # Validate even unrequested segments, using at most one frame of scratch space.
            known = np.zeros(1 << bits, dtype=bool)
            known[numbers] = True
            if any(not known[frame].all() for frame in pixels):
                raise ValueError("Undeclared LABELMAP pixel value")
            if padding is not None:
                labels.remove(padding)
            return LabelSegments(pixels, slices, labels)
        if bits == 8:
            if pixels.max() > ds.MaximumFractionalValue:
                raise ValueError("DICOM SEG sample exceeds Maximum Fractional Value")
            pixels = pixels >= cutoff
        return BinarySegments(pixels, indices)
    except (AttributeError, InvalidDicomError, TypeError, OverflowError) as exc:
        raise ValueError("Missing or invalid DICOM SEG fields") from exc


def read_series(folder: Path) -> SourceSeries:
    """Validate one classic single-frame series, indexing slices by physical position."""
    from pydicom import dcmread
    from pydicom.errors import InvalidDicomError
    from pydicom.uid import CTImageStorage, MRImageStorage, RLELossless

    files = [f for f in folder.iterdir() if f.is_file() and not f.name.startswith(".")]
    if not 3 <= len(files) <= 4096:
        raise ValueError("Expected 3 to 4096 DICOM slices in a dedicated directory")
    seen = set()
    positions = {}
    identity = None
    for path in files:
        if path.is_symlink() or path.stat().st_size > 64 * 1024**2:
            raise ValueError("Unsupported DICOM file")
        try:
            ds = dcmread(path)
            syntax = ds.file_meta.TransferSyntaxUID
            sop = ds.SOPInstanceUID
            if (
                ds.SOPClassUID != {"MR": MRImageStorage, "CT": CTImageStorage}.get(ds.Modality)
                or ds.file_meta.MediaStorageSOPClassUID != ds.SOPClassUID
                or ds.file_meta.MediaStorageSOPInstanceUID != sop
                or (syntax.is_compressed and syntax != RLELossless)
                or int(ds.get("NumberOfFrames", 1)) != 1
                or ds.SamplesPerPixel != 1
                or ds.PhotometricInterpretation not in ("MONOCHROME1", "MONOCHROME2")
                or ds.BitsAllocated not in (8, 16)
                or not 1 <= ds.BitsStored <= ds.BitsAllocated
                or ds.HighBit != ds.BitsStored - 1
                or ds.PixelRepresentation not in (0, 1)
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
            positions[sop] = origin
            if syntax == RLELossless:
                # Check the entire encoded slice. The registration only consumes geometry,
                # so no sign extension, rescaling or intensity window is applied here.
                rle_pixels(ds, 1, ds.BitsAllocated)
            else:
                expected = size[0] * size[1] * (ds.BitsAllocated // 8)
                if (
                    len(ds.PixelData) != expected + expected % 2
                    or ds.pixel_array.shape != size[1::-1]
                ):
                    raise ValueError("Invalid DICOM pixel data")
        except (AttributeError, InvalidDicomError, TypeError, OverflowError) as exc:
            raise ValueError("Missing or invalid DICOM fields") from exc

    # PixelSpacing is row then column. Sort on the physical normal, never filenames.
    x, y = axes.reshape(2, 3)
    if not np.allclose(axes.reshape(2, 3) @ axes.reshape(2, 3).T, np.eye(2), rtol=0, atol=1e-5):
        raise ValueError("Invalid DICOM direction cosines")
    normal = np.cross(x, y)
    normal /= np.linalg.norm(normal)
    ordered_uids = sorted(positions, key=lambda uid: float(positions[uid] @ normal))
    ordered = np.array([positions[uid] for uid in ordered_uids])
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
    return SourceSeries(
        size,
        affine,
        *ids,
        ds.get("PatientID"),
        ds.SOPClassUID,
        {uid: i for i, uid in enumerate(ordered_uids)},
    )


def dicom_grid(folder: Path) -> tuple[tuple[int, int, int], np.ndarray]:
    """Read a classic series without retaining its private identifiers."""
    source = read_series(folder)
    return source.shape, source.affine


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
    if not path.name.lower().endswith((".nii", ".nii.gz")):
        raise ValueError("Expected a single-file NIfTI volume")
    damaged = (EOFError, zlib.error, gzip.BadGzipFile)
    try:
        with gzip.open(path, "rb") if path.suffix.lower() == ".gz" else path.open("rb") as stream:
            grid = _read_nifti(stream, assume_mm=assume_mm, labels=labels)
            # NiBabel stops at the last voxel. Gzip checks CRC and size only
            # when reading through EOF. Never drain an unexpected second volume.
            if isinstance(stream, gzip.GzipFile) and stream.read(1):
                raise ValueError("Unexpected data after compressed NIfTI volume")
            return grid
    except damaged as exc:
        raise ValueError("Damaged NIfTI compression") from exc


def _read_nifti(
    stream: BufferedIOBase, *, assume_mm: bool, labels: bool
) -> tuple[np.ndarray, np.ndarray]:
    """Select a single-file decoder without letting it repair a malformed frame."""
    import nibabel as nib

    # Normal loading can zero an invalid transform code and silently select
    # the other frame. Check the original header on the same open file first.
    prefix = stream.read(4)
    for cls in (nib.Nifti1Image, nib.Nifti2Image):
        size = cls.header_class.sizeof_hdr
        if prefix not in (size.to_bytes(4, "little"), size.to_bytes(4, "big")):
            continue
        block = prefix + stream.read(size - 4)
        if len(block) != size:
            raise ValueError("Truncated NIfTI header")
        decode_header: Callable[..., nib.Nifti1Header] = cls.header_class
        header = decode_header(block, check=False)
        if header["magic"] != header.single_magic:
            raise ValueError("Expected a single-file NIfTI volume")
        codes = nib.nifti1.xform_codes.value_set()
        if any(int(header[key]) not in codes for key in ("qform_code", "sform_code")):
            raise ValueError("Invalid NIfTI transform code")
        if header["qform_code"]:
            pixdim = header["pixdim"][:4]
            if pixdim[0] not in (-1, 1) or not np.isfinite(pixdim).all() or min(pixdim[1:]) <= 0:
                raise ValueError("Invalid NIfTI transform spacing or handedness")
        stream.seek(0)
        return _validated_grid(cls.from_stream(stream), assume_mm=assume_mm, labels=labels)
    raise ValueError("Invalid NIfTI header size")


def _validated_grid(image: Any, *, assume_mm: bool, labels: bool) -> tuple[np.ndarray, np.ndarray]:
    """Validate and materialise the volume before closing its backing stream."""
    if len(image.shape) != 3:
        raise ValueError("Expected a 3D NIfTI volume")
    # NiBabel exposes these image accessors without return annotations.
    get_dtype: Callable[[], np.dtype[Any]] = image.get_data_dtype
    get_units: Callable[[], tuple[str, str]] = image.header.get_xyzt_units
    get_sform: Callable[[bool], tuple[np.ndarray | None, int]] = image.get_sform
    get_qform: Callable[[bool], tuple[np.ndarray | None, int]] = image.get_qform
    dtype = get_dtype()
    if (
        min(image.shape) < 2
        or max(image.shape) > 4096
        or np.prod(image.shape) * max(4, dtype.itemsize) > 536870912
    ):
        raise ValueError("Unsupported volume size")
    unit = get_units()[0]
    if unit != "mm" and not (unit == "unknown" and assume_mm):
        raise ValueError(
            "Expected mm units. Confirm unknown units independently before --assume-mm"
        )
    sform, _ = get_sform(True)
    qform, _ = get_qform(True)
    affine = sform if sform is not None else qform
    if affine is None:
        raise ValueError("Missing coded NIfTI transform")
    if sform is not None and qform is not None and not np.allclose(sform, qform, rtol=0, atol=1e-4):
        raise ValueError("Conflicting NIfTI transforms")
    if not np.isfinite(affine).all() or np.linalg.matrix_rank(affine[:3, :3]) < 3:
        raise ValueError("Invalid NIfTI transform")
    if dtype.kind not in ("iu" if labels else "iuf"):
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
    extract: Callable[..., tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = marching_cubes
    points, faces, _, _ = extract(region, 0.5, allow_degenerate=False, gradient_direction="ascent")
    ras = (points + start) @ affine[:3, :3].T + affine[:3, 3]
    if np.linalg.det(affine[:3, :3]) < 0:
        faces = faces[:, ::-1]
    return ras[:, [0, 2, 1]] * [-1, 1, 1], faces + 1


def motion_landmarks(path: Path, phase: str, held: list[int]) -> tuple[np.ndarray, np.ndarray, str]:
    """Read the atlas series in its original point order and isolate the check set."""
    targets, reference = motion_series_landmarks(path, [phase], held)
    fit, check = targets[phase]
    return fit, check, reference


def motion_series_landmarks(
    path: Path, targets: Sequence[str], held: list[int]
) -> tuple[dict[str, tuple[np.ndarray, np.ndarray]], str]:
    """Split all requested phases from one bounded read with the same held-out indices."""
    limit = 256 * 1024
    with path.open("rb") as stream:
        payload = stream.read(limit + 1)
    if len(payload) > limit:
        raise ValueError("Motion series exceeds 256 KiB")
    data = landmark_document(payload.decode("utf-8"))
    if (
        set(data) != {"unit", "frame", "reference", "phases"}
        or data["unit"] != "mm"
        or data["frame"] != "common-xyz"
    ):
        raise ValueError("Expected common-xyz motion series in mm")
    phases, reference = data["phases"], data["reference"]
    if (
        not isinstance(phases, dict)
        or not 2 <= len(phases) <= 12
        or not all(k.isascii() and k.isdecimal() and len(k) == 2 for k in phases)
        or not isinstance(reference, str)
        or reference not in phases
        or not targets
        or len(set(targets)) != len(targets)
        or any(phase not in phases or phase == reference for phase in targets)
    ):
        raise ValueError("Expected distinct reference and target phases")
    clouds = {}
    for key, rows in phases.items():
        if (
            not isinstance(rows, list)
            or not 10 <= len(rows) <= 100
            or any(
                not isinstance(p, list)
                or len(p) != 3
                or any(type(x) not in (int, float) or not abs(x) <= 10000 for x in p)
                for p in rows
            )
        ):
            raise ValueError("Expected 10 to 100 finite XYZ triples")
        cloud = np.asarray(rows, dtype=float)
        if len(np.unique(cloud, axis=0)) != len(rows):
            raise ValueError("Duplicate motion point")
        clouds[key] = cloud
    n = len(clouds[reference])
    if any(len(c) != n for c in clouds.values()):
        raise ValueError("Mismatched motion point counts")
    if (
        not held
        or len(set(held)) != len(held)
        or min(held) < 1
        or max(held) > n
        or n - len(held) < 4
    ):
        raise ValueError(
            "Reserve distinct one-based check points and leave at least four fit points"
        )
    mask = np.zeros(n, dtype=bool)
    mask[np.asarray(held) - 1] = True
    splits = {}
    for phase in targets:
        pairs = np.stack([clouds[reference], clouds[phase]], axis=1)
        splits[phase] = pairs[~mask], pairs[mask]
    return splits, reference


def triangle_areas(triangles: np.ndarray) -> np.ndarray:
    """Compute the area of each triangle in a vertex batch."""
    a, b, c = triangles.transpose(1, 0, 2)
    return np.asarray(0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1))


def visible_vertices(points: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Match the viewer's frame using only vertices of nonzero-area triangles."""
    used = np.zeros(len(points), dtype=bool)
    for start in range(0, len(faces), 4096):
        indices = faces[start : start + 4096] - 1
        a, b, c = points[indices].transpose(1, 0, 2)
        visible = np.any(np.cross(b - a, c - a) != 0, axis=1)
        used[indices[visible]] = True
    if not used.any():
        raise ValueError("No usable triangles in surface")
    return points if used.all() else points[used]


def surface_bounds(points: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return extrema of the visible surface in OBJ coordinates."""
    vertices = visible_vertices(points, faces)
    return vertices.min(0), vertices.max(0)


def check_viewer_frame(
    vertices: np.ndarray,
    lower: np.ndarray,
    upper: np.ndarray,
    regional: bool,
    parser: argparse.ArgumentParser,
) -> None:
    """Mirror the registered millimetre frame checks in sensory-scan.js."""
    width, height, depth = (upper - lower) / 10
    if not (
        (10 if regional else 90) <= height <= 250
        and (10 if regional else 20) <= width <= (100 if regional else height)
        and 10 <= depth <= 65
    ):
        parser.error("Scan dimensions outside viewer limits. Check scale and orientation")
    # Include the upper endpoint in the final band, as in the browser.
    bands = np.floor((vertices[:, 1] - lower[1]) * 12 / (upper[1] - lower[1]))
    if not np.bincount(np.minimum(bands, 11).astype(np.intp), minlength=12).all():
        parser.error("Missing surface bands. Check scan coverage")


def surface_center_x(points: np.ndarray, faces: np.ndarray) -> float:
    """Compute the X coordinate of the surface centroid from one-based faces."""
    area = moment = 0.0
    for start in range(0, len(faces), 4096):
        triangles = points[faces[start : start + 4096] - 1]
        weights = triangle_areas(triangles)
        area += float(weights.sum())
        moment += float(weights @ triangles[:, :, 0].mean(axis=1))
    if not area > 0 or not np.isfinite(moment):
        raise ValueError("Cannot determine laterality from an empty or invalid surface")
    return moment / area


def check_laterality(
    parts: dict[str, tuple[np.ndarray, np.ndarray]],
    parser: argparse.ArgumentParser,
) -> None:
    """Require a resolvable leftward separation in reference and exported OBJ frames."""
    for organ in ("Kidney", "Lung"):
        left, right = "Left" + organ, "Right" + organ
        if left not in parts or right not in parts:
            continue
        centers = []
        for key in (left, right):
            points, faces = parts[key]
            centers.append(surface_center_x(points, faces))
        # One OBJ step plus the viewer's floating-point margin in millimetres.
        if not centers[0] - centers[1] > 1e-5 + 1e-9:
            parser.error(f"Check left/right orientation before export ({organ})")


MOTION_WIDTH_MM = 60.0


def motion_kernel(points: np.ndarray, src: np.ndarray) -> np.ndarray:
    """Gaussian basis shared by the surface and interior predictions."""
    delta = points[:, None, :] - src
    return np.asarray(np.exp(-np.sum(delta * delta, axis=2) / (2 * MOTION_WIDTH_MM**2)))


@dataclass
class MotionGrid:
    """Voxel indices to registered skin coordinates, with one mask in memory at a time."""

    linear: np.ndarray
    origin: np.ndarray
    labels: dict[str, int]
    mask: Callable[[int], np.ndarray]


def interior_motion(
    grid: MotionGrid,
    src: np.ndarray,
    weights: np.ndarray,
    rotation: np.ndarray,
    translation: np.ndarray,
    planes: np.ndarray,
) -> dict[str, Any]:
    """Integrate volume by midpoint quadrature without resampling or merging masks."""
    inverse = np.linalg.inv(grid.linear)
    voxel_mm3 = abs(float(np.linalg.det(grid.linear)))
    layers = {}
    for name, label in grid.labels.items():
        mask = grid.mask(label)
        limit = np.array(mask.shape) - 0.5
        slices = []
        for k in range(mask.shape[2]):
            i, j = np.nonzero(mask[:, :, k])
            if not len(i):
                continue
            total = distance_sum = peak = 0.0
            minimum, maximum = float("inf"), 0.0
            extrapolated = escaped = 0
            for start in range(0, len(i), 4096):
                p = slice(start, start + 4096)
                ijk = np.column_stack((i[p], j[p], np.full_like(i[p], k)))
                points = ijk @ grid.linear + grid.origin
                basis = motion_kernel(points, src)
                shift = points @ (rotation - np.eye(3)) + translation + basis @ weights
                # Row-vector convention: J[a,b] = d output_b / d input_a.
                jacobian = np.broadcast_to(rotation, (len(ijk), 3, 3)).copy()
                for axis in range(3):
                    delta = src[:, axis] - points[:, axis, None]
                    jacobian[:, axis, :] += ((basis * delta) @ weights) / MOTION_WIDTH_MM**2
                ratio = np.linalg.det(jacobian)
                if not np.isfinite(ratio).all() or np.any(ratio <= 0):
                    raise ValueError("Invalid interior volume change")
                total += float(ratio.sum())
                minimum = min(minimum, float(ratio.min()))
                maximum = max(maximum, float(ratio.max()))
                distances = np.linalg.norm(shift, axis=1)
                distance_sum += float(distances.sum())
                peak = max(peak, float(distances.max()))
                moved = ijk + shift @ inverse
                escaped += int(np.count_nonzero(np.any((moved < -0.5) | (moved >= limit), axis=1)))
                extrapolated += int(
                    np.count_nonzero((points @ planes[:, :3].T + planes[:, 3]).max(1) > 1e-7)
                )
            slices.append(
                dict(
                    k=k,
                    voxels=len(i),
                    outside_fit_hull=extrapolated,
                    outside_source_grid=escaped,
                    mean_shift_mm=distance_sum / len(i),
                    max_shift_mm=peak,
                    min_jacobian=minimum,
                    max_jacobian=maximum,
                    mean_jacobian=total / len(i),
                )
            )
        count = sum(row["voxels"] for row in slices)
        if not count:
            raise ValueError("Empty motion mask")
        layers[name] = {
            "label": label,
            "voxels": count,
            "outside_fit_hull": sum(row["outside_fit_hull"] for row in slices),
            "outside_source_grid": sum(row["outside_source_grid"] for row in slices),
            "reference_mm3": voxel_mm3 * count,
            "predicted_mm3": voxel_mm3
            * sum(row["mean_jacobian"] * row["voxels"] for row in slices),
            "mean_shift_mm": sum(row["mean_shift_mm"] * row["voxels"] for row in slices) / count,
            "max_shift_mm": max(row["max_shift_mm"] for row in slices),
            "min_jacobian": min(row["min_jacobian"] for row in slices),
            "max_jacobian": max(row["max_jacobian"] for row in slices),
            "slices": slices,
        }
        del mask
    return {"method": "voxel_center_forward_jacobian", "layers": layers}


@dataclass
class MotionField:
    """Pose and local residual fitted only to training landmarks."""

    src: np.ndarray
    rotation: np.ndarray
    translation: np.ndarray
    weights: np.ndarray
    bound: float

    def predict(self, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Return rigid and rigid plus local predictions in the common frame."""
        base = points @ self.rotation + self.translation
        return base, base + motion_kernel(points, self.src) @ self.weights


def spatial_motion_bound(src: np.ndarray, weights: np.ndarray, bound: float) -> float:
    """Bound the residual derivative everywhere, including outside the landmark box."""
    if not np.isfinite(bound):
        return float("inf")
    # In kernel-width units each term's derivative norm is |w| r exp(-r²/2).
    # Outside the padded box all radii exceed six, on the decreasing tail.
    centers = (src - src.min(0)) / MOTION_WIDTH_MM
    scaled = weights / MOTION_WIDTH_MM
    margin = 1e-9
    best = float(np.linalg.norm(scaled, axis=1).sum() * 6 * np.exp(-18)) + margin
    side = 0.5
    shape = np.ceil((centers.max(0) + 12) / side).astype(int)
    budget = 131072
    if not best < 1 or np.prod(shape) > budget:
        return bound
    cells = np.indices(tuple(shape)).reshape(3, -1).T
    offsets = np.indices((2, 2, 2)).reshape(3, -1).T
    while len(cells):
        vertices, ids = np.unique(
            (cells[:, None, :] + offsets).reshape(-1, 3), axis=0, return_inverse=True
        )
        budget -= len(vertices)
        if budget < 0:
            return bound
        norms = np.empty(len(vertices))
        for start in range(0, len(vertices), 1024):
            batch = slice(start, start + 1024)
            delta = centers - (vertices[batch] * side - 6)[:, None, :]
            kernel = np.exp(-0.5 * np.sum(delta * delta, axis=2))
            jacobian = (delta.transpose(0, 2, 1) * kernel[:, None, :]) @ scaled
            norms[batch] = np.linalg.norm(jacobian, ord=2, axis=(1, 2))
            if not np.all(norms[batch] < 1):
                return bound
        # The third Gaussian feature derivative along i,i,u for unit u has
        # squared norm 3 + 12*u[i]**2 <= 15. Linear interpolation of the
        # residual Jacobian costs at most sqrt(15)*bound*side²/8 per axis.
        variation = 3 * np.sqrt(15) * bound * side**2 / 8 + margin
        upper = norms[ids.reshape(-1, 8)].max(axis=1) + variation
        resolved = upper < 1
        best = max(best, float(upper[resolved].max(initial=0)))
        pending = cells[~resolved]
        if 8 * len(pending) > budget:
            return bound
        side *= 0.5
        cells = (2 * pending[:, None, :] + offsets).reshape(-1, 3)
    return best


def fit_motion_field(fit: np.ndarray) -> MotionField:
    """Build the same checked field for visualisation and mask comparisons."""
    rotation, translation = solve_pose(fit)
    src = fit[:, 0]
    residual = fit[:, 1] - (src @ rotation + translation)

    gram = motion_kernel(src, src)
    weights = np.linalg.solve(gram + 0.05 * np.eye(len(src)), residual)
    # For feature map phi of this Gaussian, ||phi(x)-phi(y)||² =
    # 2(1-K(x,y)) <= ||x-y||² / width². The linear map from features
    # to residuals has squared operator norm lambda_max(W.T K W).
    # A bound below one prevents cancellation of the rigid displacement
    # between distinct points. It cannot certify a rounded triangle mesh.
    gram_weights = weights.T @ gram @ weights
    bound = float(np.sqrt(np.linalg.eigvalsh(gram_weights)[-1]) / MOTION_WIDTH_MM)
    if bound >= 1:
        bound = spatial_motion_bound(src, weights, bound)
    if not bound < 1:
        raise MotionBoundError("Cannot exclude folding of the motion field")
    return MotionField(src, rotation, translation, weights, bound)


def deform_surfaces(
    parts: dict[str, tuple[np.ndarray, np.ndarray]],
    series: Path,
    phase: str,
    held: list[int],
    tolerance: float,
    grid: MotionGrid | None = None,
) -> dict[str, Any]:
    """Apply the atlas rigid + local field to all layers in one reference frame."""
    from importlib import import_module

    fit, check, reference = motion_landmarks(series, phase, held)
    field = fit_motion_field(fit)
    src, rotation, translation, weights = (
        field.src,
        field.rotation,
        field.translation,
        field.weights,
    )
    lower, upper = surface_bounds(*parts["Region"])
    if np.any(src.max(0) < lower) or np.any(src.min(0) > upper):
        raise ValueError("Motion fit bounds do not overlap the reference surface")
    details: dict[str, Any] = {
        "schema": "fluctara.motion.surface.v1",
        "reference": reference,
        "phase": phase,
        "held_out": held,
        "tolerance_mm": tolerance,
        "residual_lipschitz_bound": field.bound,
        "model": "rigid_plus_local",
        "scope": "regional_visualization_only",
    }
    for name, pairs in (("fit", fit), ("check", check)):
        base, predicted = field.predict(pairs[:, 0])
        errors = np.linalg.norm(predicted - pairs[:, 1], axis=1)
        if not errors.max() <= tolerance:
            raise ValueError(f"Motion {name} exceeds tolerance")
        details[name] = {
            "count": len(pairs),
            "max_mm": float(errors.max()),
            "rms_mm": float(np.sqrt(np.mean(errors**2))),
            "rigid_max_mm": float(np.linalg.norm(base - pairs[:, 1], axis=1).max()),
        }

    spatial = import_module("scipy.spatial")
    planes = np.asarray(spatial.ConvexHull(src).equations, dtype=float)
    layers = {}
    for name, (points, faces) in parts.items():
        moved = np.empty_like(points, dtype=float)
        outside = 0
        peak = 0.0
        for start in range(0, len(points), 4096):
            batch = points[start : start + 4096]
            local = motion_kernel(batch, src) @ weights
            peak = max(peak, float(np.linalg.norm(local, axis=1).max()))
            moved[start : start + len(batch)] = batch @ rotation + translation + local
            outside += int(np.count_nonzero((batch @ planes[:, :3].T + planes[:, 3]).max(1) > 1e-7))
        # Test the actual vertex precision written to the OBJ.
        moved = np.round(moved, 5)
        if not np.isfinite(moved).all():
            raise ValueError("Invalid motion coordinates")
        # Match the viewer's handling of pre-existing zero-area faces, while
        # refusing any collapse introduced by prediction or OBJ rounding.
        keep = np.empty(len(faces), dtype=bool)
        for start in range(0, len(faces), 4096):
            indices = faces[start : start + 4096] - 1
            original = triangle_areas(points[indices])
            predicted = triangle_areas(moved[indices])
            if np.any((original > 0) & (predicted == 0)):
                raise ValueError(f"Collapsed triangle in moved {name}")
            keep[start : start + len(indices)] = original > 0
        if not keep.any():
            raise ValueError(f"No usable triangles in {name}")
        if name == "Region":
            lower, upper = surface_bounds(moved, faces[keep])
        elif np.any(moved < lower) or np.any(moved > upper):
            raise ValueError(f"{name} outside moved skin bounds")
        parts[name] = (moved, faces[keep])
        layers[name] = {
            "vertices": len(points),
            "outside_fit_hull": outside,
            "omitted_zero_area_faces": int((~keep).sum()),
            "max_local_shift_mm": peak,
            "max_total_shift_mm": float(np.linalg.norm(moved - points, axis=1).max()),
        }
    if grid is not None:
        details["interior"] = interior_motion(grid, src, weights, rotation, translation, planes)
    details["layers"] = layers
    return details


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
    parser.add_argument(
        "--check-viewer-frame",
        action="store_true",
        help="Require Sensory dimensions and visible vertices in all 12 height bands",
    )
    parser.add_argument(
        "--stability-json",
        action="store_true",
        help="Print leave-one-out sensitivity. Requires 5–64 fit pairs and separate checks.",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--aligned", action="store_true")
    mode.add_argument("--pairs", type=Path)
    parser.add_argument("--tolerance-mm", type=float, default=0)
    parser.add_argument(
        "--volume",
        type=Path,
        help="NIfTI file or one classic CT/MR series (native or RLE Lossless)",
    )
    masks = parser.add_mutually_exclusive_group()
    masks.add_argument(
        "--seg", type=Path, help="Native or RLE DICOM SEG paired with --volume DIRECTORY"
    )
    parser.add_argument(
        "--seg-threshold",
        nargs=2,
        metavar=("TYPE", "RATIO"),
        help="FRACTIONAL SEG only. PROBABILITY or OCCUPANCY and inclusive ratio in (0, 1].",
    )
    masks.add_argument(
        "--labels", type=Path, help="Matching NIfTI segmentation. Use --organ Name=integer"
    )
    parser.add_argument(
        "--assume-mm",
        action="store_true",
        help="Confirm independently verified mm for missing units only",
    )
    parser.add_argument(
        "--motion-series", type=Path, help="Local atlas phase JSON in registered OBJ coordinates"
    )
    parser.add_argument("--phase", help="Two-digit target phase")
    parser.add_argument("--hold-out", type=int, nargs="+", help="One-based motion check indices")
    parser.add_argument("--motion-tolerance-mm", type=float)
    parser.add_argument(
        "--motion-interior",
        action="store_true",
        help="Include voxel-centre displacement and Jacobian statistics for segmented volumes",
    )
    # argparse can echo a private path or a malformed command-line value.
    try:
        with redirect_stderr(StringIO()):
            args = parser.parse_args()
    except SystemExit as exc:
        if exc.code == 0:
            raise
        parser.error("Invalid registration arguments. See --help")
    if args.motion_interior and not (args.motion_series and args.volume):
        parser.error("--motion-interior requires --motion-series and a segmented volume")
    motion_args = (args.motion_series, args.phase, args.hold_out, args.motion_tolerance_mm)
    if any(v is not None for v in motion_args):
        if any(v is None for v in motion_args) or not 0 < args.motion_tolerance_mm < float("inf"):
            parser.error(
                "Motion requires series, phase, held-out indices and a positive finite tolerance"
            )
        args.regional = True
    if args.stability_json and not args.pairs:
        parser.error("--stability-json requires --pairs")
    if args.seg_threshold and not args.seg:
        parser.error("--seg-threshold requires --seg")
    if bool(args.volume) != bool(args.labels or args.seg) or (args.assume_mm and not args.labels):
        parser.error("Provide --volume with --labels or --seg. --assume-mm requires NIfTI input")
    segments = None
    label_grid = None
    used_labels: dict[str, int] = {}
    if args.seg:
        if not args.volume.is_dir():
            parser.error("--seg requires a DICOM series directory")
        series = read_series(args.volume)
        segments = read_seg(args.seg, series, args.seg_threshold)
        shape, transform = series.shape, series.affine
    elif args.volume:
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
    report: dict[str, Any] | None = None
    poses = []
    if args.motion_series and args.pairs:
        report = {}
    if args.pairs:
        data = landmark_document(args.pairs.read_bytes())
        if set(data) != {"fit", "check"}:
            raise ValueError("Expected fit and check arrays")
        fit = rigid_pairs(data["fit"])
        if args.stability_json:
            if fit.ndim != 3 or not 5 <= len(fit) <= 64:
                parser.error("--stability-json requires 5 to 64 fit pairs")
            report = {
                "schema": "fluctara.registration.stability.v1",
                "method": "rigid_leave_one_out",
                "scope": "landmark_sensitivity_only",
                "tolerance_mm": args.tolerance_mm,
                "organs": {},
            }
        rotation, translation = rigid(
            fit, rigid_pairs(data["check"]), args.tolerance_mm, report=report
        )
        if args.stability_json and report is not None:
            poses = omission_poses(fit, report)
    surface, tri = mesh(args.skin)
    lower, upper = surface_bounds(surface, tri)
    parts = {"Region" if args.regional else "Skin": (surface, tri)}
    source_parts: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for item in args.organ:
        name, _, path = item.partition("=")
        if name not in ORGANS or name in parts:
            parser.error("Unknown or repeated organ")
        if label_grid is None and segments is None:
            points, faces = mesh(Path(path))
        else:
            minimum = 0 if isinstance(segments, LabelSegments) else 1
            if not path.isdecimal() or int(path) < minimum or int(path) in used_labels.values():
                parser.error(f"Expected distinct label IDs >= {minimum}")
            used_labels[name] = int(path)
            if segments is not None:
                points, faces = label_surface(segments.mask(int(path), shape), transform, 1)
            elif label_grid is not None:
                points, faces = label_surface(label_grid, transform, int(path))
            else:
                parser.error("Missing segmentation data")
        if args.pairs and name.startswith(("Left", "Right")):
            source_parts[name] = (points, faces)
        aligned = points @ rotation + translation
        if np.any(aligned < lower) or np.any(aligned > upper):
            parser.error(f"{name} outside the skin bounds")
        parts[name] = (aligned, faces)
        if args.stability_json and report is not None:
            report["organs"][name] = surface_stability(points, aligned, poses)
        if sum(len(v) for v, _ in parts.values()) > 250_000:
            parser.error("Scan exceeds viewer limits")
    if source_parts:
        check_laterality(source_parts, parser)
    check_laterality(parts, parser)
    lines = []
    if sum(len(f) for _, f in parts.values()) > 500000:
        parser.error("Too many triangles")
    if args.motion_series:
        grid = None
        if args.motion_interior:

            def organ_mask(label: int) -> np.ndarray:
                if segments is not None:
                    return segments.mask(label, shape)
                if label_grid is None:
                    raise ValueError("Missing segmentation data")
                return np.asarray(label_grid == label)

            # Match label_surface: grid to RAS, then left/superior/anterior,
            # then the independently fitted reference pose.
            frame = transform[:3, :].T[:, [0, 2, 1]] * [-1, 1, 1] @ rotation
            grid = MotionGrid(frame[:3], frame[3] + translation, used_labels, organ_mask)
        motion = deform_surfaces(
            parts, args.motion_series, args.phase, args.hold_out, args.motion_tolerance_mm, grid
        )
        if report is not None:
            motion["reference_registration"] = report
        report = motion
    if sum(len(v) for v, _ in parts.values()) > 250000:
        parser.error("Scan exceeds viewer limits")
    offset = 0
    for name, (v, f) in parts.items():
        group = f"Motion{args.phase}" if args.motion_series and name == "Region" else name
        lines.append("o FLUCTARA-" + group)
        # A narrow triangle can disappear at OBJ precision and shrink the
        # visible frame. Check the exact decimal text, including halfway cases.
        rows = ["{:.5f} {:.5f} {:.5f}".format(*p) for p in v]
        encoded = np.fromstring("\n".join(rows), sep=" ").reshape(v.shape)
        if not np.isfinite(encoded).all() or np.any(np.abs(encoded) > 1e6):
            parser.error("Scan exceeds viewer coordinate limits")
        if not offset:
            visible = visible_vertices(encoded, f)
            lower, upper = visible.min(0), visible.max(0)
            if args.check_viewer_frame:
                check_viewer_frame(visible, lower, upper, name == "Region", parser)
        else:
            lo, hi = surface_bounds(encoded, f)
            if np.any(lo < lower) or np.any(hi > upper):
                parser.error(f"{name} outside the skin bounds after OBJ rounding")
        parts[name] = (encoded, f)
        lines.extend("v " + row for row in rows)
        lines.extend("f {} {} {}".format(*t) for t in f + offset)
        offset += len(v)
    check_laterality(parts, parser)
    output = "\n".join(lines) + "\n"
    if len(output) > 24 * 1024 * 1024:
        parser.error("Scan exceeds viewer limits")
    summary = json.dumps(report, allow_nan=False) if report is not None else None
    # A truncated OBJ may still parse. Publish the closed file in a single
    # no-replace operation on the destination filesystem, like write_map.
    with tempfile.TemporaryDirectory(dir=args.output.parent) as folder:
        pending = Path(folder) / "scan.obj"
        with pending.open("x", encoding="ascii", newline="\n") as out:
            out.write(output)
            out.flush()
            os.fsync(out.fileno())
        pending.chmod(0o600)
        os.link(pending, args.output)
    if summary is not None:
        print(summary)


def _cli() -> int:
    """Publish residuals only after export. Keep file and decoder errors local."""
    invalid = (ValueError, ArithmeticError, RecursionError, np.linalg.LinAlgError)
    output = StringIO()
    try:
        # A decoder warning can quote an invalid UID before the normal
        # validation exception. Stop before export and never echo that value.
        with redirect_stdout(output), warnings.catch_warnings():
            warnings.simplefilter("error", UserWarning)
            warnings.simplefilter("error", RuntimeWarning)
            main()
    except SystemExit as exc:
        if exc.code == 0:  # --help
            sys.stdout.write(output.getvalue())
        raise
    except FileExistsError:
        message = "Output already exists. Choose a new file"
    except OSError:
        message = "Cannot read scan inputs or write the output file"
    except ImportError:
        message = "Missing registration dependency. Check the script requirements"
    except Warning:
        message = "Registration stopped on a warning. Check scan metadata and numeric values"
    except invalid:
        message = "Invalid registration data. Check geometry, landmarks and tolerances"
    except Exception:
        # Optional image decoders have their own exception hierarchies.
        print("Registration failed. Review the inputs in a private environment", file=sys.stderr)
        return 1
    else:
        sys.stdout.write(output.getvalue())
        return 0
    print(message, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(_cli())
