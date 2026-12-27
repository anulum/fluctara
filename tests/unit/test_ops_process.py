# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operator command execution tests
"""Every operator command runs a real argument vector without a shell, or is refused first."""

from __future__ import annotations

import os
import sys
from typing import Any

import pytest

from fluctara.ops._process import run_command, run_text, start_recorder


@pytest.mark.parametrize("argv", [(), ("",), ["echo", "list"], "echo"])
def test_every_runner_refuses_an_invalid_argument_vector(argv: Any) -> None:
    """An empty, blank, list or string vector is refused before any process starts."""
    environment = dict(os.environ)
    with pytest.raises(ValueError, match="non-empty argument vector"):
        run_command(argv, env=environment, timeout=5)
    with pytest.raises(ValueError, match="non-empty argument vector"):
        run_text(argv, env=environment, timeout=5)
    with pytest.raises(ValueError, match="non-empty argument vector"):
        start_recorder(argv, env=environment)


def test_runners_execute_the_real_command_without_a_shell() -> None:
    """Shell syntax stays a literal argument; binary and text capture keep their types."""
    environment = dict(os.environ)
    program = ("import sys; sys.stdout.write(sys.argv[1])",)
    binary = run_command((sys.executable, "-c", *program, "$HOME;x"), env=environment, timeout=120)
    text = run_text((sys.executable, "-c", *program, "a b"), env=environment, timeout=120)
    assert (binary.returncode, binary.stdout) == (0, b"$HOME;x")
    assert (text.returncode, text.stdout) == (0, "a b")
    recorder = start_recorder((sys.executable, "-c", "pass"), env=environment)
    assert recorder.wait(timeout=120) == 0
