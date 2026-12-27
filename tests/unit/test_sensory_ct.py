# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline CT segmentation checks
"""Check model provenance, research-mask geometry and exclusive private output."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
from scripts.segment_sensory_ct import candidate_labels, main, prepare_model, write_candidate


def test_wrong_model(tmp_path: Path) -> None:
    """Never extract or load an unexpected archive."""
    path = tmp_path / "unknown.zip"
    path.write_bytes(b"untrusted")
    with pytest.raises(ValueError, match="Dataset297"):
        prepare_model(path, tmp_path / "models")
    assert not (tmp_path / "models").exists()


def test_existing_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject output collisions before any heavyweight dependencies load."""
    source = tmp_path / "scan.nii.gz"
    source.write_bytes(b"unchanged")
    monkeypatch.setattr(
        sys,
        "argv",
        ["segment", "--ct-hu", str(source), "--weights", "unused.zip", "--output", str(source)],
    )
    with pytest.raises(SystemExit):
        main()
    assert source.read_bytes() == b"unchanged"


def test_candidate_round_trip(tmp_path: Path) -> None:
    """Keep affine, label values and units but no borrowed header or patient identifiers."""
    nib = pytest.importorskip("nibabel")
    grid = np.array([[0, -2, 0, 10], [0, 0, 3, 20], [1, 0, 0, -30], [0, 0, 0, 1]])
    data = np.zeros((10, 11, 12), dtype=np.uint8)
    data[1:4, 2:5, 3:6] = 51
    result = nib.Nifti1Image(data, grid)
    result.header["descrip"] = b"not-for-export"
    labels = candidate_labels(result, data.shape, grid)
    out = tmp_path / "mask.nii.gz"
    work = tmp_path / "private"
    work.mkdir()
    write_candidate(labels, grid, work, out)
    restored = nib.load(out)
    np.testing.assert_array_equal(restored.dataobj, data)
    np.testing.assert_array_equal(restored.affine, grid)
    assert restored.header.get_xyzt_units()[0] == "mm"
    assert not bytes(restored.header["descrip"]).strip(b"\0")
    assert out.stat().st_mode & 0o077 == 0
    with pytest.raises(FileExistsError):
        write_candidate(labels, grid, work, out)
    with pytest.raises(ValueError, match="grid"):
        candidate_labels(result, data.shape, np.eye(4))
    with pytest.raises(ValueError, match="grid"):
        candidate_labels(result, data.shape[::-1], grid)
    for invalid in [np.zeros_like(data), data.astype(float), data + 118]:
        with pytest.raises(ValueError):
            candidate_labels(nib.Nifti1Image(invalid, grid), data.shape, grid)


