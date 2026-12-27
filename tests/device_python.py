# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device installation checks
"""Run Python against the packages chosen by a device installation test."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import coverage


def device_path_without_engine(folder: Path) -> str:
    """Keep the interpreter's installed packages except the optional native engine."""
    paths = [str(folder)]
    for index, entry in enumerate(sys.path):
        root = Path(entry).resolve()
        if any(root.glob("fluctara_engine*")):
            dependencies = folder / f"packages-{index}"
            dependencies.mkdir()
            for item in root.iterdir():
                if not item.name.startswith(("fluctara_engine", "fluctara_python-")):
                    (dependencies / item.name).symlink_to(item, target_is_directory=item.is_dir())
            root = dependencies
        paths.append(str(root))
    return os.pathsep.join(paths)


def run_device_python(
    script: str,
    *arguments: str,
    pythonpath: str,
    **settings: str,
) -> subprocess.CompletedProcess[str]:
    """Run a script without adding its directory or reopening the user's site packages."""
    env = {**os.environ, **settings, "PYTHONPATH": pythonpath}
    command = [sys.executable, "-B", "-P", "-S"]
    measured = coverage.Coverage.current()
    if measured is not None:
        env["COVERAGE_FILE"] = str(measured.get_option("run:data_file"))
        command.extend(["-m", "coverage", "run", "--parallel-mode"])
    result = subprocess.run(
        [*command, script, *arguments], env=env, capture_output=True, text=True, timeout=300
    )
    assert result.returncode == 0, result.stderr
    return result
