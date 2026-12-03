# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Negative controls for the lint, type and coverage gates
"""Prove that the lint, type and coverage gates refuse a known-bad input.

Each control runs the tool CI runs, with this repository's configuration, once on an
input that must be refused and once on the corrected input that must pass. A
configuration change that silently disables a rule, strict typing or the coverage floor
therefore fails here instead of letting every later change through.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = ROOT / "pyproject.toml"


def _run(
    *args: str, source: str | None = None, cwd: Path = ROOT
) -> subprocess.CompletedProcess[str]:
    """Run one tool through this interpreter, as CI's virtual environment does."""
    return subprocess.run(
        [sys.executable, "-m", *args],
        input=source,
        capture_output=True,
        text=True,
        cwd=cwd,
        check=False,
        timeout=120,
    )


def _ruff_codes(source: str) -> tuple[int, list[str]]:
    """Return ruff's exit status and rule codes for ``source`` checked as a file under src/."""
    result = _run(
        "ruff",
        "check",
        "--output-format=concise",
        "--stdin-filename",
        "src/fluctara/calibration_probe.py",
        "-",
        source=source,
    )
    return result.returncode, re.findall(r":\d+:\d+: ([A-Z]+[0-9]+)", result.stdout)


def _mypy(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    """Type-check ``source`` as one module with this repository's mypy configuration."""
    probe = tmp_path / "calibration_probe.py"
    probe.write_text(source, encoding="utf-8")
    return _run(
        "mypy",
        "--config-file",
        str(PYPROJECT),
        "--no-incremental",
        "--cache-dir",
        str(tmp_path / "mypy-cache"),
        str(probe),
    )


def test_the_lint_gate_refuses_an_unused_import_and_accepts_it_used() -> None:
    """Ruff with this configuration reports F401 for an unused import and nothing once used."""
    assert _ruff_codes("import os\n") == (1, ["F401"])
    assert _ruff_codes("import os\n\nprint(os.sep)\n") == (0, [])


def test_the_type_gate_is_strict_and_refuses_an_unannotated_function(tmp_path: Path) -> None:
    """Strict mypy refuses a function without annotations and accepts the annotated one."""
    refused = _mypy(tmp_path, "def echo(value):\n    return value\n")
    assert refused.returncode == 1
    assert "[no-untyped-def]" in refused.stdout

    accepted = _mypy(tmp_path, "def echo(value: int) -> int:\n    return value\n")
    assert accepted.returncode == 0, accepted.stdout


def test_the_coverage_floor_refuses_a_run_below_it(tmp_path: Path) -> None:
    """coverage.py with the configured floor exits 2 below it and 0 at full coverage."""
    settings = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    floor = settings["tool"]["coverage"]["report"]["fail_under"]
    assert 0 < floor <= 100
    probe = tmp_path / "probe.py"
    data = str(tmp_path / ".coverage")

    def report(called: str) -> subprocess.CompletedProcess[str]:
        probe.write_text(
            f"def used():\n    return 1\n\n\ndef unused():\n    return 2\n\n\n{called}\n",
            encoding="utf-8",
        )
        ran = _run("coverage", "run", "--branch", f"--data-file={data}", str(probe), cwd=tmp_path)
        assert ran.returncode == 0, ran.stderr
        return _run(
            "coverage", "report", f"--data-file={data}", f"--fail-under={floor}", cwd=tmp_path
        )

    # Four of five statements run: 80 %, below every floor this project has had.
    # Since coverage.py 7.17.1 the message shows the total at the floor's own decimals.
    refused = report("used()")
    assert refused.returncode == 2
    decimals = 0 if floor == int(floor) else -int(Decimal(str(floor)).as_tuple().exponent)
    assert f"total of {80:.{decimals}f} is less than fail-under" in refused.stdout + refused.stderr

    accepted = report("used()\nunused()")
    assert accepted.returncode == 0, accepted.stdout
