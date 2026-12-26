# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline CT mask comparison
"""Check report provenance and private diagnostics at the process boundary."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from tests.unit.sensory_contracts import contract

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/compare_sensory_masks.py"


@pytest.fixture
def scans(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Two differently encoded scans agree only on the liver label."""
    nib = pytest.importorskip("nibabel")
    pytest.importorskip("scipy.spatial")
    root = tmp_path / "synthetic-participant"
    root.mkdir()
    ref, pred = root / "reference.nii", root / "candidate.nii.gz"
    for i, path in enumerate((ref, pred)):
        mask = np.zeros((8, 8, 8), dtype=np.uint8 if i == 0 else np.int16)
        mask[1:3, 1:3, 1:3] = 5
        mask[4 + i, 4, 4] = 51
        image = nib.Nifti1Image(mask, np.eye(4))
        image.header.set_xyzt_units("mm")
        nib.save(image, path)
    return ref, pred, root / "surface.html"


def review(
    ref: Path, pred: Path, out: Path, *options: str, script: Path = SCRIPT
) -> subprocess.CompletedProcess[str]:
    """Run the installed interpreter on the actual script, requesting both organs."""
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            str(script),
            str(ref),
            str(pred),
            "--organ",
            "Heart",
            "--organ",
            "Liver",
            "--surface-map",
            str(out),
            *options,
        ],
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    assert "synthetic-participant" not in result.stderr + result.stdout
    assert "Traceback" not in result.stderr
    return result


@pytest.mark.parametrize("case", ["missing", "damaged", "trailer", "output", "same", "link"])
def test_refuse_incomplete_or_reused_files(scans: tuple[Path, Path, Path], case: str) -> None:
    """No report or surface map should survive an input or output failure."""
    ref, pred, out = scans
    if case == "missing":
        ref.unlink()
    elif case == "damaged":
        pred.write_bytes(b"not a compressed volume")
    elif case == "trailer":
        pred.write_bytes(pred.read_bytes()[:-8])
    elif case == "output":
        out = out.parent / "absent" / out.name
    elif case == "same":
        pred = ref
    else:
        pred = ref.with_name("alias.nii")
        pred.hardlink_to(ref)
    result = review(ref, pred, out)
    assert result.returncode == 2
    assert not result.stdout and not out.exists()
    if case in ("same", "link"):
        assert "separate mask files" in result.stderr
    elif case == "output":
        assert "surface map" in result.stderr
    else:
        assert "mask input" in result.stderr


def test_equal_labels_do_not_prove_independence(scans: tuple[Path, Path, Path]) -> None:
    """Check the selected voxels even when other labels, dtype and compression differ."""
    ref, pred, out = scans
    strict = review(ref, pred, out, "--require-distinct-masks")
    assert strict.returncode == 2 and "Identical Liver" in strict.stderr
    assert not strict.stdout and not out.exists()
    result = review(ref, pred, out)
    assert result.returncode == 0 and out.is_file()
    assert "Identical Liver" in result.stderr and "Heart" not in result.stderr
    report = json.loads(result.stdout)
    contract("sensory-mask-comparison").validate(report)
    assert report["Liver"]["dice"] == 1
    assert report["Heart"]["hausdorff_mm"] == 1


def test_absent_organ_after_valid_comparisons(scans: tuple[Path, Path, Path]) -> None:
    """Discard earlier metrics when the last requested organ is missing."""
    ref, pred, out = scans
    result = review(ref, pred, out, "--organ", "Spleen")
    assert result.returncode == 2
    assert "Spleen absent" in result.stderr
    assert not result.stdout and not out.exists()


def test_damaged_surface_template(scans: tuple[Path, Path, Path]) -> None:
    """Run an isolated copy with a damaged HTML template and real NIfTI input."""
    ref, pred, out = scans
    for name in (SCRIPT.name, "register_sensory_scan.py", "segment_sensory_ct.py"):
        shutil.copyfile(SCRIPT.with_name(name), out.parent / name)
    (out.parent / "sensory_surface_map.html").write_text("missing payload marker")
    result = review(ref, pred, out, script=out.parent / SCRIPT.name)
    assert result.returncode == 2
    assert "Invalid surface map template" in result.stderr
    assert not result.stdout and not out.exists()
