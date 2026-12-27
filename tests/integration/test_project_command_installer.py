# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Project launcher installation integration
"""Exercise the real installer and generated shell launchers in isolated directories."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
COMMANDS = ("documentation_audit", "scoped_gate", "ci_suite", "environment_report")


def fixture_repository(tmp_path: Path) -> Path:
    """Copy the installer into a path containing literal shell substitution syntax."""
    root = tmp_path / "checkout $(touch INJECTED) 'quoted'"
    (root / "tools").mkdir(parents=True)
    shutil.copy2(ROOT / "tools/_process.py", root / "tools/_process.py")
    shutil.copyfile(
        ROOT / "tools/install_project_commands.py", root / "tools/install_project_commands.py"
    )
    for command in COMMANDS:
        (root / "tools" / f"{command}.py").write_text(
            "import argparse; argparse.ArgumentParser().parse_args()\n"
        )
    return root


def run_installer(
    root: Path, destination: Path, *arguments: str
) -> subprocess.CompletedProcess[str]:
    """Run the copied installer's public command with a private destination."""
    return subprocess.run(
        [
            sys.executable,
            str(root / "tools/install_project_commands.py"),
            "--destination",
            str(destination),
            *arguments,
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )


def test_installed_launchers_run_with_literal_paths_and_uninstall(tmp_path: Path) -> None:
    """Shell metacharacters remain path data and uninstall removes owned launchers."""
    root = fixture_repository(tmp_path)
    destination = tmp_path / "commands"
    result = run_installer(root, destination)
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(list(destination.iterdir())) == 4
    for command in destination.iterdir():
        help_result = subprocess.run(
            [str(command), "--help"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
        assert help_result.returncode == 0
        assert "usage:" in help_result.stdout
    assert not (root / "INJECTED").exists()
    assert run_installer(root, destination, "--uninstall").returncode == 0
    assert not list(destination.iterdir())


@pytest.mark.parametrize("kind", ["dangling-link", "marked-foreign-file", "repository-link"])
def test_foreign_commands_survive_install_and_uninstall(tmp_path: Path, kind: str) -> None:
    """Neither a marker mention nor a symlink grants ownership to this installer."""
    root = fixture_repository(tmp_path)
    destination = tmp_path / "commands"
    destination.mkdir()
    foreign = destination / "fluctara-doc-audit"
    if kind == "marked-foreign-file":
        foreign.write_text("#!/bin/sh\n# unrelated\n# fluctara project command launcher\n")
        before = foreign.read_bytes()
    else:
        target = (
            root / "tools/documentation_audit.py"
            if kind == "repository-link"
            else tmp_path / "absent"
        )
        foreign.symlink_to(target)
        before = bytes(str(foreign.readlink()), "utf8")
    assert run_installer(root, destination).returncode == 1
    assert run_installer(root, destination, "--uninstall").returncode == 0
    after = bytes(str(foreign.readlink()), "utf8") if foreign.is_symlink() else foreign.read_bytes()
    assert after == before


def test_failed_reinstallation_preserves_the_previous_launcher(tmp_path: Path) -> None:
    """A failed real help probe never destroys the previously installed command."""
    root = fixture_repository(tmp_path)
    destination = tmp_path / "commands"
    assert run_installer(root, destination).returncode == 0
    command = destination / "fluctara-doc-audit"
    before = command.read_bytes()
    (root / "tools/documentation_audit.py").write_text("raise SystemExit(17)\n")
    result = run_installer(root, destination)
    assert result.returncode == 1
    assert command.read_bytes() == before
    assert len(list(destination.iterdir())) == 4
