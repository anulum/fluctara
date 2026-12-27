# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Same-subject registration checks
"""Exercise the local OBJ exporter, including failed registration and overwrite."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from scripts.register_sensory_scan import main

from tests.unit.sensory_contracts import contract, validate_report

SegCase = tuple[Any, Any, Path, Path]
"""SEG dataset, its pixel array, the SEG path and the preview path."""


def test_register_landmarks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Recover rotation and translation. Reject unverified or reflected frames."""
    skin = tmp_path / "skin.obj"
    organ = tmp_path / "heart.obj"
    pairs = tmp_path / "pairs.json"
    out = tmp_path / "result.obj"
    skin.write_text("v -100 -200 -100\nv 100 200 -100\nv 0 200 100\nf 1 2 3\n")
    organ.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "register",
            str(skin),
            str(out),
            "--regional",
            "--organ",
            "Heart=" + str(organ),
            "--pairs",
            str(pairs),
            "--tolerance-mm",
            "0.01",
        ],
    )
    fit = [
        [[0, 0, 0], [1, 2, 3]],
        [[1, 0, 0], [1, 3, 3]],
        [[0, 1, 0], [0, 2, 3]],
        [[0, 0, 1], [1, 2, 4]],
    ]
    check = [[[2, 2, 2], [-1, 4, 5]]]
    for rows, validation in [
        (fit, []),
        (fit, fit[:1]),
        (fit, [[[2, 2, 2], [-1, 4, 6]]]),
        (fit[:3] + [[[1, 1, 0], [0, 3, 3]]], check),
        (fit[:3] + [[[0, 0, 1], [1, 2, 2]]], check),
    ]:
        pairs.write_text(json.dumps(dict(fit=rows, check=validation)))
        with pytest.raises(ValueError):
            main()
        assert not out.exists()
    for value in (True, "1", None, 10**500):
        # A coerced True or "1" would otherwise give a perfect transform.
        invalid = dict(fit=[[[0, 0, 0], [value, 2, 3]], *fit[1:]], check=check)
        pairs.write_text(json.dumps(invalid))
        with pytest.raises(ValueError):
            main()
        assert not out.exists()
    for raw in ("[]", '{"fit":[],"fit":[],"check":[]}', '{"fit":[],"check":[],"unit":"cm"}'):
        pairs.write_text(raw)
        with pytest.raises(ValueError):
            main()
        assert not out.exists()
    contract("registration.pairs").validate(dict(fit=fit, check=check))
    pairs.write_text(json.dumps(dict(fit=fit, check=check)))
    main()
    lines = out.read_text().splitlines()
    assert lines[0] == "o FLUCTARA-Region"
    assert lines[5] == "o FLUCTARA-Heart"
    assert lines[6] == "v 1.00000 2.00000 3.00000"
    assert lines[-1] == "f 4 5 6"
    with pytest.raises(FileExistsError):
        main()


