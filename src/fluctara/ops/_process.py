# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operator command execution
"""Execute recovery and audio commands with an explicit environment and no shell."""

import subprocess
from collections.abc import Mapping


def run_command(
    argv: tuple[str, ...], *, env: Mapping[str, str], timeout: float
) -> subprocess.CompletedProcess[bytes]:
    """Capture binary output so archive inspection never decodes operator data."""
    return subprocess.run(
        _arguments(argv), shell=False, env=env, timeout=timeout, check=False, capture_output=True
    )


def run_text(
    argv: tuple[str, ...], *, env: Mapping[str, str], timeout: float
) -> subprocess.CompletedProcess[str]:
    """Capture text output for tools that report the local audio inventory."""
    return subprocess.run(
        _arguments(argv),
        shell=False,
        env=env,
        timeout=timeout,
        check=False,
        capture_output=True,
        text=True,
    )


def start_recorder(argv: tuple[str, ...], *, env: Mapping[str, str]) -> subprocess.Popen[bytes]:
    """Launch the recorder with disconnected standard streams and caller-owned lifetime."""
    return subprocess.Popen(
        _arguments(argv),
        shell=False,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _arguments(argv: tuple[str, ...]) -> tuple[str, ...]:
    """Reject an empty argument tuple or an empty executable name before starting a process."""
    if not isinstance(argv, tuple) or not argv or not argv[0]:
        raise ValueError("A non-empty argument vector is required")
    return argv
