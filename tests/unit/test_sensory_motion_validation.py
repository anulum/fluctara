# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Validation against observed motion masks
"""Test physical phase comparisons via the local command line."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from collections.abc import Callable
from itertools import product
from pathlib import Path

import numpy as np
import pytest
from scripts.validate_sensory_motion import boundary, main

from tests.unit.sensory_contracts import contract, validate_report


def save_mask(path: Path, data: np.ndarray, affine: np.ndarray) -> None:
    """Write a millimetre mask through NiBabel's unannotated constructor and unit setter."""
    import nibabel as nib

    create: Callable[[np.ndarray, np.ndarray], nib.Nifti1Image] = nib.Nifti1Image
    image = create(data, affine)
    set_units: Callable[[str], None] = image.header.set_xyzt_units
    set_units("mm")
    nib.save(image, path)


@pytest.fixture
def series(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Generate a plane touching the grid on five sides, with a known translation."""
    pytest.importorskip("nibabel")
    ref = list(product([-10, 10], repeat=3)) + [(0, 0, 0), (0, 1, 2)]
    target = [[x + 2, y, z] for x, y, z in ref]
    target[-1][1] += 4
    path = tmp_path / "series.json"
    path.write_text(
        json.dumps(
            dict(unit="mm", frame="common-xyz", reference="10", phases={"10": ref, "50": target})
        )
    )
    for name, end in [("ref", 4), ("target", 5), ("stationary", 4)]:
        mask = np.zeros((10, 8, 6), dtype=np.uint8)
        mask[:end] = 2
        affine = np.diag([-2.0, 3.0, 4.0, 1.0])
        affine[:3, 3] = [10, -12, -12]
        save_mask(tmp_path / (name + ".nii"), mask, affine)
    argv = [
        "validate",
        str(path),
        "--label",
        "2",
        "--reference",
        f"10={tmp_path}/ref.nii",
        "--target",
        f"50={tmp_path}/target.nii",
        "--hold-out",
        "9",
        "10",
        "--margin-mm",
        "3",
    ]
    monkeypatch.setattr(sys, "argv", argv)
    return argv


def test_motion_validation(
    series: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Only real interfaces count. Withholding a bad landmark must not change the pose."""
    main()
    text = capsys.readouterr().out
    assert str(tmp_path) not in text
    report = json.loads(text)
    validate_report("motion.validation", report)
    assert not contract("motion.validation").is_valid(dict(report, held_out=[1, 1]))
    assert report["source"] == dict(faces=48, scored=24, touches_edge=True)
    phase = report["phases"]["50"]
    assert phase["target"] == report["source"]
    models = phase["models"]
    assert models["unchanged"]["mean_mm"] == pytest.approx(2)
    for key in ("rigid", "rigid_plus_local"):
        assert models[key]["mean_mm"] < 1e-10
        assert models[key]["hd95_mm"] < 1e-10
        assert models[key]["held_out_mean_mm"] == pytest.approx(2)
    # The target mask changes the score but cannot steer the estimated field.
    series[series.index("--target") + 1] = f"50={tmp_path}/stationary.nii"
    main()
    other = json.loads(capsys.readouterr().out)["phases"]["50"]["models"]
    assert other["unchanged"]["mean_mm"] == 0
    assert other["rigid_plus_local"]["mean_mm"] == pytest.approx(2)
    assert other["rigid_plus_local"]["held_out_mean_mm"] == pytest.approx(2)


@pytest.mark.parametrize(
    "case",
    ["duplicate", "reuse", "phase", "grid", "missing", "margin", "negative", "empty", "repeat"],
)
def test_invalid_comparison(
    series: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str], case: str
) -> None:
    """Do not emit partial validation output when a phase or its provenance fails."""
    if case == "duplicate":
        series.extend(["--target", f"50={tmp_path}/stationary.nii"])
    elif case == "reuse":
        series[series.index("--target") + 1] = f"50={tmp_path}/ref.nii"
    elif case == "phase":
        series[series.index("--reference") + 1] = f"40={tmp_path}/ref.nii"
    elif case == "grid":
        save_mask(tmp_path / "target.nii", np.ones((10, 8, 6), dtype=np.uint8), np.eye(4))
    elif case == "missing":
        series.extend(["--target", f"60={tmp_path}/stationary.nii"])
    elif case == "margin":
        series[-1] = "nan"
    elif case == "negative":
        series[-1] = "-1"
    elif case == "empty":
        series[-1] = "20"
    elif case == "repeat":
        series[series.index("--hold-out") + 1] = "10"
    with pytest.raises((SystemExit, ValueError)):
        main()
    assert not capsys.readouterr().out