def test_nifti_registration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify reflected anisotropic voxels, independent grids and fail-closed input."""
    import numpy as np

    nib = pytest.importorskip("nibabel")
    pytest.importorskip("skimage.measure")
    skin = tmp_path / "skin.obj"
    skin.write_text("v -100 -100 -100\nv 100 100 -100\nv 0 100 100\nf 1 2 3\n")
    output = tmp_path / "scan.obj"
    image = tmp_path / "volume.nii.gz"
    mask = tmp_path / "labels.nii"
    affine = np.diag([-2.0, 3.0, 4.0, 1.0])
    affine[:3, 3] = [10, 20, 30]
    data = np.zeros((10, 10, 10), np.int16)
    data[2:5, 3:6, 4:7] = 5

    def save(path: Path, grid: np.ndarray, unit: str = "mm") -> None:
        img = nib.Nifti1Image(data, grid)
        img.header.set_xyzt_units(unit)
        nib.save(img, path)

    args = [
        "register",
        str(skin),
        str(output),
        "--aligned",
        "--organ",
        "Liver=5",
        "--volume",
        str(image),
        "--labels",
        str(mask),
    ]
    monkeypatch.setattr(sys, "argv", args)
    save(image, affine)
    save(mask, affine)
    main()
    lines = output.read_text().split("o FLUCTARA-Liver\n")[1].splitlines()
    points = np.array([list(map(float, row.split()[1:])) for row in lines if row.startswith("v ")])
    np.testing.assert_allclose(points.mean(0), [-4, 50, 32])
    np.testing.assert_allclose(np.ptp(points, axis=0), [6, 12, 9])
    a, b, c = points[
        np.array([list(map(int, row.split()[1:])) for row in lines if row.startswith("f ")]) - 4
    ].transpose(1, 0, 2)
    assert np.einsum("ij,ij->", np.cross(a, b), c) > 0
    output.unlink()
    save(mask, np.eye(4))
    with pytest.raises(SystemExit):
        main()
    save(mask, affine, "unknown")
    with pytest.raises(ValueError, match="units"):
        main()
    args.append("--assume-mm")
    main()
    output.unlink()
    save(mask, affine, "meter")
    with pytest.raises(ValueError, match="units"):
        main()
    bad = nib.load(mask)
    bad.header.set_xyzt_units("mm")
    bad.set_qform(np.eye(4), code=1)
    nib.save(bad, tmp_path / "conflict.nii")
    args[args.index(str(mask))] = str(tmp_path / "conflict.nii")
    with pytest.raises(ValueError, match="Conflicting"):
        main()
    args[args.index(str(tmp_path / "conflict.nii"))] = str(mask)
    data[0, 0, 0] = 5
    save(mask, affine)
    with pytest.raises(ValueError, match="boundary"):
        main()
    data.fill(0)
    save(mask, affine)
    with pytest.raises(ValueError, match="Missing"):
        main()
    assert not output.exists()

    # Two asymmetric bilateral masks and a held-out translation in OBJ axes.
    data[1:3, 2:4, 4:6] = 2
    data[6:8, 3:6, 5:7] = 3
    save(mask, affine)
    pairs = tmp_path / "pairs.json"
    rows = [
        [[x, y, z], [x + 1, y + 2, z + 3]]
        for x, y, z in [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (2, 3, 4)]
    ]
    pairs.write_text(json.dumps({"fit": rows[:4], "check": rows[4:]}))
    base = [
        "register",
        str(skin),
        str(output),
        "--volume",
        str(image),
        "--labels",
        str(mask),
        "--pairs",
        str(pairs),
        "--tolerance-mm",
        "0.01",
        "--organ",
        "RightKidney=2",
        "--organ",
    ]
    for label in ["LeftKidney=2", "LeftKidney=0"]:
        monkeypatch.setattr(sys, "argv", [*base, label])
        with pytest.raises(SystemExit):
            main()
    monkeypatch.setattr(sys, "argv", [*base, "LeftKidney=3"])
    main()
    left = output.read_text().split("o FLUCTARA-LeftKidney\n")[1].splitlines()
    xyz = np.array([list(map(float, row.split()[1:])) for row in left if row.startswith("v ")])
    np.testing.assert_allclose(xyz.mean(0), [4, 54, 35])
    output.unlink()
    monkeypatch.setattr(sys, "argv", [*base[:-2], "LeftKidney=2", "--organ", "RightKidney=3"])
    with pytest.raises(SystemExit):
        main()
    assert not output.exists()


def dicom_writer(folder: Path) -> Callable[..., None]:
    """Return a writer for the synthetic sagittal MR series."""
    import numpy as np

    pd = pytest.importorskip("pydicom")

    def write_slice(k: int, **fields: object) -> None:
        ds = pd.Dataset()
        ds.file_meta = pd.dataset.FileMetaDataset()
        ds.file_meta.TransferSyntaxUID = pd.uid.ExplicitVRLittleEndian
        ds.Modality = "MR"
        ds.SOPClassUID = pd.uid.MRImageStorage
        ds.SOPInstanceUID = f"2.25.{100 + k}"
        ds.StudyInstanceUID = "2.25.1"
        ds.SeriesInstanceUID = "2.25.2"
        ds.FrameOfReferenceUID = "2.25.3"
        ds.PatientID = "fixture-do-not-export"
        ds.Rows = 8
        ds.Columns = 10
        ds.SamplesPerPixel = 1
        ds.PhotometricInterpretation = "MONOCHROME2"
        ds.BitsAllocated = ds.BitsStored = 16
        ds.HighBit = 15
        ds.PixelRepresentation = 0
        ds.PixelSpacing = [2, 1.5]
        ds.ImageOrientationPatient = [0, 1, 0, 0, 0, 1]
        ds.ImagePositionPatient = [10 + 4 * k, 20, 30]
        ds.InstanceNumber = 10 - k
        ds.PixelData = np.full((8, 10), k, dtype="<u2").tobytes()
        for key, value in fields.items():
            setattr(ds, key, value)
        ds.save_as(folder / f"{10 - k}.dcm", enforce_file_format=True)

    return write_slice


def test_dicom_registration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Use real Part 10 files, sagittal slices, anisotropic voxels and a flipped mask."""
    import numpy as np

    nib = pytest.importorskip("nibabel")
    pytest.importorskip("skimage.measure")
    folder = tmp_path / "series"
    folder.mkdir()
    skin = tmp_path / "surface.obj"
    skin.write_text("v -100 -100 -100\nv 100 100 -100\nv 0 100 100\nf 1 2 3\n")
    mask = tmp_path / "labels.nii.gz"
    out = tmp_path / "result.obj"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "register",
            str(skin),
            str(out),
            "--aligned",
            "--regional",
            "--volume",
            str(folder),
            "--labels",
            str(mask),
            "--organ",
            "Heart=1",
        ],
    )

    write_slice = dicom_writer(folder)

    data = np.zeros((10, 8, 6), dtype=np.uint8)
    data[3:6, 2:5, 1:4] = 1
    affine = np.array([[0, 0, -4, -10], [-1.5, 0, 0, -20], [0, 2, 0, 30], [0, 0, 0, 1]])

    def save(shift: float) -> None:
        # Swap the first two axes and reverse the slice order without resampling.
        transform = affine[:, [1, 0, 2, 3]].copy()
        transform[:, 3] += 5 * transform[:, 2]
        transform[:, 2] *= -1
        transform[0, 3] += shift
        image = nib.Nifti1Image(data.transpose(1, 0, 2)[:, :, ::-1], transform)
        image.header.set_xyzt_units("mm")
        nib.save(image, mask)

    for k in (4, 0, 5, 1, 3, 2):
        write_slice(k)
    save(0)
    main()
    text = out.read_text()
    assert "fixture-do-not-export" not in text
    vertices = text.split("o FLUCTARA-Heart\n")[1].splitlines()
    xyz = np.array([list(map(float, row.split()[1:])) for row in vertices if row.startswith("v ")])
    np.testing.assert_allclose(xyz.mean(0), [18, 36, -26])
    np.testing.assert_allclose(np.ptp(xyz, axis=0), [12, 6, 4.5])
    out.unlink()
    save(0.1)
    with pytest.raises(SystemExit):
        main()
    save(0)
    (folder / "8.dcm").unlink()
    with pytest.raises(ValueError, match="irregular"):
        main()
    variants: list[dict[str, object]] = [
        {"ImagePositionPatient": [14, 20, 30]},
        {"ImagePositionPatient": [18, 22, 30]},
        {"ImageOrientationPatient": [0, 1, 0, 0, 1, 0]},
        {"SeriesInstanceUID": "2.25.456"},
        {"FrameOfReferenceUID": "2.25.456"},
        {"SOPInstanceUID": "2.25.101"},
        {"PatientID": "unrelated"},
        {"NumberOfFrames": 2},
        {"PixelData": b"\0\0"},
        {"PixelSpacing": [1.5, 2]},
        {"ImageType": ["ORIGINAL", "PRIMARY", "LOCALIZER"]},
    ]
    for fields in variants:
        write_slice(2, **fields)
        with pytest.raises(ValueError):
            main()
        assert not out.exists()


