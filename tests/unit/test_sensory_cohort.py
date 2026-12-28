# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Landmark cohort CLI tests
"""Exercise paired estimates, refusals and malformed input."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import pytest
from scripts.validate_sensory_cohort import main

from tests.unit.sensory_contracts import contract, validate_report

Document = dict[str, Any]


class CohortRunner(Protocol):
    def __call__(self, cases: list[Document], unit: str = "mm") -> Document: ...


class PlanRunner(Protocol):
    def __call__(
        self, data: Document, *options: str, error: str | None = None
    ) -> Document | None: ...


@pytest.fixture
def run_cohort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> CohortRunner:
    path = tmp_path / "pairs.json"
    monkeypatch.setattr(sys, "argv", ["validate_sensory_cohort.py", str(path)])

    def run(cases: list[Document], unit: str = "mm") -> Document:
        path.write_text(json.dumps(dict(unit=unit, cases=cases)))
        main()
        contract("motion.pairs").validate(json.loads(path.read_bytes()))
        result = json.loads(capsys.readouterr().out)
        validate_report("motion.cohort", result)
        assert isinstance(result, dict)
        return result

    return run


def test_reserved_neighbour(run_cohort: CohortRunner) -> None:
    """Changing one held-out match must leave the fit intact."""
    rng = np.random.default_rng(18)
    v = rng.normal(size=(16, 3))
    v *= 100 / np.linalg.norm(v, axis=1)[:, None]
    x = np.vstack((v, -v, [0, 0, 0]))
    x[-1] = x[0] * 1.099999
    x[0] *= 1.1
    y = x[:, [1, 2, 0]] + [10, 20, 30]
    case = dict(reference=x.tolist(), target=y.tolist())
    y[-1] += [3, 4, 0]
    report = run_cohort([case, dict(reference=x.tolist(), target=y.tolist())])
    assert report["fit_count"] == 32 and report["unit"] == "mm"
    clean, changed = report["cases"]
    for key in ("rigid", "local"):
        assert clean[key]["max"] < 1e-9
        assert list(changed[key].values()) == pytest.approx([5] * 4)


def test_refusals(run_cohort: CohortRunner) -> None:
    rng = np.random.default_rng(3)
    a = rng.uniform(-200, 200, (80, 3))
    bad = a + rng.uniform(-90, 90, a.shape)
    planar = a.copy()
    planar[:, 2] = 0
    cases = run_cohort(
        [
            dict(reference=x.tolist(), target=y.tolist())
            for x, y in [(planar, planar), (a, bad), (a, a)]
        ]
    )["cases"]
    assert [c["status"] for c in cases] == ["pose", "bound", "ok"]
    assert cases[0]["rigid"] is cases[1]["local"] is None
    assert cases[1]["rigid"]["mean"] > 0
    cases[1]["local"] = cases[1]["rigid"]
    assert not contract("motion.cohort").is_valid(
        dict(schema="fluctara.motion.cohort.v1", unit="mm", fit_count=32, cases=cases)
    )


@pytest.mark.parametrize("bad", [True, "4", float("nan"), float("inf"), 10001, None])
def test_reject_numeric_coercion(
    run_cohort: CohortRunner, bad: object, capsys: pytest.CaptureFixture[str]
) -> None:
    x = np.arange(120).reshape(-1, 3).tolist()
    y: list[list[object]] = [list(row) for row in x]
    y[-1][-1] = bad
    with pytest.raises(SystemExit):
        run_cohort([dict(reference=x, target=x), dict(reference=x, target=y)])
    assert capsys.readouterr().out == ""


def test_invalid_series(run_cohort: CohortRunner) -> None:
    x = np.arange(120).reshape(-1, 3).tolist()
    for y in (x[:-1], x + [x[0]], x[:32], x[:-1] + [[1, 2]]):
        with pytest.raises(SystemExit):
            run_cohort([dict(reference=x, target=y)])
    with pytest.raises(SystemExit):
        run_cohort([dict(reference=x, target=x)], "cm")


def test_duplicate_member(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An earlier unit declaration cannot be overwritten by another one."""
    path = tmp_path / "cohort.json"
    path.write_text('{"unit":"cm","unit":"mm","cases":[]}')
    monkeypatch.setattr(sys, "argv", ["validate_sensory_cohort.py", str(path)])
    with pytest.raises(SystemExit):
        main()
    streams = capsys.readouterr()
    assert not streams.out
    assert "Duplicate landmark document key" in streams.err