def test_compare_geometry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Check a known physical translation, extra component and mismatch rejection via CLI."""
    import json

    from scripts.compare_sensory_masks import main as review

    nib = pytest.importorskip("nibabel")
    pytest.importorskip("scipy.ndimage")
    ref, pred = tmp_path / "ref.nii.gz", tmp_path / "pred.nii.gz"
    grid = np.array([[0, -2, 0, 10], [0, 0, 3, 20], [1, 0, 0, -30], [0, 0, 0, 1]])
    a = np.zeros((6, 7, 8), dtype=np.uint8)
    a[2, 1:3, 3] = 5
    b = np.roll(a, 1, axis=1)
    nib.save(nib.Nifti1Image(a, grid), ref)
    nib.save(nib.Nifti1Image(b, grid), pred)
    monkeypatch.setattr(
        sys, "argv", ["review", str(ref), str(pred), "--organ", "Liver", "--assume-mm"]
    )
    review()
    metrics = json.loads(capsys.readouterr().out)["Liver"]
    assert metrics["dice"] == 0.5
    assert metrics["centroid_mm"] == metrics["hausdorff_mm"] == 2
    assert metrics["hd95_mm"] == pytest.approx(1.9)
    b[2, 5, 3] = 5
    nib.save(nib.Nifti1Image(b, grid), pred)
    review()
    assert json.loads(capsys.readouterr().out)["Liver"]["candidate_components"] == 2
    nib.save(nib.Nifti1Image(np.zeros_like(b), grid), pred)
    with pytest.raises(SystemExit, match="2"):
        review()
    failure = capsys.readouterr()
    assert not failure.out and "absent" in failure.err
    nib.save(nib.Nifti1Image(b, np.eye(4)), pred)
    with pytest.raises(SystemExit):
        review()
    assert not capsys.readouterr().out


def test_surface_map(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Recover both directed distances from an oblique grid without exporting its origin."""
    import base64
    import json

    from scripts.compare_sensory_masks import main as review

    nib = pytest.importorskip("nibabel")
    pytest.importorskip("scipy.spatial")
    paths = [tmp_path / f"private-scan-{n}.nii.gz" for n in range(2)]
    affine = np.array([[0, -2, 1, 42137], [1, 0, 0, -20], [0, 0, 3, 5], [0, 0, 0, 1]])
    for n, path in enumerate(paths):
        data = np.zeros((9, 9, 9), dtype=np.uint8)
        data[2, 3, 4] = 5
        if n:
            data[2, 4, 5] = 5
        image = nib.Nifti1Image(data, affine)
        image.header["descrip"] = b"private-description"
        nib.save(image, path)
    out = tmp_path / "review.html"
    args = ["review", *map(str, paths), "--organ", "Liver", "--assume-mm"]
    monkeypatch.setattr(sys, "argv", args)
    review()
    original = capsys.readouterr().out
    assert not out.exists()
    args.extend(["--surface-map", str(out)])
    review()
    assert capsys.readouterr().out == original
    assert out.stat().st_mode & 0o077 == 0
    text = out.read_text(encoding="utf-8")
    assert all(s not in text for s in ["private-scan", "private-description", "42137"])
    payload = json.loads(text.split('id="data" type="application/json">')[1].split("</script>")[0])
    basis = np.asarray(payload["basis"])
    np.testing.assert_array_equal(basis, affine[:3, :3])
    organ = payload["organs"]["Liver"]
    assert organ["metrics"] == json.loads(original)["Liver"]
    dtype = np.dtype([("ijk", "<u2", 3), ("nearest", "<u4")])
    ref, pred = [
        np.frombuffer(base64.b64decode(organ[k]), dtype=dtype) for k in ("reference", "candidate")
    ]
    for a, b, expected in [(ref, pred, 0), (pred, ref, np.sqrt(10))]:
        shift = a["ijk"].astype(float) - b["ijk"][a["nearest"]]
        assert np.linalg.norm(shift @ basis.T, axis=1).max() == pytest.approx(expected)
    with pytest.raises(SystemExit):
        review()
    assert out.read_text(encoding="utf-8") == text
    args[-1] = str(tmp_path / "invalid.html")
    args.extend(["--organ", "Heart"])
    with pytest.raises(SystemExit, match="2"):
        review()
    failure = capsys.readouterr()
    assert not failure.out and "absent" in failure.err
    assert not Path(args[-3]).exists()


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("compressed", [False, True])
@pytest.mark.parametrize("endian", ["<", ">"])
def test_original_transform_metadata(
    tmp_path: Path, version: int, compressed: bool, endian: str
) -> None:
    """Neither an intact second transform nor guessed spacing may hide corrupt geometry."""
    import gzip

    from scripts.register_sensory_scan import nifti_grid

    nib = pytest.importorskip("nibabel")
    cls = nib.Nifti1Image if version == 1 else nib.Nifti2Image
    path = tmp_path / ("mask.nii.gz" if compressed else "mask.nii")
    data = np.arange(60, dtype=np.int16).reshape(3, 4, 5)
    affine = np.diag([-2.0, 3.0, 4.0, 1.0])
    affine[:3, 3] = [4, 8, 12]
    header_template = cls.header_class(endianness=endian)
    header_template.set_data_dtype(data.dtype)
    image = cls(data, affine, header=header_template)
    image.set_qform(affine, code=1)
    image.set_sform(affine, code=1)
    image.header.set_xyzt_units("mm")
    nib.save(image, path)
    values, grid = nifti_grid(path, assume_mm=False, labels=True)
    np.testing.assert_array_equal(values, data)
    np.testing.assert_allclose(grid, affine)
    raw = gzip.decompress(path.read_bytes()) if compressed else path.read_bytes()
    assert raw[:4] == image.header.sizeof_hdr.to_bytes(4, "little" if endian == "<" else "big")
    # Mutate the on-disk fields directly so saving cannot repair the fixture.
    for field in ("qform_code", "sform_code", "qfac", "spacing", "magic"):
        content = bytearray(raw)
        header = np.ndarray((), dtype=image.header.structarr.dtype, buffer=content)
        if field == "magic":
            header["magic"] = image.header.pair_magic
        elif field == "qfac":
            header["pixdim"][0] = 0
        elif field == "spacing":
            header["pixdim"][1] = -2
        else:
            header[field] = 32767
        path.write_bytes(gzip.compress(content) if compressed else content)
        reason = "single-file" if field == "magic" else "NIfTI transform"
        with pytest.raises(ValueError, match=reason):
            nifti_grid(path, assume_mm=True, labels=False)