@pytest.fixture
def seg_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SegCase:
    """Link sparse, unordered, overlapping frames to the original MR slices."""
    import numpy as np

    pd = pytest.importorskip("pydicom")
    pytest.importorskip("skimage.measure")
    folder = tmp_path / "series"
    folder.mkdir()
    write = dicom_writer(folder)
    for z in range(6):
        write(z)
    skin = tmp_path / "surface.obj"
    skin.write_text("v -100 -100 -100\nv 100 100 -100\nv 0 100 100\nf 1 2 3\n")
    path = tmp_path / "mask.dcm"
    out = tmp_path / "result.obj"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "register",
            str(skin),
            str(out),
            "--regional",
            "--aligned",
            "--volume",
            str(folder),
            "--seg",
            str(path),
            "--organ",
            "Heart=1",
            "--organ",
            "Liver=2",
        ],
    )

    def item(**fields: object) -> Any:
        obj = pd.Dataset()
        for key, value in fields.items():
            setattr(obj, key, value)
        return obj

    ds = item(
        Modality="SEG",
        SOPClassUID=pd.uid.SegmentationStorage,
        SOPInstanceUID="2.25.999",
        StudyInstanceUID="2.25.1",
        SeriesInstanceUID="2.25.4",
        FrameOfReferenceUID="2.25.3",
        PatientID="fixture-do-not-export",
        SegmentationType="BINARY",
        SamplesPerPixel=1,
        PhotometricInterpretation="MONOCHROME2",
        Rows=8,
        Columns=10,
        BitsAllocated=1,
        BitsStored=1,
        HighBit=0,
        PixelRepresentation=0,
        NumberOfFrames=4,
    )
    ds.file_meta = pd.dataset.FileMetaDataset()
    ds.file_meta.TransferSyntaxUID = pd.uid.ExplicitVRLittleEndian
    refs = [
        item(
            ReferencedSOPClassUID=pd.uid.MRImageStorage, ReferencedSOPInstanceUID=f"2.25.{100 + i}"
        )
        for i in range(6)
    ]
    ds.ReferencedSeriesSequence = [
        item(SeriesInstanceUID="2.25.2", ReferencedInstanceSequence=refs)
    ]
    ds.SegmentSequence = [item(SegmentNumber=1), item(SegmentNumber=2)]
    ds.SharedFunctionalGroupsSequence = [
        item(
            PixelMeasuresSequence=[item(PixelSpacing=[2, 1.5])],
            PlaneOrientationSequence=[item(ImageOrientationPatient=[0, 1, 0, 0, 0, 1])],
        )
    ]
    groups = []
    pixels = np.zeros((4, 8, 10), dtype=np.uint8)
    for i, (segment, z) in enumerate([(2, 3), (1, 2), (2, 2), (1, 1)]):
        groups.append(
            item(
                SegmentIdentificationSequence=[item(ReferencedSegmentNumber=segment)],
                PlanePositionSequence=[item(ImagePositionPatient=[10 + 4 * z, 20, 30])],
                DerivationImageSequence=[item(SourceImageSequence=[refs[z]])],
            )
        )
        pixels[i, 2:5, segment : segment + 3] = 1
    ds.PerFrameFunctionalGroupsSequence = groups
    ds.PixelData = np.packbits(pixels, bitorder="little").tobytes()
    return ds, pixels, path, out


def check_rle_export(path: Path, out: Path, extended: bool) -> None:
    """Compare an independent pydicom RLE encoding with the native CLI result."""
    import pydicom as pd

    ds = pd.dcmread(path)
    ds.compress(pd.uid.RLELossless, encoding_plugin="pydicom", encapsulate_ext=extended)
    ds.save_as(path, enforce_file_format=True)
    expected = out.read_bytes()
    out.unlink()
    main()
    assert out.read_bytes() == expected


@pytest.mark.parametrize("table", ["empty", "basic", "extended"])
def test_binary_rle_registration(seg_case: SegCase, table: str) -> None:
    """Check padded one-bit samples, frame offsets and malformed RLE runs."""
    import pydicom as pd

    ds, pixels, path, out = seg_case
    ds.save_as(path, enforce_file_format=True)
    main()
    reference = out.read_bytes()
    out.unlink()
    # PS3.5 G.2 pads each single-bit sample to a byte before encoding.
    ds.PixelData = pixels.tobytes()
    ds.BitsStored = ds.BitsAllocated = 8
    ds.HighBit = 7
    ds.compress(pd.uid.RLELossless, encoding_plugin="pydicom", encapsulate_ext=table == "extended")
    ds.BitsStored = ds.BitsAllocated = 1
    ds.HighBit = 0
    if table == "empty":
        ds.PixelData = ds.PixelData[:4] + bytes(4) + ds.PixelData[8 + 4 * len(pixels) :]
    ds.save_as(path, enforce_file_format=True)
    main()
    assert out.read_bytes() == reference
    out.unlink()

    original = ds.PixelData
    header = 16 + int.from_bytes(original[4:8], "little")
    # Corrupt the plane count, first offset, an unused offset, run length or value.
    for offset, value in [(0, 2), (4, 66), (8, 1), (64, 129), (65, 2)]:
        broken = bytearray(original)
        broken[header + offset] = value
        ds.PixelData = bytes(broken)
        ds.save_as(path, enforce_file_format=True)
        with pytest.raises(ValueError, match="RLE"):
            main()
        assert not out.exists()
    ds.PixelData = original
    if table == "extended":
        ds.ExtendedOffsetTableLengths = bytes(8 * len(pixels))
    elif table == "basic":
        ds.PixelData = original[:8] + bytes(4 * len(pixels)) + original[header - 8 :]
    else:
        ds.PixelData += original[8:]
    ds.save_as(path, enforce_file_format=True)
    with pytest.raises(ValueError, match="RLE"):
        main()
    assert not out.exists()


