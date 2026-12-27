# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local suite boundary integration
"""Verify refusal boundaries without running the full local test suite."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_default_invocation_cannot_create_or_run_a_replica(tmp_path: Path) -> None:
    """The real command refuses before installing dependencies or running tests."""
    (tmp_path / "tools").mkdir()
    shutil.copy2(ROOT / "tools/_process.py", tmp_path / "tools/_process.py")
    shutil.copy2(ROOT / "tools/__init__.py", tmp_path / "tools/__init__.py")
    script = tmp_path / "tools/ci_suite.py"
    shutil.copyfile(ROOT / "tools/ci_suite.py", script)
    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert result.returncode == 2
    assert "--run-full-suite" in result.stderr
    assert not list(tmp_path.glob(".venv-ci-*"))


def test_broken_native_extension_cannot_masquerade_as_python_only(tmp_path: Path) -> None:
    """The real subprocess probe detects a module even when importing it fails."""
    (tmp_path / "tools").mkdir()
    shutil.copy2(ROOT / "tools/_process.py", tmp_path / "tools/_process.py")
    shutil.copy2(ROOT / "tools/__init__.py", tmp_path / "tools/__init__.py")
    shutil.copyfile(ROOT / "tools/ci_suite.py", tmp_path / "tools/ci_suite.py")
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    binary = tmp_path / f".venv-ci-py{version}/bin"
    binary.mkdir(parents=True)
    (binary / "python").symlink_to(sys.executable)
    (tmp_path / "fluctara_engine.py").write_text("raise ImportError('broken native dependency')\n")
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            f"from tools.ci_suite import confirm_replica; confirm_replica('{version}')",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert result.returncode != 0
    assert "compiled extension" in result.stderr