@pytest.mark.parametrize(
    ("suffix", "content"),
    [(".nii", b"bad"), (".nii", (348).to_bytes(4, "little")), (".nii.gz", b"\x1f\x8b")],
)
def test_incomplete_nifti_header(tmp_path: Path, suffix: str, content: bytes) -> None:
    """Malformed headers and truncated compressed inputs have bounded diagnostics."""
    pytest.importorskip("nibabel")
    from scripts.register_sensory_scan import nifti_grid

    path = tmp_path / ("private" + suffix)
    path.write_bytes(content)
    with pytest.raises(ValueError, match="NIfTI") as error:
        nifti_grid(path, assume_mm=False, labels=True)
    assert "private" not in str(error.value)


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("labels", [False, True])
def test_compressed_volume_end(tmp_path: Path, version: int, labels: bool) -> None:
    """Complete voxels alone cannot establish that a gzip stream is intact."""
    import gzip

    from scripts.register_sensory_scan import nifti_grid

    nib = pytest.importorskip("nibabel")
    cls = nib.Nifti1Image if version == 1 else nib.Nifti2Image
    path = tmp_path / "scan.nii.gz"
    data = np.arange(30 * 40 * 50, dtype=np.uint16).reshape(30, 40, 50)
    image = cls(data, np.eye(4))
    image.header.set_xyzt_units("mm")
    raw = image.to_bytes()
    # A single volume can span multiple gzip members with trailing file padding.
    packed = gzip.compress(raw[:4000]) + gzip.compress(raw[4000:])
    path.write_bytes(packed + bytes(16))
    values, _ = nifti_grid(path, assume_mm=False, labels=labels)
    np.testing.assert_array_equal(values, data)
    for offset in (-8, -4):  # CRC32 and ISIZE of the last member
        damaged = bytearray(packed)
        damaged[offset] ^= 1
        path.write_bytes(damaged)
        with pytest.raises(ValueError, match="Damaged NIfTI compression"):
            nifti_grid(path, assume_mm=False, labels=labels)
    path.write_bytes(packed[:-8])
    with pytest.raises(ValueError, match="Damaged NIfTI compression"):
        nifti_grid(path, assume_mm=False, labels=labels)
    path.write_bytes(packed + gzip.compress(raw))
    with pytest.raises(ValueError, match="Unexpected data"):
        nifti_grid(path, assume_mm=False, labels=labels)


@pytest.mark.parametrize("missing_parent", [True, False])
def test_segment_command_refusal(tmp_path: Path, missing_parent: bool) -> None:
    """No scan paths, model logs or partial masks on a failed standalone run."""
    import os
    import subprocess

    script = Path(__file__).resolve().parents[2] / "scripts/segment_sensory_ct.py"
    private = tmp_path / "synthetic-participant"
    private.mkdir()
    source = private / "scan.nii.gz"
    source.write_bytes(b"broken")
    # A socket-restricted runner reaches the multiprocessing preflight.
    # Older runtimes use this full path. Newer ones can fall back to a shorter path.
    work = tmp_path / ("worker-" + "x" * 110)
    work.mkdir()
    parent = private / "missing" if missing_parent else private
    output = parent / "candidate.nii.gz"
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            str(script),
            "--ct-hu",
            str(source),
            "--weights",
            str(private / "weights.zip"),
            "--output",
            str(output),
        ],
        env=dict(os.environ, TMPDIR=str(work)),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 2 and not result.stdout
    assert "Traceback" not in result.stderr and "synthetic-participant" not in result.stderr
    if missing_parent:
        assert "existing directory" in result.stderr
    else:
        # Both ordinary and socket-restricted test runners must fail closed.
        assert (
            "Internet sockets disabled" in result.stderr
            or "short private directory" in result.stderr
            or "Cannot read CT" in result.stderr  # Some runtimes choose a shorter socket path.
        )
    assert not list(work.iterdir())
    assert list(private.iterdir()) == [source]
    assert source.read_bytes() == b"broken"


def test_ct_model_precision(tmp_path: Path) -> None:
    """Check real NIfTI conversion before allocating a model or extracting weights."""
    from scripts.segment_sensory_ct import read_ct

    nib = pytest.importorskip("nibabel")
    path = tmp_path / "source.nii.gz"
    data = np.linspace(-1024, 3071, 24).reshape(2, 3, 4)
    affine = np.diag([-1.5, 1.5, 3.0, 1.0])
    image = nib.Nifti1Image(data, affine)
    image.header.set_xyzt_units("mm")
    nib.save(image, path)
    values, grid = read_ct(path, assume_mm=False)
    assert values.dtype == np.float32
    np.testing.assert_array_equal(values, data.astype(np.float32))
    np.testing.assert_array_equal(grid, affine)
    data[0, 0, 0] = 1e200
    nib.save(image, path)
    with np.errstate(over="ignore"), pytest.raises(FloatingPointError):
        read_ct(path, assume_mm=False)
