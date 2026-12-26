# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Held-out checks for predicted motion surfaces
"""Exercise the motion CLI on a cube with a known Gaussian residual mode."""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Mapping
from itertools import product
from pathlib import Path
from typing import Any

import pytest
from scripts.register_sensory_scan import main

from tests.unit.sensory_contracts import contract, validate_report

Motion = tuple[dict[str, Any], Path, Path, list[str]]
"""Landmark document, its path, the preview path and the CLI arguments."""


@pytest.fixture
def motion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Motion:
    """Use all eight corners to fit and two interior points only to check."""
    skin = tmp_path / "skin.obj"
    skin.write_text("v -100 -100 -100\nv 100 -100 100\nv 0 100 0\nf 1 2 3\n")
    organ = tmp_path / "heart.obj"
    organ.write_text("v 60 60 60\nv -60 60 60\nv 0 0 0\nf 1 2 3\n")
    series = tmp_path / "motion.json"
    output = tmp_path / "preview.obj"
    argv = [
        "register",
        str(skin),
        str(output),
        "--aligned",
        "--organ",
        f"Heart={organ}",
        "--motion-series",
        str(series),
        "--phase",
        "00",
        "--hold-out",
        "9",
        "10",
        "--motion-tolerance-mm",
        "1",
    ]
    monkeypatch.setattr(sys, "argv", argv)
    ref = list(product([-60, 60], repeat=3)) + [(0, 0, 0), (0, 0, 5)]
    target = [[-y + 1, x + 2, z + 3 + x * y / 1800] for x, y, z in ref]
    data = dict(unit="mm", frame="common-xyz", reference="10", phases={"10": ref, "00": target})
    series.write_text(json.dumps(data))
    return data, series, output, argv


def test_motion_surface(motion: Motion, capsys: pytest.CaptureFixture[str]) -> None:
    """Recover a rotation, translation and opposite shifts on two cube corners."""
    data, series, out, _ = motion
    organ = Path(sys.argv[sys.argv.index("--organ") + 1].split("=", 1)[1])
    with organ.open("a") as stream:
        stream.write("f 1 1 3\n")
    main()
    text = out.read_text()
    assert text.startswith("o FLUCTARA-Motion00\n")
    assert text.endswith("f 4 5 6\n")
    # Signs of xy give an eigenvector of the separable Gaussian Gram matrix.
    rho = math.exp(-2)
    eigenvalue = (1 - rho) ** 2 * (1 + rho)
    shift = 2 * eigenvalue / (eigenvalue + 0.05)
    assert f"v -59.00000 62.00000 {63 + shift:.5f}" in text
    assert f"v -59.00000 -58.00000 {63 - shift:.5f}" in text
    assert "v 1.00000 2.00000 3.00000" in text
    report = json.loads(capsys.readouterr().out)
    contract("motion.series").validate(json.loads(series.read_bytes()))
    validate_report("motion.surface", report)
    assert report["layers"]["Heart"]["omitted_zero_area_faces"] == 1
    assert report["phase"] == "00"
    assert report["check"]["max_mm"] < 1e-10
    assert report["fit"]["max_mm"] == pytest.approx(2 - shift)
    assert report["layers"]["Region"]["outside_fit_hull"] == 3
    assert report["layers"]["Heart"]["outside_fit_hull"] == 0
    assert report["layers"]["Heart"]["max_local_shift_mm"] == pytest.approx(shift)
    assert 0 < report["residual_lipschitz_bound"] < 1
    with pytest.raises(FileExistsError):
        main()
    out.unlink()
    data["phases"]["00"][-1][2] += 0.5
    series.write_text(json.dumps(data))
    main()
    assert out.read_text() == text
    assert json.loads(capsys.readouterr().out)["check"]["max_mm"] == pytest.approx(0.5)


