# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Hang Diagnostics
"""A hung test run must show where it is stuck.

pytest-timeout ends a slow test with an alarm signal. When the signal cannot
reach the main thread, the test neither fails nor reports, and a CI job runs
silently into its step limit. ``faulthandler_timeout`` in ``pyproject.toml``
writes every thread's stack from a watchdog thread instead. These tests check
that its value waits for every per-test limit and fires before every job or step
limit, and that a real pytest run with a hang the alarm cannot reach does write
the stacks.
"""

from __future__ import annotations

import re
import subprocess
import sys
import threading
import tomllib
from pathlib import Path
from typing import IO

ROOT = Path(__file__).resolve().parents[2]

_SILENT_HANG = """\
import signal
import threading


def test_hangs_where_the_timeout_signal_cannot_reach():
    held = threading.Lock()
    held.acquire()
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
    held.acquire()
"""


def _limits(pattern: str) -> list[int]:
    """Every integer captured by ``pattern`` in the workflows and the preflight gates."""
    sources = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
    sources.append(ROOT / "tools" / "preflight.py")
    return [
        int(value)
        for source in sources
        for value in re.findall(pattern, source.read_text(encoding="utf-8"))
    ]


def test_the_dump_waits_for_every_per_test_limit_and_fires_before_every_step_limit() -> None:
    """The stack dump never pre-empts a per-test timeout and always precedes a job limit."""
    options = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dump_after = float(options["tool"]["pytest"]["ini_options"]["faulthandler_timeout"])
    per_test = _limits(r"--timeout[= ](\d+)")
    step_minutes = _limits(r"timeout-minutes:\s*(\d+)")
    assert per_test, "no per-test limit found; the pattern no longer matches the workflows"
    assert step_minutes, "no job or step limit found; the pattern no longer matches"
    assert max(per_test) < dump_after < min(step_minutes) * 60


def test_a_hang_the_timeout_signal_cannot_reach_writes_every_thread_stack(
    tmp_path: Path,
) -> None:
    """A real pytest run stuck with the alarm blocked prints the stuck line, then is ended."""
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    hang = tmp_path / "test_silent_hang.py"
    hang.write_text(_SILENT_HANG, encoding="utf-8")
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "-c",
        str(tmp_path / "pytest.ini"),
        "--rootdir",
        str(tmp_path),
        "--timeout=1",
        "-o",
        "faulthandler_timeout=2",
        str(hang),
    ]
    lines: list[str] = []
    dumped = threading.Event()

    def read(stream: IO[str]) -> None:
        for line in iter(stream.readline, ""):
            lines.append(line)
            if "Timeout (0:00:02)!" in line:
                dumped.set()

    with subprocess.Popen(
        command,
        cwd=tmp_path,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    ) as run:
        assert run.stderr is not None
        reader = threading.Thread(target=read, args=(run.stderr,), daemon=True)
        reader.start()
        dumped.wait(20)
        # The run is still hung after the dump (the dump does not end it), so
        # give the stack a moment to finish writing, then end the run.
        reader.join(1)
        run.kill()
        run.wait()
    reader.join(5)
    written = "".join(lines)
    assert dumped.is_set(), written
    assert "most recent call first" in written
    assert "test_hangs_where_the_timeout_signal_cannot_reach" in written