@pytest.mark.parametrize("variant", ["copy", "permuted", "reversed", "rematched"])
def test_repeated_case(
    run_cohort: CohortRunner, capsys: pytest.CaptureFixture[str], variant: str
) -> None:
    """One acquisition pair cannot count twice, even after reordering."""
    x = np.arange(120).reshape(-1, 3).tolist()
    y = (np.asarray(x) + 10).tolist()
    first = dict(reference=x, target=y)
    other = json.loads(json.dumps(first))
    if variant != "copy":
        other["reference"][0][0] = -0.0
        other["reference"].reverse()
        if variant != "rematched":
            other["target"].reverse()
        if variant == "reversed":
            other = dict(reference=other["target"], target=other["reference"])
    cases = [first, other]
    if variant == "copy":
        assert not contract("motion.pairs").is_valid(dict(unit="mm", cases=cases))
    with pytest.raises(SystemExit):
        run_cohort(cases)
    streams = capsys.readouterr()
    assert not streams.out
    assert "Repeated landmark clouds in cases 1 and 2" in streams.err


def test_unresolved_large_domain(run_cohort: CohortRunner) -> None:
    """Do not allocate a grid spanning a large domain or report a partial certificate."""
    rng = np.random.default_rng(40)
    x = rng.uniform(-9000, 9000, (64, 3))
    y = x + rng.uniform(-60, 60, x.shape)
    case = run_cohort([dict(reference=x.tolist(), target=y.tolist())])["cases"][0]
    assert case["status"] == "bound"
    assert case["rigid"] and case["local"] is None


@pytest.fixture
def declared_batch() -> Document:
    """Two independent synthetic point sets with one distant check each."""
    rng = np.random.default_rng(31)
    cases = []
    for subject, acquisition in [(1, 1), (100, 199)]:
        x = rng.uniform(-100, 100, (33, 3))
        x[0] = [0, 0, 500]
        y = x + [5, -3, 8]
        cases.append(
            dict(
                reference=dict(subject=subject, acquisition=acquisition, points=x.tolist()),
                target=dict(subject=subject, acquisition=acquisition + 1, points=y.tolist()),
                fit_indices=list(range(1, 33)),
            )
        )
    return dict(
        schema="fluctara.motion.pairs.v2",
        unit="mm",
        reference_modality="optical",
        target_modality="mri",
        cases=cases,
    )