def test_rle_literal_planes(seg_case: SegCase) -> None:
    """Decode independently built literal rows and check the final even-length pad."""
    import struct

    import pydicom as pd
    from pydicom.encaps import encapsulate

    ds, pixels, path, out = seg_case
    ds.save_as(path, enforce_file_format=True)
    main()
    reference = out.read_bytes()
    out.unlink()
    # The leading no-op makes the 88 encoded bytes odd, requiring a zero pad.
    header = struct.pack("<16I", 1, 64, *([0] * 14))
    frames = [header + b"\x80" + b"".join(b"\x09" + row.tobytes() for row in f) for f in pixels]
    ds.file_meta.TransferSyntaxUID = pd.uid.RLELossless
    ds.PixelData = encapsulate(frames)
    ds.save_as(path, enforce_file_format=True)
    main()
    assert out.read_bytes() == reference
    out.unlink()
    for tail in [frames[-1] + b"\x01", frames[-1][:-3]]:
        ds.PixelData = encapsulate([*frames[:-1], tail])
        ds.save_as(path, enforce_file_format=True)
        with pytest.raises(ValueError, match="RLE"):
            main()
        assert not out.exists()
    del ds.PixelData
    ds.save_as(path, enforce_file_format=True)
    with pytest.raises(ValueError, match="RLE"):
        main()


def test_binary_seg_registration(seg_case: SegCase) -> None:
    """Link sparse, unordered, overlapping frames to the original MR slices."""
    import numpy as np

    ds, _, path, out = seg_case
    groups = ds.PerFrameFunctionalGroupsSequence
    refs = ds.ReferencedSeriesSequence[0].ReferencedInstanceSequence
    ds.save_as(path, enforce_file_format=True)
    main()
    text = out.read_text()
    assert "fixture-do-not-export" not in text
    centres: list[tuple[str, list[float]]] = [("Heart", [16, 36, -23]), ("Liver", [20, 36, -24.5])]
    for name, center in centres:
        rows = text.split("o FLUCTARA-" + name + "\n")[1].split("o FLUCTARA-")[0].splitlines()
        points = np.array(
            [list(map(float, row.split()[1:])) for row in rows if row.startswith("v ")]
        )
        np.testing.assert_allclose(points.mean(0), center)
        np.testing.assert_allclose(np.ptp(points, axis=0), [8, 6, 4.5])
    out.unlink()
    for tag, value in [
        ("FrameOfReferenceUID", "2.25.8"),
        ("SegmentationType", "FRACTIONAL"),
        ("PatientID", "other"),
        ("PixelData", b"\x00\x00"),
        ("PerFrameFunctionalGroupsSequence", [groups[0], groups[0], *groups[2:]]),
    ]:
        original = getattr(ds, tag)
        setattr(ds, tag, value)
        ds.save_as(path, enforce_file_format=True)
        with pytest.raises(ValueError):
            main()
        assert not out.exists()
        setattr(ds, tag, original)
    groups[0].DerivationImageSequence[0].SourceImageSequence = [refs[4]]
    ds.save_as(path, enforce_file_format=True)
    with pytest.raises(ValueError, match="geometry"):
        main()
    assert not out.exists()


@pytest.mark.parametrize("kind", ["PROBABILITY", "OCCUPANCY"])
def test_fractional_seg_registration(seg_case: SegCase, kind: str) -> None:
    """Reproduce the binary surface at an inclusive cutoff on a non-255 scale."""
    ds, pixels, path, out = seg_case
    ds.save_as(path, enforce_file_format=True)
    main()
    reference = out.read_bytes()
    out.unlink()
    sys.argv.extend(["--seg-threshold", kind, "0.07"])
    with pytest.raises(ValueError, match="binary"):
        main()
    ds.SegmentationType = "FRACTIONAL"
    ds.SegmentationFractionalType = kind
    ds.MaximumFractionalValue = 100
    ds.BitsAllocated = ds.BitsStored = 8
    ds.HighBit = 7
    ds.PixelData = (pixels + 6).tobytes()
    ds.save_as(path, enforce_file_format=True)
    main()
    assert out.read_bytes() == reference
    check_rle_export(path, out, extended=False)
    out.unlink()
    ds.save_as(path, enforce_file_format=True)
    sys.argv[-1] = "0.071"
    with pytest.raises(ValueError, match="Missing organ"):
        main()
    assert not out.exists()
    for bad in ["nan", "inf", "-1", "0", "1.01"]:
        sys.argv[-1] = bad
        with pytest.raises(ValueError, match="ratio"):
            main()
    sys.argv[-1] = "0.07"
    sys.argv[-2] = "PROBABILITY" if kind == "OCCUPANCY" else "OCCUPANCY"
    with pytest.raises(ValueError, match="type"):
        main()
    sys.argv[-2] = kind
    for maximum in (0, 256, 6):
        ds.MaximumFractionalValue = maximum
        ds.save_as(path, enforce_file_format=True)
        with pytest.raises(ValueError, match="maximum|exceeds"):
            main()
    ds.MaximumFractionalValue = 100
    ds.save_as(path, enforce_file_format=True)
    del sys.argv[-3:]
    with pytest.raises(ValueError, match="seg-threshold"):
        main()
    assert not out.exists()


