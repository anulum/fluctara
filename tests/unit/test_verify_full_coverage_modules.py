# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Full-Coverage Module Gate Tests
"""Exercise the Python 100.00% graduated module coverage verifier."""

from __future__ import annotations

import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest
from tools import verify_full_coverage_modules as gate

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _write_measured_fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path]:
    """Create three temporary Python modules and a real branch-measured ``.coverage`` file.

    Measurement executes in a child interpreter so inner ``coverage.Coverage``
    tracing never overwrites an outer coverage tracer on this test module.

    Returns
    -------
    tuple[Path, Path, Path, Path, Path]
        Paths ``(data_file, config_file, full_mod, partial_branch_mod, missing_line_mod)``.
    """
    full_mod = tmp_path / "full_mod.py"
    partial_branch_mod = tmp_path / "partial_branch_mod.py"
    missing_line_mod = tmp_path / "missing_line_mod.py"

    full_mod.write_text(
        "def classify(flag: bool) -> int:\n    if flag:\n        return 1\n    return 0\n",
        encoding="utf-8",
    )
    partial_branch_mod.write_text(
        "def choose(flag: bool) -> int:\n"
        "    out = 0\n"
        "    if flag:\n"
        "        out = 1\n"
        "    return out\n",
        encoding="utf-8",
    )
    missing_line_mod.write_text(
        "def step(flag: bool) -> int:\n    if flag:\n        return 1\n    return 2\n",
        encoding="utf-8",
    )

    config_file = tmp_path / "cov.ini"
    config_file.write_text(
        "[run]\nbranch = true\n[report]\nprecision = 2\n",
        encoding="utf-8",
    )
    data_file = tmp_path / ".coverage"
    driver = tmp_path / "measure_driver.py"
    driver.write_text(
        "from pathlib import Path\n"
        "import coverage\n"
        f"root = Path({str(tmp_path)!r})\n"
        "cov = coverage.Coverage(\n"
        f"    data_file={str(data_file)!r},\n"
        f"    config_file={str(config_file)!r},\n"
        "    source=[str(root)],\n"
        ")\n"
        "def run_mod(name: str) -> dict[str, object]:\n"
        "    path = root / name\n"
        "    ns: dict[str, object] = {}\n"
        "    exec(compile(path.read_text(encoding='utf-8'), str(path), 'exec'), ns)\n"
        "    return ns\n"
        "cov.start()\n"
        "ns1 = run_mod('full_mod.py')\n"
        "assert ns1['classify'](True) == 1 and ns1['classify'](False) == 0\n"
        "ns2 = run_mod('partial_branch_mod.py')\n"
        "assert ns2['choose'](True) == 1\n"
        "ns3 = run_mod('missing_line_mod.py')\n"
        "assert ns3['step'](True) == 1\n"
        "cov.stop()\n"
        "cov.save()\n",
        encoding="utf-8",
    )
    child_env = dict(os.environ)
    child_env.pop("COVERAGE_FILE", None)
    child_env.pop("COVERAGE_PROCESS_START", None)
    child_env.pop("COVERAGE_PROCESS_CONFIG", None)
    subprocess.run([sys.executable, str(driver)], check=True, env=child_env)
    return data_file, config_file, full_mod, partial_branch_mod, missing_line_mod


def test_recorded_groups_are_non_empty_and_match_tracked_repository_files() -> None:
    """Every recorded full-coverage group is well formed and resolves to real files."""
    assert len(gate.FULL_COVERAGE_GROUPS) == 160
    for group in gate.FULL_COVERAGE_GROUPS:
        assert group
        for pattern in group:
            assert pattern == pattern.strip() and pattern
            matches = [path for path in _REPO_ROOT.glob(pattern) if path.is_file()]
            assert matches, f"pattern matches no repository file: {pattern}"


def test_verify_groups_passes_when_all_groups_reach_100_percent(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exit 0 and print confirmation when every configured group reaches 100.00%."""
    data_file, config_file, full_mod, _, _ = _write_measured_fixture(tmp_path)
    groups = ((str(full_mod),),)
    assert gate.verify_groups(data_file, groups, config_file=str(config_file)) == []

    rc = gate.main(
        ["--data-file", str(data_file), "--config-file", str(config_file)], groups=groups
    )
    assert rc == 0
    assert "Verified 1 full-coverage module groups at 100.00%." in capsys.readouterr().out


def test_verify_groups_reports_every_group_below_100_percent_and_unmatched_patterns(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Report all partial-branch, missing-line and unmatched groups in one pass."""
    data_file, config_file, full_mod, partial_branch_mod, missing_line_mod = (
        _write_measured_fixture(tmp_path)
    )
    groups = (
        (str(full_mod),),
        (str(partial_branch_mod),),
        (str(missing_line_mod),),
        (str(tmp_path / "unmeasured.py"),),
    )
    failures = gate.verify_groups(data_file, groups, config_file=str(config_file))
    assert len(failures) == 3
    assert "fell below 100.00%" in failures[0]
    assert "partial_branch_mod.py" in failures[0]
    assert "fell below 100.00%" in failures[1]
    assert "missing_line_mod.py" in failures[1]
    assert "No data to report" in failures[2]

    rc = gate.main(
        ["--data-file", str(data_file), "--config-file", str(config_file)], groups=groups
    )
    assert rc == 1
    stderr = capsys.readouterr().err
    assert "partial_branch_mod.py" in stderr
    assert "missing_line_mod.py" in stderr
    assert "unmeasured.py" in stderr


def test_verify_groups_fails_closed_on_missing_data_file_or_empty_group_list(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing .coverage files and empty group lists fail closed with exit 1."""
    missing = tmp_path / "absent.coverage"
    missing_failures = gate.verify_groups(missing, (("src/fluctara/config.py",),))
    assert missing_failures == [f"coverage data file is missing: {missing}"]

    data_file, config_file, _, _, _ = _write_measured_fixture(tmp_path)
    empty_failures = gate.verify_groups(data_file, (), config_file=str(config_file))
    assert empty_failures == ["no full-coverage module groups configured"]

    rc = gate.main(["--data-file", str(missing)])
    assert rc == 1
    assert "coverage data file is missing" in capsys.readouterr().err


def test_script_entrypoint_exits_with_main_return_code(tmp_path: Path) -> None:
    """Running the module as a script exits with ``main``'s return status."""
    script = _REPO_ROOT / "tools" / "verify_full_coverage_modules.py"
    missing = tmp_path / "missing"
    saved_argv = sys.argv[:]
    try:
        sys.argv[:] = [str(script), "--data-file", str(missing)]
        with pytest.raises(SystemExit) as result:
            runpy.run_path(str(script), run_name="__main__")
        assert result.value.code == 1
    finally:
        sys.argv[:] = saved_argv
    completed = subprocess.run(
        [sys.executable, str(script), "--data-file", str(missing)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 1
    assert "coverage data file is missing" in completed.stderr
