# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual bounded codec launcher qualification
"""Exercise the public process launcher and inherited operator limits through real exec."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from fluctara.studio.export_encoder import bounded_encoder_command


@pytest.mark.parametrize("bound", [True, 0, -1, 2**32 + 65537])
def test_native_command_refuses_unsupported_bounds_without_exec(bound: int) -> None:
    """The public native-command path enforces the same exact integer bounds as the CLI."""
    with pytest.raises(ValueError):
        bounded_encoder_command([sys.executable], bound)


def test_native_command_refuses_missing_executable_without_fallback() -> None:
    """An unresolved controller command never produces an unbounded alternate executable."""
    for command in ([], ["/unavailable/studio-codec"]):
        with pytest.raises((ValueError, OSError)):
            bounded_encoder_command(command, 4096)


@pytest.mark.parametrize("bound", ["0", "-1", str(2**32 + 65537)])
def test_invalid_encoder_limit_refuses_before_exec(bound: str) -> None:
    """Malformed or unsupported file bounds cannot launch the selected executable."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "fluctara.studio.export_encoder",
            "--max-file-bytes",
            bound,
            "--",
            "/usr/bin/true",
        ],
        capture_output=True,
        timeout=120,
    )
    assert result.returncode == 1
    assert result.stdout == result.stderr == b""


@pytest.mark.parametrize("command", [[], ["/unavailable/studio-codec"]])
def test_missing_encoder_command_has_fixed_silent_refusal(command: list[str]) -> None:
    """Empty command and failed real exec do not emit raw exception or interpreter text."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "fluctara.studio.export_encoder",
            "--max-file-bytes",
            "262144",
            *command,
        ],
        capture_output=True,
        timeout=120,
    )
    assert result.returncode == 1
    assert result.stdout == result.stderr == b""


@pytest.mark.parametrize("entry", ["exec", "native-command"])
def test_existing_stricter_operator_file_limit_survives_actual_exec(entry: str) -> None:
    """The replacement process observes the operator's lower hard limit, not a raised budget."""
    script = """
import resource,sys,subprocess
from fluctara.studio.export_encoder import execute_bounded_encoder,bounded_encoder_command
resource.setrlimit(resource.RLIMIT_FSIZE,(1048576,1048576))
command=[sys.executable,'-S','-c',
    'import json,resource;print(json.dumps(resource.getrlimit(resource.RLIMIT_FSIZE)))']
"""
    script += (
        "execute_bounded_encoder(command,2097152)"
        if entry == "exec"
        else "subprocess.run(bounded_encoder_command(command,2097152),check=True)"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    assert json.loads(result.stdout) == [1048576, 1048576]
    assert result.stderr == ""


def test_unavailable_kernel_limiter_refuses_before_encoder_execution(tmp_path: Path) -> None:
    """A real executable lookup failure cannot run an unbounded codec as a fallback."""
    empty = tmp_path / "empty-path"
    empty.mkdir(mode=0o700)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "fluctara.studio.export_encoder",
            "--max-file-bytes",
            "262144",
            "--",
            "/usr/bin/true",
        ],
        env={**os.environ, "PATH": str(empty)},
        capture_output=True,
        timeout=120,
    )
    assert result.returncode == 1
    assert result.stdout == result.stderr == b""