@pytest.mark.parametrize(("bits", "first", "second", "padding"), [(8, 9, 4, 0), (16, 0, 513, 42)])
def test_labelmap_registration(
    seg_case: SegCase, bits: int, first: int, second: int, padding: int
) -> None:
    """Match binary geometry for unordered planes, sparse IDs and explicit background."""
    import numpy as np
    import pydicom as pd

    ds, pixels, path, out = seg_case
    # Separate the two labels on their shared slice before making a binary reference.
    pixels[::2] = np.roll(pixels[::2], 3, axis=2)
    ds.PixelData = np.packbits(pixels, bitorder="little").tobytes()
    ds.save_as(path, enforce_file_format=True)
    main()
    reference = out.read_bytes()
    out.unlink()

    ds.SOPClassUID = "1.2.840.10008.5.1.4.1.1.66.7"
    ds.SegmentationType = "LABELMAP"
    ds.SegmentsOverlap = "NO"
    ds.PixelPaddingValue = padding
    ds.BitsAllocated = ds.BitsStored = bits
    ds.HighBit = bits - 1
    ds.NumberOfFrames = 3
    del ds.PerFrameFunctionalGroupsSequence[2]
    for group in ds.PerFrameFunctionalGroupsSequence:
        del group.SegmentIdentificationSequence
    ds.SegmentSequence = []
    for number in (second, padding, first):
        item = pd.Dataset()
        item.SegmentNumber = number
        ds.SegmentSequence.append(item)
    labels = np.full((3, 8, 10), padding, dtype="<u2" if bits == 16 else "u1")
    labels[0][pixels[0] == 1] = second
    labels[1][pixels[1] == 1] = first
    labels[1][pixels[2] == 1] = second
    labels[2][pixels[3] == 1] = first
    ds.PixelData = labels.tobytes()
    sys.argv[-3] = f"Heart={first}"
    sys.argv[-1] = f"Liver={second}"
    ds.save_as(path, enforce_file_format=True)
    main()
    assert out.read_bytes() == reference
    check_rle_export(path, out, extended=True)
    out.unlink()
    ds.save_as(path, enforce_file_format=True)

    sys.argv[-1] = f"Liver={padding}"
    with pytest.raises(ValueError, match="background"):
        main()
    sys.argv[-1] = f"Liver={second}"
    labels[0, 0, 0] = 99
    for tag, value in [
        ("SOPClassUID", pd.uid.SegmentationStorage),
        ("PixelData", labels.tobytes()),
        ("SegmentsOverlap", "YES"),
        ("PixelPaddingValue", 99),
        ("PerFrameFunctionalGroupsSequence", [ds.PerFrameFunctionalGroupsSequence[0]] * 3),
    ]:
        original = getattr(ds, tag)
        setattr(ds, tag, value)
        ds.save_as(path, enforce_file_format=True)
        with pytest.raises(ValueError):
            main()
        assert not out.exists()
        setattr(ds, tag, original)

    # Without explicit padding, zero remains an ordinary segment. Display colors
    # must never alter which pixels are selected, even with an all-black palette.
    del ds.PixelPaddingValue
    ds.PhotometricInterpretation = "PALETTE COLOR"
    count = max(first, second, padding) + 1
    for color in ("Red", "Green", "Blue"):
        setattr(ds, f"{color}PaletteColorLookupTableDescriptor", [count, 0, 16])
        setattr(ds, f"{color}PaletteColorLookupTableData", bytes(2 * count))
    ds.save_as(path, enforce_file_format=True)
    main()
    assert out.read_bytes() == reference
    out.unlink()
    sys.argv.extend(["--seg-threshold", "PROBABILITY", "0.5"])
    with pytest.raises(ValueError, match="LABELMAP"):
        main()
    assert not out.exists()


@pytest.mark.parametrize(("allocated", "stored", "signed"), [(8, 8, 0), (16, 12, 0), (16, 16, 1)])
def test_rle_source_registration(
    seg_case: SegCase, allocated: int, stored: int, signed: int
) -> None:
    """Preserve source references across mixed transfer syntaxes and reject broken slices."""
    import numpy as np
    import pydicom as pd

    seg, _, path, out = seg_case
    seg.save_as(path, enforce_file_format=True)
    main()
    reference = out.read_bytes()
    out.unlink()
    folder = path.parent / "series"
    for i, source in enumerate(sorted(folder.glob("*.dcm"))):
        ds = pd.dcmread(source)
        ds.BitsAllocated = allocated
        ds.BitsStored = stored
        ds.HighBit = stored - 1
        ds.PixelRepresentation = signed
        dtype = np.int16 if signed else np.uint16 if allocated == 16 else np.uint8
        samples = np.arange(80).reshape(8, 10) + i
        if signed:
            samples -= 40
        ds.PixelData = samples.astype(dtype).tobytes()
        ds["PixelData"].VR = "OB" if allocated == 8 else "OW"
        if i:
            ds.compress(
                pd.uid.RLELossless,
                encoding_plugin="pydicom",
                generate_instance_uid=False,
                encapsulate_ext=i % 2 == 0,
            )
        ds.save_as(source, enforce_file_format=True)
    main()
    assert out.read_bytes() == reference
    out.unlink()

    # Corruption on a slice outside both masks must still invalidate the series.
    target = folder / "5.dcm"
    original = pd.dcmread(target)
    for tag, value in [
        ("HighBit", stored),
        ("BitsStored", 0),
        ("PixelRepresentation", 2),
        ("PixelData", original.PixelData + original.PixelData),
        ("SOPInstanceUID", "2.25.555"),
    ]:
        ds = pd.dcmread(target)
        setattr(ds, tag, value)
        ds.save_as(target, enforce_file_format=True)
        with pytest.raises(ValueError):
            main()
        assert not out.exists()
        original.save_as(target, enforce_file_format=True)


