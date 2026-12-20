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
from itertools import product
from pathlib import Path

import pytest
from scripts.register_sensory_scan import main


@pytest.fixture
def motion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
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


def test_motion_surface(motion, capsys: pytest.CaptureFixture[str]) -> None:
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
def test_invalid_motion(motion, case: str, capsys: pytest.CaptureFixture[str]) -> None:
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


def test_unrelated_frame_and_rounded_triangle(motion) -> None:
    """A disjoint volume or a collapsed output face must not produce a preview."""
    data, series, out, argv = motion
    original = series.read_text()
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