@pytest.mark.parametrize(
    "case",
    [
        "reference",
        "duplicate",
        "zero",
        "partial",
        "tolerance",
        "units",
        "boolean",
        "mismatch",
        "check",
        "fold",
    ],
)
def test_invalid_motion(motion: Motion, case: str, capsys: pytest.CaptureFixture[str]) -> None:
    """Refuse invalid input, excessive check error and an unsafe field before writing."""
    data, series, out, argv = motion
    target = data["phases"]["00"]
    if case == "reference":
        argv[argv.index("--phase") + 1] = "10"
    elif case == "duplicate":
        argv[argv.index("9")] = "10"
    elif case == "zero":
        argv[argv.index("9")] = "0"
    elif case == "partial":
        del argv[-2:]
    elif case == "tolerance":
        argv[-1] = "nan"
    elif case == "units":
        data["unit"] = "cm"
    elif case == "boolean":
        target[0][0] = True
    elif case == "mismatch":
        target.pop()
    elif case == "check":
        target[-1][0] += 2
    elif case == "fold":
        argv[-1] = "1000"
        for row, (x, y, _) in zip(target, data["phases"]["10"], strict=True):
            row[2] += x * y / 30
    series.write_text(json.dumps(data))
    match = {"fold": "folding", "check": "Motion check"}.get(case)
    with pytest.raises((ValueError, SystemExit), match=match):
        main()
    assert not out.exists()
    assert not capsys.readouterr().out


def test_unrelated_frame_and_rounded_triangle(motion: Motion) -> None:
    """A disjoint volume or a collapsed output face must not produce a preview."""
    data, series, out, argv = motion
    original = series.read_text()
    # An invisible outlier must not connect the skin to a distant fit volume.
    with Path(argv[1]).open("a") as stream:
        stream.write("v 600 0 0\nf 4 4 1\n")
    for key, rows in data["phases"].items():
        data["phases"][key] = [[x + 500, y, z] for x, y, z in rows]
    series.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="do not overlap"):
        main()
    assert not out.exists()
    series.write_text(original)
    organ = Path(argv[argv.index("--organ") + 1].split("=", 1)[1])
    organ.write_text("v 0 0 0\nv 0.0000001 0 0\nv 0 1 0\nf 1 2 3\n")
    with pytest.raises(ValueError, match="Collapsed triangle"):
        main()
    assert not out.exists()


def test_interior_motion(motion: Motion, capsys: pytest.CaptureFixture[str]) -> None:
    """Check an analytic local volume derivative on a reflected anisotropic NIfTI grid."""
    import numpy as np

    nib = pytest.importorskip("nibabel")
    pytest.importorskip("skimage.measure")
    _, _, out, argv = motion
    argv.append("--motion-interior")
    with pytest.raises(SystemExit):
        main()
    assert not out.exists()
    # Voxel (2,2,2) maps to RAS (-60,60,60), hence OBJ (60,60,60).
    path = out.with_name("volume.nii")
    affine = np.diag([-2.0, 3.0, 4.0, 1.0])
    affine[:3, 3] = [-56, 54, 52]
    data = np.zeros((5, 5, 5), dtype=np.uint8)
    data[2, 2, 2] = 7
    image = nib.Nifti1Image(data, affine)
    image.header.set_xyzt_units("mm")
    nib.save(image, path)
    argv[argv.index("--organ") + 1] = "Heart=7"
    argv.extend(["--volume", str(path), "--labels", str(path)])
    main()
    original = out.read_bytes()
    result = json.loads(capsys.readouterr().out)
    validate_report("motion.surface", result)
    layer = result["interior"]["layers"]["Heart"]
    rho = math.exp(-2)
    coefficient = 2 / ((1 - rho) ** 2 * (1 + rho) + 0.05)
    # The 90-degree rotation preserves the z axis. Only the z component
    # has a residual, so det(J) = 1 + d residual_z / dz.
    jacobian = 1 - coefficient * (1 - rho) ** 2 * rho / 30
    assert layer["label"] == 7 and layer["voxels"] == 1
    assert layer["outside_fit_hull"] == 0 and layer["outside_source_grid"] == 1
    assert layer["reference_mm3"] == pytest.approx(24)
    assert layer["predicted_mm3"] == pytest.approx(24 * jacobian)
    assert layer["slices"][0]["k"] == 2
    assert layer["min_jacobian"] == pytest.approx(jacobian)
    assert layer["max_jacobian"] == pytest.approx(jacobian)
    assert layer["max_shift_mm"] == pytest.approx(
        math.hypot(119, 2, 3 + coefficient * (1 - rho) ** 2 * (1 + rho))
    )
    out.unlink()
    argv.remove("--motion-interior")
    main()
    assert original == out.read_bytes()
    assert "interior" not in json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("stability", [False, True])