def test_declared_holdout(
    tmp_path: Path,
    declared_batch: Document,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Run the script at its public entry point and validate both contracts."""
    import runpy

    root = Path(__file__).resolve().parents[2]

    path = tmp_path / "batch.json"
    for error in (0, 5):
        if error:
            declared_batch["cases"][1]["target"]["points"][0] = [8, 1, 508]
        contract("motion.pairs", version=2).validate(declared_batch)
        path.write_text(json.dumps(declared_batch))
        script = root / "scripts/validate_sensory_cohort.py"
        monkeypatch.syspath_prepend(str(script.parent))
        monkeypatch.setattr(sys, "argv", [str(script), str(path)])
        runpy.run_path(str(script), run_name="__main__")
        streams = capsys.readouterr()
        assert not streams.err
        report = json.loads(streams.out)
        contract("motion.cohort", version=2).validate(report)
        assert report["schema"] == "fluctara.motion.cohort.v2"
        assert report["reference_modality"] == "optical"
        assert report["target_modality"] == "mri"
        assert len(report["cases"]) == 2
        for case, expected in zip(report["cases"], (0, error), strict=True):
            assert case["status"] == "ok"
            for method in ("rigid", "local"):
                assert list(case[method].values()) == pytest.approx([expected] * 4, abs=1e-9)


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("schema", "unknown", "format"),
        ("target_modality", "private-name", "ct, mri"),
        ("cases.1.extra", 1, "fit_indices"),
        ("cases.1.reference.extra", 1, "subject, acquisition"),
        ("cases.1.reference.subject", True, "subject code"),
        ("cases.1.reference.subject", 101, "subject code"),
        ("cases.1.reference.subject", 2, "Mismatched"),
        ("cases.1.target.acquisition", 0, "acquisition code"),
        ("cases.1.target.acquisition", "200", "acquisition code"),
        ("cases.1.target.acquisition", 199, "Repeated acquisition"),
        ("cases.1.reference.acquisition", 2, "Repeated acquisition"),
        ("cases.1.fit_indices", None, "fit indices"),
        ("cases.1.fit_indices", [0] * 32, "fit indices"),
        ("cases.1.fit_indices", list(range(31)), "fit indices"),
        ("cases.1.fit_indices.0", 33, "fit indices"),
        ("cases.1.fit_indices.0", True, "fit indices"),
        ("cases.1.fit_indices.0", -1, "fit indices"),
        ("cases.1.target.points", np.arange(102).reshape(34, 3).tolist(), "Unequal"),
    ],
)
def test_invalid_declaration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    declared_batch: Document,
    key: str,
    value: object,
    message: str,
) -> None:
    """Malformed declarations must not produce even a partial result."""
    node: Any = declared_batch
    *parents, last = [int(k) if k.isdigit() else k for k in key.split(".")]
    for k in parents:
        node = node[k]
    node[last] = value
    assert_rejected(tmp_path, monkeypatch, capsys, declared_batch, message)


def assert_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    batch: Document,
    message: str,
) -> None:
    path = tmp_path / "batch.json"
    path.write_text(json.dumps(batch))
    monkeypatch.setattr(sys, "argv", ["validate_sensory_cohort.py", str(path)])
    with pytest.raises(SystemExit, match="2"):
        main()
    streams = capsys.readouterr()
    assert not streams.out and message in streams.err and "private-name" not in streams.err


@pytest.mark.parametrize("repeat", ["participant", "cross", "within"])
def test_declared_separation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    declared_batch: Document,
    repeat: str,
) -> None:
    """Fresh codes cannot disguise an identical set of landmarks."""
    a, b = declared_batch["cases"]
    if repeat == "participant":
        b["reference"]["subject"] = b["target"]["subject"] = 1
        message = "Repeated subject"
    else:
        source = a if repeat == "cross" else b
        b["target"]["points"] = list(reversed(source["reference"]["points"]))
        b["target"]["points"][-1] = [-0.0, 0, 500]
        message = "Repeated landmark cloud"
    assert_rejected(tmp_path, monkeypatch, capsys, declared_batch, message)


def test_empty_or_incomplete_legacy_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    invalid: list[tuple[list[Document], str]] = [
        ([], "1–100 pairs"),
        ([{}], "reference and target"),
    ]
    for cases, message in invalid:
        assert_rejected(tmp_path, monkeypatch, capsys, dict(unit="mm", cases=cases), message)


def test_oversize_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Refuse oversized files before attempting JSON decoding."""
    path = tmp_path / "oversize.json"
    with path.open("wb") as stream:
        stream.truncate((64 << 20) + 1)
    monkeypatch.setattr(sys, "argv", ["validate_sensory_cohort.py", str(path)])
    with pytest.raises(SystemExit, match="2"):
        main()
    streams = capsys.readouterr()
    assert not streams.out and "64 MiB" in streams.err


@pytest.fixture
def plan_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> PlanRunner:
    """Exercise the same observable input, output and error paths as the CLI."""
    path = tmp_path / "input.json"

    def invoke(data: Document, *options: str, error: str | None = None) -> Document | None:
        path.write_text(json.dumps(data), encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["validate_sensory_cohort.py", *options, str(path)])
        if error:
            with pytest.raises(SystemExit, match="2"):
                main()
            streams = capsys.readouterr()
            assert not streams.out and error in streams.err
            return None
        main()
        streams = capsys.readouterr()
        assert not streams.err
        result = json.loads(streams.out)
        assert isinstance(result, dict)
        return result

    return invoke


@pytest.fixture
def planned(declared_batch: Document) -> Document:
    """Only the reference coordinates are available before acquisition."""
    from copy import deepcopy

    doc = deepcopy(declared_batch)
    doc["schema"] = "fluctara.motion.plan.v1"
    for case in doc["cases"]:
        del case["target"]["points"]
    contract("motion.plan").validate(doc)
    return doc


@pytest.fixture
def receipt_file(tmp_path: Path, plan_cli: PlanRunner, planned: Document) -> str:
    receipt = plan_cli(planned, "--freeze-plan")
    assert receipt is not None
    validate_report("motion.plan-receipt", receipt)
    path = tmp_path / "receipt.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    return str(path)


def test_plan_crosses_acquisitions(
    plan_cli: PlanRunner, declared_batch: Document, receipt_file: str
) -> None:
    """A target-only change affects held-out errors, never the reference receipt."""
    pair = declared_batch["cases"][1]
    pair["reference"]["points"][0][0] = -0.0
    pair["fit_indices"].reverse()
    pair["target"]["points"][0][1] += 4
    checked = plan_cli(declared_batch, "--require-plan", receipt_file)
    assert checked is not None
    assert checked == plan_cli(declared_batch)
    assert checked["cases"][1]["local"]["max"] == pytest.approx(4)
    assert set(checked) == {
        "schema",
        "unit",
        "cases",
        "fit_count",
        "reference_modality",
        "target_modality",
    }
    assert "sha256" not in json.dumps(checked)


@pytest.mark.parametrize(
    "change",
    [
        "direction",
        "subject",
        "acquisition",
        "reference",
        "held-out",
        "rows",
        "cases",
        "fit",
        "omit",
    ],
)
def test_plan_drift_refuses_entire_batch(
    change: str, declared_batch: Document, plan_cli: PlanRunner, receipt_file: str
) -> None:
    """One late alteration must not emit even the earlier matched pair."""
    cases = declared_batch["cases"]
    case = cases[1]
    points = case["reference"]["points"]
    match change:
        case "direction":
            declared_batch["target_modality"] = "ct"
        case "subject":
            case["reference"]["subject"] = case["target"]["subject"] = 3
        case "acquisition":
            case["target"]["acquisition"] = 3
        case "reference":
            points[1][0] += 0.001
        case "held-out":
            points[0][0] += 0.001
        case "rows":
            for scan in (case["reference"], case["target"]):
                rows = scan["points"]
                rows[1], rows[2] = rows[2], rows[1]
        case "cases":
            cases.reverse()
        case "fit":
            case["fit_indices"][0] = 0
        case "omit":
            cases.pop()
    plan_cli(declared_batch, "--require-plan", receipt_file, error="does not match")


def test_only_unmeasured_targets_can_be_planned(
    plan_cli: PlanRunner, planned: Document, declared_batch: Document
) -> None:
    """Reject ordinary pairs, legacy batches, and target points in a plan."""
    plan_cli(declared_batch, "--freeze-plan", error="format")
    plan_cli(planned, error="format")
    old = {"unit": "mm", "cases": [{}]}
    plan_cli(old, "--freeze-plan", error="Legacy pairs")
    plan_cli(old, "--require-plan", "unused", error="Legacy pairs")
    planned["cases"][0]["target"]["points"] = declared_batch["cases"][0]["target"]["points"]
    assert not contract("motion.plan").is_valid(planned)
    plan_cli(planned, "--freeze-plan", error="only subject and acquisition")


def test_repeated_planned_reference(plan_cli: PlanRunner, planned: Document) -> None:
    """Detect identical reference clouds even before target points are present."""
    a, b = planned["cases"]
    b["reference"]["points"] = a["reference"]["points"][::-1]
    plan_cli(planned, "--freeze-plan", error="Repeated landmark cloud")


@pytest.mark.parametrize("defect", ["duplicate", "extra", "oversized", "different"])
def test_strict_receipt_file(
    defect: str, declared_batch: Document, plan_cli: PlanRunner, receipt_file: str
) -> None:
    """A malformed receipt must never be ignored or treated as optional."""
    path = Path(receipt_file)
    text = path.read_text(encoding="utf-8")
    message = "does not match"
    if defect == "duplicate":
        text = '{"sha256":"unknown",' + text[1:]
        message = "Duplicate landmark"
    elif defect == "extra":
        text = '{"extra":1,' + text[1:]
    elif defect == "oversized":
        text += " " * 1024
    else:
        text = text.replace('"sha256": "', '"sha256": "0')
    path.write_text(text, encoding="utf-8")
    plan_cli(declared_batch, "--require-plan", receipt_file, error=message)


def test_reference_plan_interoperability(plan_cli: PlanRunner) -> None:
    """Keep externally stored receipts stable across interpreter and platform changes."""
    points = [[i - 12, i * i / 8, -i * 1.5] for i in range(33)]
    case = dict(
        reference=dict(subject=7, acquisition=199, points=points),
        target=dict(subject=7, acquisition=200),
        fit_indices=list(range(1, 33)),
    )
    plan = dict(
        schema="fluctara.motion.plan.v1",
        unit="mm",
        reference_modality="optical",
        target_modality="ct",
        cases=[case],
    )
    assert plan_cli(plan, "--freeze-plan") == {
        "schema": "fluctara.motion.plan-receipt.v1",
        "sha256": "440b01e73fde44ea117546e232e536c79a27d7cd92c6663fd6f67e240f8ceed5",
    }


@pytest.mark.parametrize("receipt", [False, True], ids=["pairs", "plan-receipt"])
@pytest.mark.parametrize("failure", ["missing", "directory", "encoding", "syntax", "root"])
def test_private_input_errors(
    tmp_path: Path,
    declared_batch: Document,
    receipt: bool,
    failure: str,
) -> None:
    """Neither file names nor parser details may disclose a participant to a log."""
    private = tmp_path / "participant-private.json"
    if failure == "directory":
        private.mkdir()
    elif failure == "encoding":
        private.write_bytes(b"\xffprivate")
    elif failure == "syntax":
        private.write_bytes(b'{"private":')
    elif failure == "root":
        private.write_bytes(b'["private"]')

    script = Path(__file__).resolve().parents[2] / "scripts/validate_sensory_cohort.py"
    arguments = [sys.executable, "-B", str(script)]
    if receipt:
        pairs = tmp_path / "batch.json"
        pairs.write_text(json.dumps(declared_batch), encoding="utf-8")
        arguments.extend([str(pairs), "--require-plan"])
    result = subprocess.run(
        [*arguments, str(private)], capture_output=True, text=True, timeout=300, check=False
    )
    assert result.returncode == 2
    assert not result.stdout
    assert "private" not in result.stderr and str(tmp_path) not in result.stderr
    if failure in ("missing", "directory"):
        assert "Cannot read" in result.stderr
    elif failure == "root":
        assert "Expected a landmark document" in result.stderr
    else:
        assert "Invalid landmark data" in result.stderr


def test_completed_cohort(
    tmp_path: Path, plan_cli: PlanRunner, declared_batch: Document, receipt_file: str
) -> None:
    """An independently retained report digest cannot identify the target file alone."""
    import hashlib

    plan = ("--require-plan", receipt_file)
    declared_batch["cases"][0]["target"]["points"][0][1] += 3
    result = plan_cli(declared_batch, *plan)
    run = plan_cli(declared_batch, *plan, "--record-run")
    assert run is not None
    validate_report("motion.cohort-receipt", run)
    assert run == {
        "schema": "fluctara.motion.cohort-receipt.v1",
        "inputs_sha256": hashlib.sha256(json.dumps(declared_batch).encode()).hexdigest(),
        "report_sha256": hashlib.sha256(json.dumps(result).encode()).hexdigest(),
    }
    path = tmp_path / "private-run.json"
    path.write_text(json.dumps(run), encoding="utf-8")
    verify = (*plan, "--verify-run", str(path))
    assert plan_cli(declared_batch, *verify) == result
    # The plan treats fit indices as a set. The final receipt binds the exact file.
    declared_batch["cases"][0]["fit_indices"].reverse()
    assert plan_cli(declared_batch, *plan) == result
    plan_cli(declared_batch, *verify, error="does not match the recorded run")
    declared_batch["cases"][0]["fit_indices"].reverse()
    for key in ("inputs_sha256", "report_sha256"):
        changed = dict(run, **{key: "0" * 64})
        path.write_text(json.dumps(changed), encoding="utf-8")
        plan_cli(declared_batch, *verify, error="does not match the recorded run")
    path.write_bytes(b" " * 1025 + json.dumps(run).encode())
    plan_cli(declared_batch, *verify, error="does not match the recorded run")
    path.write_text('{"schema":"unexpected",' + json.dumps(run)[1:], encoding="utf-8")
    plan_cli(declared_batch, *verify, error="Duplicate")
    path.write_bytes(b'{"schema":')
    plan_cli(declared_batch, *verify, error="Invalid landmark data or receipt")
    path.unlink()
    plan_cli(declared_batch, *verify, error="Cannot read")
    plan_cli(declared_batch, "--record-run", error="requires --require-plan")
    plan_cli(declared_batch, "--verify-run", str(path), error="requires --require-plan")
    plan_cli(declared_batch, *verify, "--record-run", error="not allowed")


def test_rejected_target_replay(
    tmp_path: Path, plan_cli: PlanRunner, declared_batch: Document, receipt_file: str
) -> None:
    """A changed check on a rejected pose leaves every visible score unchanged."""
    rows = [[i, 0, 0] for i in range(33)]
    declared_batch["cases"][1]["target"]["points"] = rows
    plan = ("--require-plan", receipt_file)
    original = plan_cli(declared_batch, *plan)
    assert original is not None and original["cases"][1]["status"] == "pose"
    run = plan_cli(declared_batch, *plan, "--record-run")
    path = tmp_path / "completed.json"
    path.write_text(json.dumps(run), encoding="utf-8")
    rows[0][1] += 1
    assert plan_cli(declared_batch, *plan) == original
    plan_cli(declared_batch, *plan, "--verify-run", str(path), error="recorded run")
