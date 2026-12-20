# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Same-subject registration checks
"""Exercise the local OBJ exporter, including failed registration and overwrite."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from scripts.register_sensory_scan import main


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
