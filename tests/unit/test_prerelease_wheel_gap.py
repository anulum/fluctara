# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Only missing wheels excuse a prerelease that cannot be tested
"""Only wheels that are not published yet excuse a prerelease from its test.

The reports are the output of uv 0.14.0 for CPython 3.16.0a3 on 29 December 2026.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from tools.prerelease_wheel_gap import missing_wheels

ROOT = Path(__file__).resolve().parents[2]
FULL_PROFILE = ROOT / "tests/fixtures/uv_prerelease_without_wheels.txt"
DIRECT = """error: No solution found when resolving dependencies
  cause: Because psycopg-binary>=3.3.4 has no wheels with a matching Python ABI tag \
(e.g., `cp316`) and you require psycopg-binary>=3.3.4, we can conclude that your requirements \
are unsatisfiable.
"""
CONFLICT = """error: No solution found when resolving dependencies
  cause: Because fastapi>=0.170.1 depends on starlette>=1.6.0 and you require fastapi==0.170.1, \
we can conclude that you require starlette>=1.6.0.
         And because you require starlette<0.40, we can conclude that your requirements are \
unsatisfiable.
"""
UNKNOWN_VERSION = """error: No solution found when resolving dependencies
  cause: Because only annotated-types<=0.9.0 is available and you require annotated-types>=99, \
we can conclude that your requirements are unsatisfiable.
"""


def test_the_report_of_the_full_profile_names_the_one_project() -> None:
    """Seven releases without a wheel are one missing project."""
    report = FULL_PROFILE.read_text(encoding="utf-8")
    assert missing_wheels(report, "cp316") == ["psycopg-binary"]


def test_a_direct_requirement_without_a_wheel_is_named() -> None:
    """The shorter form of the report has no chain of conclusions."""
    assert missing_wheels(DIRECT, "cp316") == ["psycopg-binary"]


@pytest.mark.parametrize(
    "report",
    [CONFLICT, UNKNOWN_VERSION, DIRECT + UNKNOWN_VERSION, "error: Failed to fetch the index", ""],
    ids=["conflict", "unknown version", "wheel and unknown version", "network", "empty"],
)
def test_every_other_reason_stays_a_failure(report: str) -> None:
    """A second reason beside a missing wheel is enough to refuse the excuse."""
    assert missing_wheels(report, "cp316") == []


def test_a_wheel_missing_for_another_interpreter_is_no_excuse() -> None:
    """The tag has to be the one of the interpreter under test."""
    assert missing_wheels(DIRECT, "cp314") == []


@pytest.mark.parametrize(
    ("report", "code", "printed"),
    [(DIRECT, 0, "no cp316 wheel is published for psycopg-binary\n"), (CONFLICT, 1, "")],
    ids=["missing wheel", "conflict"],
)
def test_the_command_answers_by_its_exit_code(
    tmp_path: Path, report: str, code: int, printed: str
) -> None:
    """The compatibility script reads the exit code and shows the printed line."""
    path = tmp_path / "resolution.txt"
    path.write_text(report, encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "-I", str(ROOT / "tools/prerelease_wheel_gap.py"), str(path), "cp316"],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert (done.returncode, done.stdout) == (code, printed)
