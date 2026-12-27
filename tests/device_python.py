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

import coverage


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
