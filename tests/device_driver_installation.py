# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optional device driver installations
"""Run an independent interpreter with a specified part of the installed SDK missing."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Literal

import coverage

Driver = Literal["bleak", "brainflow", "pylsl"]
INSTALLATIONS = ("absent", "metadata-only", "missing-library", "unversioned")


def _search_path(folder: Path, driver: Driver, installation: str) -> str:
    """Build an isolated dependency path without modifying the installed SDK."""
    metadata = f"{driver}-*.dist-info"
    paths = []
    for index, entry in enumerate(sys.path):
        root = Path(entry).resolve()
        if (root / driver).is_dir() or any(root.glob(metadata)):
            view = folder / str(index)
            view.mkdir()
            for item in root.iterdir():
                if item.name == driver and installation != "unversioned":
                    if installation == "missing-library":
                        # Keep the installed Python loader, withholding only its native libraries.
                        package = view / item.name
                        package.mkdir()
                        for source in item.glob("*.py"):
                            shutil.copyfile(source, package / source.name)
                    continue
                if installation in {"absent", "unversioned"} and item.match(metadata):
                    continue
                (view / item.name).symlink_to(item, target_is_directory=item.is_dir())
            root = view
        paths.append(str(root))
    return os.pathsep.join(paths)


def check_installation(
    folder: Path,
    installation: str,
    script: str,
    *,
    driver: Driver,
    timeout: int,
    **settings: str,
) -> str:
    """Run the checks in a child that cannot see the parent's imports or reopen site-packages."""
    if installation not in INSTALLATIONS:
        raise ValueError(installation)
    env = {**os.environ, **settings, "PYTHONPATH": _search_path(folder, driver, installation)}
    command = [sys.executable, "-B", "-P", "-S"]
    measured = coverage.Coverage.current()
    if measured is not None:
        env["COVERAGE_FILE"] = str(measured.get_option("run:data_file"))
        command.extend(["-m", "coverage", "run", "--parallel-mode"])
    result = subprocess.run(
        [*command, script, installation, str(folder)],
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
    )
    assert result.returncode == 0, result.stderr
    assert "Exception ignored" not in result.stderr
    assert str(folder) not in result.stderr
    return result.stdout