def test_a_mask_without_a_surface_is_refused() -> None:
    """A label that is absent, or that fills the whole grid, leaves nothing to compare."""
    for mask in (np.zeros((4, 4, 4), dtype=bool), np.ones((4, 4, 4), dtype=bool)):
        with pytest.raises(ValueError, match="Missing or oversized visible boundary"):
            boundary(mask, np.eye(4), 1.0)


@pytest.mark.parametrize("value", ["5=ref.nii", "x0=ref.nii", "50=", "50"])
def test_a_mask_needs_the_number_of_its_phase(
    capsys: pytest.CaptureFixture[str], value: str
) -> None:
    """The command line refuses the argument before it opens a file."""
    files = ["series.json", "--label", "2", "--target", "50=target.nii", "--reference", value]
    with pytest.raises(SystemExit):
        main(files)
    assert "Use PHASE=mask.nii" in capsys.readouterr().err


def test_unrelated_landmark_frame(series: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    """Reject an unrelated landmark coordinate system before reporting distances."""
    path = Path(series[1])
    data = json.loads(path.read_text())
    for phase, rows in data["phases"].items():
        data["phases"][phase] = [[x + 500, y, z] for x, y, z in rows]
    path.write_text(json.dumps(data))
    with pytest.raises(SystemExit):
        main()
    assert not capsys.readouterr().out


def test_reencoded_stationary_mask(
    series: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Check selected voxels even when compression, dtype and background differ."""
    import nibabel as nib

    source = nib.load(tmp_path / "ref.nii")
    assert isinstance(source, nib.Nifti1Image) and source.affine is not None
    data = np.asarray(source.dataobj).astype(np.int16)
    data[data == 0] = 3
    save_mask(tmp_path / "copy.nii.gz", data, source.affine)
    series[series.index("--target") + 1] = f"50={tmp_path}/copy.nii.gz"
    main()
    streams = capsys.readouterr()
    assert "Identical selected mask in phases 10 and 50" in streams.err
    assert str(tmp_path) not in streams.err
    validate_report("motion.validation", json.loads(streams.out))
    series.append("--require-distinct-masks")
    with pytest.raises(SystemExit):
        main()
    streams = capsys.readouterr()
    assert not streams.out
    assert "Identical selected mask in phases 10 and 50" in streams.err


def test_duplicate_target_masks(
    series: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A repeated second target must not leave a partial strict report."""
    path = Path(series[1])
    doc = json.loads(path.read_bytes())
    doc["phases"]["60"] = doc["phases"]["50"]
    path.write_text(json.dumps(doc))
    (tmp_path / "again.nii").write_bytes((tmp_path / "target.nii").read_bytes())
    series.extend(["--require-distinct-masks", "--target", f"60={tmp_path}/again.nii"])
    with pytest.raises(SystemExit):
        main()
    streams = capsys.readouterr()
    assert not streams.out
    assert "Identical selected mask in phases 50 and 60" in streams.err


@pytest.mark.parametrize("filename", ["ref.nii", "target.nii", "series.json"])
@pytest.mark.parametrize("missing", [True, False])
def test_private_motion_errors(
    series: list[str], tmp_path: Path, filename: str, missing: bool
) -> None:
    """Reject missing and damaged inputs without exposing the participant directory."""
    path = tmp_path / filename
    if missing:
        path.unlink()
    else:
        path.write_bytes(b"synthetic-private-marker")
    script = Path(__file__).resolve().parents[2] / "scripts" / "validate_sensory_motion.py"
    result = subprocess.run(
        [sys.executable, "-B", str(script), *series[1:]],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert result.returncode == 2
    assert not result.stdout
    assert str(tmp_path) not in result.stderr
    assert "synthetic-private-marker" not in result.stderr
    assert "Traceback" not in result.stderr
    assert "motion input" in result.stderr


def test_one_series_read_for_multiple_phases(series: list[str], tmp_path: Path) -> None:
    """Observe actual file opens in a child so the audit hook exits with the CLI."""
    path = Path(series[1])
    doc = json.loads(path.read_bytes())
    doc["phases"]["60"] = doc["phases"]["10"]
    path.write_text(json.dumps(doc), encoding="utf-8")
    series.extend(["--target", f"60={tmp_path}/stationary.nii"])
    observe = """
import sys
from scripts.validate_sensory_motion import main

reads = []
def observe(event, args):
    if event == "open" and args[0] == sys.argv[1]:
        reads.append(args[1])

sys.addaudithook(observe)
main()
print(len(reads), file=sys.stderr)
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", observe, *series[1:]],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        check=True,
        timeout=300,
    )
    report = json.loads(result.stdout)
    validate_report("motion.validation", report)
    assert report["held_out"] == [9, 10]
    phases = report["phases"]
    assert set(phases) == {"50", "60"}
    assert phases["50"]["models"]["rigid"]["held_out_mean_mm"] == pytest.approx(2)
    assert phases["60"]["models"]["rigid"]["held_out_mean_mm"] < 1e-10
    assert result.stderr.splitlines()[-1] == "1"


def test_series_byte_limit(series: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    """Allow exactly 256 KiB and reject one extra byte even for valid JSON."""
    path = Path(series[1])
    payload = path.read_bytes().ljust(256 * 1024, b" ")
    path.write_bytes(payload)
    main(series[1:])
    validate_report("motion.validation", json.loads(capsys.readouterr().out))
    path.write_bytes(payload + b" ")
    with pytest.raises(SystemExit, match="2"):
        main(series[1:])
    assert not capsys.readouterr().out


def test_private_phase_replay(series: list[str], tmp_path: Path) -> None:
    """Bind measured voxels even when two masks have exactly the same visible interface."""
    script = Path(__file__).resolve().parents[2] / "scripts/validate_sensory_motion.py"

    def run(*args: str, reject: bool = False) -> bytes:
        result = subprocess.run(
            [sys.executable, "-B", str(script), *series[1:], *args],
            capture_output=True,
            check=False,
            timeout=300,
        )
        assert str(tmp_path).encode() not in result.stdout + result.stderr
        assert result.returncode == (2 if reject else 0)
        if reject:
            assert not result.stdout
            assert b"recorded run" in result.stderr
        return result.stdout

    report = run()
    receipt = run("--record-run")
    record = json.loads(receipt)
    validate_report("motion.validation-receipt", record)
    canonical = json.dumps(json.loads(report), sort_keys=True, separators=(",", ":")).encode(
        "ascii"
    )
    assert record["report_sha256"] == hashlib.sha256(canonical).hexdigest()
    path = tmp_path / "receipt.json"
    path.write_bytes(receipt)
    verify = ("--verify-run", str(path))
    assert run(*verify) == report
    # Re-encoding and labels outside the selected structure do not change the measurement.
    import nibabel as nib

    target = nib.load(tmp_path / "target.nii")
    assert isinstance(target, nib.Nifti1Image) and target.affine is not None
    mask = np.asarray(target.dataobj).astype(np.uint16)
    mask[mask == 0] = 3
    copy = tmp_path / "renamed.nii.gz"
    save_mask(copy, mask, target.affine)
    series[series.index("--target") + 1] = f"50={copy}"
    assert run(*verify) == report
    save_mask(copy, np.where(mask == 2, 3, 2).astype(np.uint8), target.affine)
    assert run() == report
    run(*verify, reject=True)


@pytest.mark.parametrize(
    "change", ["fit", "held", "policy", "grid", "result", "extra", "duplicate", "oversize"]
)
def test_phase_receipt_mismatch(
    series: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str], change: str
) -> None:
    """Never release a report on input drift or an invalid receipt."""
    main([*series[1:], "--record-run"])
    receipt = json.loads(capsys.readouterr().out)
    if change in ("fit", "held"):
        path = Path(series[1])
        data = json.loads(path.read_bytes())
        data["phases"]["50"][0 if change == "fit" else -1][0] += 0.01
        path.write_text(json.dumps(data))
    elif change == "policy":
        series.append("--require-distinct-masks")
    elif change == "grid":
        import nibabel as nib

        for name in ("ref.nii", "target.nii"):
            image = nib.load(tmp_path / name)
            assert isinstance(image, nib.Nifti1Image) and image.affine is not None
            affine = image.affine.copy()
            affine[0, 3] += 0.25
            save_mask(tmp_path / name, np.asarray(image.dataobj).copy(), affine)
    elif change == "result":
        receipt["report_sha256"] = "0" * 64
    elif change == "extra":
        receipt["patient"] = "unexpected"
    raw = json.dumps(receipt)
    if change == "duplicate":
        raw = '{"schema":"other",' + raw[1:]
    if change == "oversize":
        raw = raw.ljust(1025)
    frozen = tmp_path / "private.json"
    frozen.write_text(raw)
    with pytest.raises(SystemExit, match="2"):
        main([*series[1:], "--verify-run", str(frozen)])
    streams = capsys.readouterr()
    assert not streams.out
    assert str(tmp_path) not in streams.err
    assert "Traceback" not in streams.err