def test_stability_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A shifted central landmark changes translation by exactly one fifth of its error."""
    skin, organ, pairs, out = (
        tmp_path / f for f in ("skin.obj", "organ.obj", "pairs.json", "scan.obj")
    )
    skin.write_text("v -100 -200 -100\nv 100 200 -100\nv 0 200 100\nf 1 2 3\n")
    organ.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    base = ["register", str(skin), str(out), "--organ", f"Heart={organ}"]
    argv = [*base, "--pairs", str(pairs), "--tolerance-mm", "0.9"]
    points = [[10, 10, 10], [10, -10, -10], [-10, 10, -10], [-10, -10, 10]]
    fit = [[q, q] for q in points] + [[[0, 0, 0], [1, 0, 0]]]
    check = [[[2, 2, 2], [2.5, 2, 2]]]
    pairs.write_text(json.dumps(dict(fit=fit, check=check)))
    monkeypatch.setattr(sys, "argv", argv)
    main()
    reference = out.read_bytes()
    out.unlink()
    assert "check maximum error 0.3000 mm" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", [*argv, "--stability-json"])
    main()
    assert reference == out.read_bytes()
    text = capsys.readouterr().out
    assert str(tmp_path) not in text
    report = json.loads(text)
    validate_report("registration.stability", report)
    assert report["fit"] == pytest.approx(dict(count=5, max_mm=0.8, rms_mm=0.4))
    assert report["check"] == pytest.approx(dict(count=1, max_mm=0.3, rms_mm=0.3))
    assert report["omitted_pair_error_mm"][4] == pytest.approx(1)
    heart = report["organs"]["Heart"]
    assert heart["vertices"] == 3
    shifts = heart["max_shift_mm_by_omission"]
    assert shifts[4] == pytest.approx(0.2)
    assert shifts[heart["most_influential_pair"] - 1] == max(shifts) == heart["max_shift_mm"]
    with pytest.raises(FileExistsError):
        main()
    out.unlink()
    # The check set cannot alter the pose or any of the omitted fits.
    pairs.write_text(json.dumps(dict(fit=fit, check=[[[2, 2, 2], [2, 2, 2]]])))
    main()
    other = json.loads(capsys.readouterr().out)
    assert other["organs"] == report["organs"]
    assert other["omitted_pair_error_mm"] == report["omitted_pair_error_mm"]
    assert other["check"]["max_mm"] == pytest.approx(0.2)
    assert out.read_bytes() == reference
    out.unlink()
    for rows, checks, error in [
        (fit[:4], check, SystemExit),
        (fit * 13, check, SystemExit),
        (fit, fit[:1], ValueError),
        (fit, [[[2, 2, 2], [4, 2, 2]]], ValueError),
        (fit[:4] + [[[0, 0, -10], [0, 0, -10]]], check, ValueError),
    ]:
        pairs.write_text(json.dumps(dict(fit=rows, check=checks)))
        with pytest.raises(error):
            main()
        assert not out.exists()
        assert not capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", [*base, "--aligned", "--stability-json"])
    with pytest.raises(SystemExit):
        main()
    assert not out.exists()


def test_motion_overlapping_segments(seg_case: SegCase, capsys: pytest.CaptureFixture[str]) -> None:
    """Count overlapping MR segments separately even when one leaves the source grid."""
    from itertools import product

    ds, _, path, out = seg_case
    ds.save_as(path, enforce_file_format=True)
    ref = list(product([-60, 60], repeat=3)) + [(0, 0, 0), (0, 1, 2)]
    # Source k runs along anatomical left, with 4 mm spacing.
    target = [[x + 12, y, z] for x, y, z in ref]
    series = out.with_name("motion.json")
    series.write_text(
        json.dumps(
            dict(unit="mm", frame="common-xyz", reference="10", phases={"10": ref, "50": target})
        )
    )
    sys.argv.extend(
        [
            "--motion-series",
            str(series),
            "--phase",
            "50",
            "--hold-out",
            "9",
            "10",
            "--motion-tolerance-mm",
            "0.01",
            "--motion-interior",
        ]
    )
    main()
    text = capsys.readouterr().out
    assert "fixture-do-not-export" not in text
    validate_report("motion.surface", json.loads(text))
    layers = json.loads(text)["interior"]["layers"]
    for name, first, escaped in [("Heart", 1, 0), ("Liver", 2, 9)]:
        organ = layers[name]
        assert organ["voxels"] == 18
        assert organ["outside_source_grid"] == escaped
        assert organ["outside_fit_hull"] == 0
        assert organ["mean_shift_mm"] == pytest.approx(12)
        assert organ["predicted_mm3"] == pytest.approx(216)
        assert [row["k"] for row in organ["slices"]] == [first, first + 1]


@pytest.mark.parametrize("organ", ["Kidney", "Lung"])
def test_bilateral_obj_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, organ: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Guard the emitted geometry against reversal, ambiguity and sampling bias."""
    skin = tmp_path / "skin.obj"
    skin.write_text("v -150 -150 -150\nv 150 150 -150\nv 0 150 150\nf 1 2 3\n")
    left, right, out = (tmp_path / name for name in ("left.obj", "right.obj", "out.obj"))
    argv = [
        "register",
        str(skin),
        str(out),
        "--aligned",
        "--regional",
        "--organ",
        f"Left{organ}={left}",
        "--organ",
        f"Right{organ}={right}",
    ]
    monkeypatch.setattr(sys, "argv", argv)

    def triangle(x: float) -> str:
        return f"v {x} 0 0\nv {x} 20 0\nv {x} 0 20\nf 1 2 3\n"

    right.write_text(triangle(0))
    for x in (-1, 0, 0.000014):
        left.write_text(triangle(x))
        with pytest.raises(SystemExit):
            main()
        assert "left/right" in capsys.readouterr().err
        assert not out.exists()
    right.write_text(triangle(1))
    left.write_text(triangle(1.00001))
    with pytest.raises(SystemExit):
        main()
    assert not out.exists()
    left.write_text(triangle(1.00002))
    main()
    out.unlink()
    right.write_text(triangle(0))
    # A tiny patch at -100 plus an unused vertex defeats a vertex mean.
    left.write_text(triangle(10) + "v -100 0 0\nv -100 1 0\nv -100 0 1\nf 4 5 6\nv -120 0 0\n")
    main()
    assert f"o FLUCTARA-Left{organ}" in out.read_text()
    out.unlink()
    # Removing the opposite side gives no evidence for a side comparison.
    del argv[-2:]
    left.write_text(triangle(-10))
    main()
    assert f"o FLUCTARA-Right{organ}" not in out.read_text()