def test_nested_reference_report(
    motion: Motion, stability: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    """Check both rigid summary formats inside a subsequent motion prediction."""
    _, path, _, argv = motion
    vertices = list(product([-10, 10], repeat=3))
    pairs = path.with_name("reference.json")
    pairs.write_text(
        json.dumps(dict(fit=[[p, p] for p in vertices], check=[[[0, 0, 0], [0, 0, 0]]]))
    )
    argv[3:4] = ["--pairs", str(pairs), "--tolerance-mm", "0.01"]
    if stability:
        argv.append("--stability-json")
    main()
    report = json.loads(capsys.readouterr().out)
    validate_report("motion.surface", report)
    nested = report["reference_registration"]
    if stability:
        validate_report("registration.stability", nested)
        surface = contract("motion.surface").schema
        standalone = contract("registration.stability").schema
        assert isinstance(surface, Mapping) and isinstance(standalone, Mapping)
        embedded = surface["$defs"]["stability"]
        assert embedded == {
            key: value
            for key, value in standalone.items()
            if key not in {"$id", "$schema", "$defs", "title"}
        }
    assert ("schema" in nested) == stability
    assert nested["check"]["max_mm"] < 1e-9
    nested["scope"] = "clinical"
    assert not contract("motion.surface").is_valid(report)


def test_duplicate_phase_key(motion: Motion) -> None:
    """Reject duplicate target names before any transform or export."""
    _, series, out, _ = motion
    series.write_text(series.read_text().replace('"00":', '"00": [], "00":'))
    with pytest.raises(ValueError, match="Duplicate landmark document key"):
        main()
    assert not out.exists()


def test_certify_separated_motion_modes(motion: Motion, capsys: pytest.CaptureFixture[str]) -> None:
    """An alternating cube mode has large feature norm but a small spatial gradient."""
    data, series, out, argv = motion
    # Enclose the displaced organ on both sides of the rotation axis.
    Path(argv[1]).write_text(
        "".join(f"v {x} {y} {z}\n" for x, y, z in product([-150, 150], repeat=3))
        + "f 1 2 3\nf 4 3 2\nf 5 7 6\nf 8 6 7\n"
    )
    argv[-1] = "4"
    for row, (x, y, _) in zip(data["phases"]["00"], data["phases"]["10"], strict=True):
        row[2] += x * y * (1 / 120 - 1 / 1800)
    series.write_text(json.dumps(data))
    main()
    report = json.loads(capsys.readouterr().out)
    validate_report("motion.surface", report)
    # The signed cube pattern is an eigenvector of the Gaussian Gram matrix.
    eigenvalue = (1 - math.exp(-2)) ** 2 * (1 + math.exp(-2))
    weight = 30 / (eigenvalue + 0.05)
    assert math.sqrt(8 * eigenvalue) * weight / 60 > 1
    # Exact derivative in x at (0,60,0), in physical coordinates.
    slope = weight * 4 * math.exp(-1) * (1 - math.exp(-2)) / 60
    assert 0 < slope <= report["residual_lipschitz_bound"] < 1
    assert report["fit"]["max_mm"] == pytest.approx(0.05 * weight)
    assert report["check"]["max_mm"] < 1e-10
    assert out.is_file()
