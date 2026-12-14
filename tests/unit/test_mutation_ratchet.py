# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mutation ratchet unit tests
"""Verify exact rational score comparison and fail-closed safety-target enforcement."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path

import pytest
from tools import mutation_ratchet as mr


def _write_json(path: Path, payload: object) -> Path:
    """Write a JSON document creating parent directories as needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _valid_python_report(*, killed: int = 189, survived: int = 18) -> dict[str, object]:
    """Build a valid Mutmut CI/CD stats document."""
    return {
        "killed": killed,
        "survived": survived,
        "no_tests": 0,
        "total": killed + survived,
        "skipped": 0,
        "suspicious": 0,
        "timeout": 0,
        "segfault": 0,
        "check_was_interrupted_by_user": 0,
    }


def _valid_rust_report(
    *,
    caught: int = 16,
    missed: int = 1,
    unviable: int = 8,
    timeout: int = 0,
    with_baseline: bool = True,
) -> dict[str, object]:
    """Build a valid Cargo Mutants outcomes document."""
    outcomes: list[object] = (
        [{"scenario": "Baseline", "summary": "Success"}] if with_baseline else []
    )
    return {
        "outcomes": outcomes,
        "caught": caught,
        "missed": missed,
        "unviable": unviable,
        "timeout": timeout,
        "total_mutants": caught + missed + unviable,
    }


def test_mutation_score_validation_and_exact_comparison() -> None:
    """Invalid totals fail closed and exact rational ratios compare without rounding."""
    assert mr.MutationScore(2, 3).meets(mr.MutationScore(4, 6))
    assert mr.MutationScore(3, 4).meets(mr.MutationScore(2, 3))
    assert not mr.MutationScore(1, 3).meets(mr.MutationScore(1, 2))
    for caught, viable in ((0, 0), (-1, 1), (3, 2)):
        with pytest.raises(ValueError, match="Invalid mutation totals"):
            mr.MutationScore(caught, viable)


def test_report_parsing_and_scoring_reject_malformed_inputs(tmp_path: Path) -> None:
    """Non-object JSON, Boolean counts, bad flags and unclassified totals all raise."""
    not_obj = _write_json(tmp_path / "list.json", [1, 2, 3])
    with pytest.raises(ValueError, match="Expected a JSON object"):
        mr._read_report(not_obj)

    for bad_value in (True, False, -1, "3", None):
        with pytest.raises(ValueError, match="Missing or invalid mutation count"):
            mr._count({"killed": bad_value}, "killed")

    for error_key in (
        "skipped",
        "suspicious",
        "timeout",
        "segfault",
        "check_was_interrupted_by_user",
    ):
        report = _valid_python_report()
        report[error_key] = 1
        with pytest.raises(ValueError, match=f"Python mutation run reported {error_key}"):
            mr._python_score(report)

    unclassified_py = _valid_python_report()
    unclassified_py["total"] = 999
    with pytest.raises(ValueError, match="Python mutation report has unclassified results"):
        mr._python_score(unclassified_py)

    with pytest.raises(ValueError, match="lacks a successful unmutated baseline"):
        mr._rust_score(_valid_rust_report(with_baseline=False))
    with pytest.raises(ValueError, match="lacks a successful unmutated baseline"):
        mr._rust_score({"outcomes": "not-a-list"})
    with pytest.raises(ValueError, match="Rust mutation run timed out"):
        mr._rust_score(_valid_rust_report(timeout=1))
    unclassified_rs = _valid_rust_report()
    unclassified_rs["total_mutants"] = 999
    with pytest.raises(ValueError, match="Rust mutation report has unclassified results"):
        mr._rust_score(unclassified_rs)

    with pytest.raises(ValueError, match="No mutation baseline for safety_rust"):
        mr._baseline_score({"python": {"caught": 1, "viable": 1}}, "safety_rust")


def test_main_enforces_python_rust_and_safety_rust_baselines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The CLI resolves the sibling safety-supervisor report by default and fails closed."""
    baseline = _write_json(
        tmp_path / "baseline.json",
        {
            "python": {"caught": 189, "viable": 207},
            "rust": {"caught": 16, "viable": 17},
            "safety_rust": {"caught": 87, "viable": 154},
        },
    )
    py_stats = _write_json(tmp_path / "mutants/mutmut-cicd-stats.json", _valid_python_report())
    rs_out = _write_json(tmp_path / "fluctara-rs/mutants.out/outcomes.json", _valid_rust_report())
    safety_out = _write_json(
        tmp_path / "fluctara-rs/safety-mutants/mutants.out/outcomes.json",
        _valid_rust_report(caught=87, missed=67, unviable=12),
    )

    mr.main([str(baseline), str(py_stats), str(rs_out)])
    stdout = capsys.readouterr().out
    assert "python: caught 189/207 viable mutants" in stdout
    assert "rust: caught 16/17 viable mutants" in stdout
    assert "safety_rust: caught 87/154 viable mutants" in stdout

    # Explicit --safety-rust override works too.
    custom_safety = _write_json(
        tmp_path / "custom/outcomes.json",
        _valid_rust_report(caught=88, missed=66, unviable=12),
    )
    mr.main([str(baseline), str(py_stats), str(rs_out), "--safety-rust", str(custom_safety)])
    assert "safety_rust: caught 88/154 viable mutants" in capsys.readouterr().out

    # Baseline without safety_rust stays backward-compatible.
    two_target_baseline = _write_json(
        tmp_path / "two_target.json",
        {"python": {"caught": 189, "viable": 207}, "rust": {"caught": 16, "viable": 17}},
    )
    mr.main([str(two_target_baseline), str(py_stats), str(rs_out)])
    assert "safety_rust:" not in capsys.readouterr().out

    # Regressing safety_rust below baseline fails closed.
    regressed_safety = _write_json(
        tmp_path / "regressed/outcomes.json",
        _valid_rust_report(caught=86, missed=68, unviable=12),
    )
    with pytest.raises(SystemExit, match="safety_rust mutation score 86/154 is below"):
        mr.main([str(baseline), str(py_stats), str(rs_out), "--safety-rust", str(regressed_safety)])

    # Missing default safety_rust report fails closed when safety_rust is declared.
    safety_out.unlink()
    with pytest.raises(SystemExit):
        mr.main([str(baseline), str(py_stats), str(rs_out)])


def test_script_entrypoint_executes_main(tmp_path: Path) -> None:
    """Running tools/mutation_ratchet.py as __main__ validates reports and exits cleanly."""
    baseline = _write_json(
        tmp_path / "baseline.json",
        {
            "python": {"caught": 6, "viable": 6},
            "rust": {"caught": 16, "viable": 17},
            "safety_rust": {"caught": 87, "viable": 154},
        },
    )
    py_stats = _write_json(
        tmp_path / "mutants/mutmut-cicd-stats.json", _valid_python_report(killed=6, survived=0)
    )
    rs_out = _write_json(tmp_path / "fluctara-rs/mutants.out/outcomes.json", _valid_rust_report())
    _write_json(
        tmp_path / "fluctara-rs/safety-mutants/mutants.out/outcomes.json",
        _valid_rust_report(caught=87, missed=67, unviable=12),
    )
    saved_argv = list(sys.argv)
    try:
        sys.argv = ["tools/mutation_ratchet.py", str(baseline), str(py_stats), str(rs_out)]
        runpy.run_path(str(Path(mr.__file__).resolve()), run_name="__main__")
    finally:
        sys.argv = saved_argv