def test_bilateral_motion_reversal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A proper rotation can reverse left and right despite perfect landmark scores."""
    from itertools import product

    skin, left, right, out, series = (
        tmp_path / name for name in ("skin.obj", "l.obj", "r.obj", "out.obj", "series.json")
    )
    skin.write_text("v -150 -150 -150\nv 150 150 -150\nv 0 150 150\nf 1 2 3\n")
    for path, x in [(left, 10), (right, -20)]:
        path.write_text(f"v {x} 0 0\nv {x} 20 0\nv {x} 0 20\nf 1 2 3\n")
    ref = list(product((-30, 30), repeat=3)) + [(0, 0, 0), (0, 1, 2)]
    data: dict[str, Any] = dict(
        unit="mm",
        frame="common-xyz",
        reference="00",
        phases={"00": ref, "10": [[-x, y, -z] for x, y, z in ref]},
    )
    series.write_text(json.dumps(data))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "register",
            str(skin),
            str(out),
            "--aligned",
            "--organ",
            f"LeftKidney={left}",
            "--organ",
            f"RightKidney={right}",
            "--motion-series",
            str(series),
            "--phase",
            "10",
            "--hold-out",
            "9",
            "10",
            "--motion-tolerance-mm",
            "0.001",
        ],
    )
    with pytest.raises(SystemExit):
        main()
    result = capsys.readouterr()
    assert "left/right" in result.err and result.out == ""
    assert not out.exists()
    data["phases"]["10"] = [[x + 1, y + 2, z] for x, y, z in ref]
    series.write_text(json.dumps(data))
    main()
    assert json.loads(capsys.readouterr().out)["phase"] == "10"
    assert out.read_text().startswith("o FLUCTARA-Motion10")


def test_swapped_pair_cannot_be_hidden_by_rotation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A second reversal in the rigid pose must not conceal swapped source labels."""
    skin, left, right, out, pairs = (
        tmp_path / name for name in ("skin.obj", "l.obj", "r.obj", "out.obj", "pairs.json")
    )
    skin.write_text("v -150 -150 -150\nv 150 150 -150\nv 0 150 150\nf 1 2 3\n")
    for path, x in [(left, -10), (right, 20)]:
        path.write_text(f"v {x} 0 0\nv {x} 20 0\nv {x} 0 20\nf 1 2 3\n")
    points = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 1)]
    matches = [[[x, y, z], [-x, y, -z]] for x, y, z in points]
    pairs.write_text(json.dumps(dict(fit=matches[:4], check=matches[4:])))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "register",
            str(skin),
            str(out),
            "--pairs",
            str(pairs),
            "--tolerance-mm",
            "0.01",
            "--organ",
            f"LeftLung={left}",
            "--organ",
            f"RightLung={right}",
        ],
    )
    with pytest.raises(SystemExit):
        main()
    assert "left/right" in capsys.readouterr().err
    assert not out.exists()


def test_registration_script_syntax() -> None:
    """The standalone script advertises 3.12 even when the server formatter targets 3.14."""
    script = Path(__file__).resolve().parents[2] / "scripts/register_sensory_scan.py"
    ast.parse(script.read_bytes(), feature_version=(3, 12))


def test_registration_process_output(tmp_path: Path) -> None:
    """Keep private paths, invalid values and incomplete results off the console."""
    script = Path(__file__).resolve().parents[2] / "scripts/register_sensory_scan.py"
    marker = "synthetic-private-marker"
    skin = tmp_path / "skin.obj"
    organ = tmp_path / (marker + ".obj")
    output = tmp_path / (marker + "-registered.obj")
    pairs = tmp_path / "pairs.json"
    skin.write_text("v -2 -2 -2\nv 2 2 -2\nv 0 2 2\nf 1 2 3\n")
    fit = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]
    pairs.write_text(json.dumps({"fit": [[p, p] for p in fit], "check": [[[1] * 3, [1] * 3]]}))
    args = [
        str(skin),
        str(output),
        "--regional",
        "--organ",
        f"Heart={organ}",
        "--pairs",
        str(pairs),
        "--tolerance-mm",
        "0.1",
    ]

    def invoke(*options: str) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [sys.executable, "-B", str(script), *options],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        for private in (str(tmp_path), marker, "Traceback"):
            assert private not in result.stderr + result.stdout
        return result

    def rejected(reason: str, *extra: str) -> None:
        result = invoke(*args, *extra)
        assert result.returncode == 2
        assert not result.stdout
        assert reason in result.stderr

    assert "--organ" in invoke("--help").stdout
    rejected("arguments", "--tolerance-mm", marker)
    rejected("Cannot read")
    organ.write_text(f"v {marker} 0 0\n")
    rejected("Invalid registration data")
    organ.write_text("v 3 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    rejected("outside the skin bounds")
    assert not output.exists()
    organ.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    if os.name == "posix":
        # Force a partial write in the child without changing the test worker's limits.
        before = set(tmp_path.iterdir())
        limited = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                "import resource, runpy, sys; sys.argv.pop(0); "
                "resource.setrlimit(resource.RLIMIT_FSIZE, (32, 32)); "
                "runpy.run_path(sys.argv[0], run_name='__main__')",
                str(script),
                *args,
            ],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        assert limited.returncode == 2
        assert not limited.stdout
        assert limited.stderr.strip() == "Cannot read scan inputs or write the output file"
        assert set(tmp_path.iterdir()) == before
    success = invoke(*args)
    assert success.returncode == 0
    assert "check maximum error" in success.stdout
    if os.name == "posix":
        assert output.stat().st_mode & 0o777 == 0o600
    saved = output.read_bytes()
    assert b"o FLUCTARA-Heart" in saved
    rejected("already exists")
    assert output.read_bytes() == saved


