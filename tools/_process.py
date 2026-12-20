# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Project command execution
"""Run repository maintenance commands without shell interpretation."""

import subprocess
from collections.abc import Mapping
from pathlib import Path


def run_command(
    argv: list[str],
    *,
    cwd: Path | None = None,
    capture_output: bool = True,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute a command with literal arguments and let the caller classify its status."""
    if not isinstance(argv, list) or not argv or not argv[0]:
        raise ValueError("A non-empty argument list is required")
    return subprocess.run(
        argv,
        shell=False,
        check=False,
        text=True,
        capture_output=capture_output,
        cwd=cwd,
        env=env,
        timeout=timeout,
    )
