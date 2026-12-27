# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Python command and lint contracts
"""Check the supported module entry points and the production comment policy."""

import os
import re
import subprocess
import sys
import tokenize
from pathlib import Path

import pytest
from tools._process import run_command

ROOT = Path(__file__).resolve().parents[2]


def test_production_files_have_no_noqa_comments() -> None:
    """Scan comment tokens so examples inside strings remain valid."""
    violations: list[str] = []
    for directory in ("src", "tools"):
        for path in (ROOT / directory).rglob("*.py"):
            with path.open("rb") as stream:
                violations.extend(
                    f"{path.relative_to(ROOT)}:{token.start[0]}"
                    for token in tokenize.tokenize(stream.readline)
                    if token.type == tokenize.COMMENT
                    and re.search(r"#\s*(?:(?:ruff|flake8):\s*)?noqa\b", token.string, re.I)
                )
    assert not violations, violations


@pytest.mark.parametrize(
    "module",
    (
        "build_offer_previews",
        "build_offer_videos",
        "build_offer_releases",
        "verify_offer_video_release",
        "export_offer_phase_plans",
        "export_offer_skus",
        "sweep_figures",
    ),
)
def test_module_help_without_pythonpath(module: str) -> None:
    """Start the real module from the checkout with no injected package search path."""
    result = subprocess.run(
        [sys.executable, "-m", f"tools.{module}", "--help"],
        cwd=ROOT,
        env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"},
        text=True,
        capture_output=True,
        timeout=300,
        check=True,
    )
    assert "--help" in result.stdout


def test_maintenance_arguments_remain_literal(tmp_path: Path) -> None:
    """Pass shell syntax as one literal argument and retain the child exit code."""
    value = "$(touch marker) two words"
    result = run_command(
        [sys.executable, "-c", "import sys; print(sys.argv[1]); sys.exit(3)", value],
        cwd=tmp_path,
    )
    assert result.returncode == 3
    assert result.stdout.strip() == value
    assert not (tmp_path / "marker").exists()
