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
    with pytest.raises(ValueError, match="absent"):
        review()
    nib.save(nib.Nifti1Image(b, np.eye(4)), pred)
    with pytest.raises(SystemExit):
        review()
    assert not capsys.readouterr().out