def test_private_dicom_warning(seg_case: SegCase) -> None:
    """A malformed UID in either the MR series or SEG must stay off the console."""
    ds, _, mask, output = seg_case
    ds.save_as(mask, enforce_file_format=True)
    script = Path(__file__).resolve().parents[2] / "scripts/register_sensory_scan.py"

    def register() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", str(script), *sys.argv[1:]],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )

    valid = register()
    assert valid.returncode == 0
    assert not valid.stderr
    assert "o FLUCTARA-Heart" in output.read_text()
    output.unlink()
    for path in (mask, mask.parent / "series" / "10.dcm"):
        original = path.read_bytes()
        # Corrupt only the study UID after encoding a real Part 10 file.
        study = b"UI\x06\x002.25.1"
        assert original.count(study) == 1
        path.write_bytes(original.replace(study, b"UI\x06\x00BROKEN"))
        result = register()
        assert result.returncode == 2
        assert not result.stdout
        assert "BROKEN" not in result.stderr
        assert "Registration stopped on a warning" in result.stderr
        assert not output.exists()
        path.write_bytes(original)


def test_skin_extents_in_export(tmp_path: Path) -> None:
    """Invisible skin points must not make an outlying organ appear in range."""
    script = Path(__file__).resolve().parents[2] / "scripts/register_sensory_scan.py"
    skin = tmp_path / "skin.obj"
    organ = tmp_path / "heart.obj"
    out = tmp_path / "result.obj"
    triangle = "v -150 -150 -150\nv 150 150 -150\nv 0 150 150\nf 1 2 3\n"
    organ.write_text("v 170 0 0\nv 170 1 0\nv 170 0 1\nf 1 2 3\n")

    def invoke() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "-B",
                str(script),
                str(skin),
                str(out),
                "--regional",
                "--aligned",
                "--organ",
                f"Heart={organ}",
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=300,
        )

    for extra in (
        "v 200 0 0\n",
        "v 200 0 0\nf 1 4 4\n",
        "v 200 0 0\nv 200 0.000001 0\nf 1 4 5\n",
    ):
        skin.write_text(triangle + extra)
        result = invoke()
        assert result.returncode == 2 and not result.stdout
        assert "outside the skin bounds" in result.stderr
        assert not out.exists()
    skin.write_text(triangle + "v 200 0 0\nv 200 0.00001 0\nf 1 4 5\n")
    assert invoke().returncode == 0
    assert "o FLUCTARA-Heart" in out.read_text()
    out.unlink()
    organ.write_text("v 0 0 0\nv 0 0.000001 0\nv 0 0 1\nf 1 2 3\n")
    assert invoke().returncode == 2
    assert not out.exists()
    organ.write_text("v 0 0 0\nv 0 1 0\nv 0 0 1\nf 1 2 3\n")
    skin.write_text(triangle + "v 1000001 0 0\n")
    assert "coordinate limits" in invoke().stderr
    assert not out.exists()


@pytest.mark.parametrize("regional", [True, False])
def test_registered_viewer_frame(
    tmp_path: Path,
    regional: bool,
) -> None:
    """Only visible exported vertices fill the viewer's vertical coverage bands."""
    skin, organ, out = (tmp_path / name for name in ("skin.obj", "heart.obj", "out.obj"))
    organ.write_text("v 0 1 0\nv 1 1 0\nv 0 2 0\nf 1 2 3\n")
    script = Path(__file__).resolve().parents[2] / "scripts/register_sensory_scan.py"
    argv = [
        sys.executable,
        "-B",
        str(script),
        str(skin),
        str(out),
        "--aligned",
        "--organ",
        f"Heart={organ}",
    ]
    if regional:
        argv.append("--regional")

    def run(expected: int) -> str:
        result = subprocess.run(argv, capture_output=True, check=False, text=True, timeout=300)
        assert result.returncode == expected and not result.stdout
        return result.stderr

    def frame(width: float, height: float, depth: float, gap: bool = False) -> None:
        rows: list[str] = []
        for i in range(12):
            y = height * i / 11
            start = 3 * i + 1
            rows.extend((f"v 0 {y} 0", f"v {width} {y} 0", f"v 0 {y} {depth}"))
            end = start if gap and i == 5 else start + 2
            rows.append(f"f {start} {start + 1} {end}")
        skin.write_text("\n".join(rows) + "\n")

    low = (100, 100, 100) if regional else (200, 900, 100)
    high = (1000, 2500, 650) if regional else (2500, 2500, 650)
    frame(*low, gap=True)
    assert not run(0)
    assert out.exists()
    out.unlink()
    argv.append("--check-viewer-frame")
    assert "Missing surface bands" in run(2)
    assert not out.exists()
    for dims in (low, high):
        frame(*dims)
        assert not run(0)
        assert out.exists()
        out.unlink()
    for dims in (
        (low[0] - 1, low[1], 100),
        (low[0], low[1] - 1, 100),
        (high[0] + 1, 2500, 650),
        (200, 2501, 100),
        (200, 900, 651),
        (200, 900, 99),
    ):
        frame(*dims)
        assert "dimensions outside viewer limits" in run(2)
        assert not out.exists()
