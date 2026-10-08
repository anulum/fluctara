# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Kernel-bounded codec execution
"""Apply actual per-file encoder limits without a threaded pre-exec callback."""

import argparse
import os
import resource
import shutil
import signal
from collections.abc import Sequence
from typing import NoReturn


def execute_bounded_encoder(command: Sequence[str], max_file_bytes: int) -> NoReturn:
    """Replace this child with the selected codec after applying a kernel file limit.

    Limits apply to each encoded artifact and diagnostic file before bytes are
    written. Existing stricter operator hard limits remain. The child retains
    inherited worker guard descriptors and the surrounding independent deadline.
    A failed exec/limit never claims complete output or releases account capacity.
    """
    if not command or type(max_file_bytes) is not int or not 1 <= max_file_bytes <= 2**32 + 65536:
        raise ValueError("Invalid Studio encoder file bound")
    executable = shutil.which(command[0])
    if executable is None:
        raise OSError("Studio encoder executable is unavailable")
    _, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    bound = max_file_bytes if hard == resource.RLIM_INFINITY else min(max_file_bytes, hard)
    limiter = shutil.which("prlimit")
    if limiter is None:
        raise OSError("Studio encoder kernel limiter is unavailable")
    signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
    # Apply the limit in the replacement process. This also keeps launcher
    # teardown/profiling writes outside the codec's artifact-file budget.
    os.execv(limiter, [limiter, f"--fsize={bound}:{bound}", "--", executable, *command[1:]])


def main() -> int:
    """Read controller-only argv and refuse silently if execution cannot be established."""
    parser = argparse.ArgumentParser(description="Execute one bounded Studio codec")
    parser.add_argument("--max-file-bytes", type=int, required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    arguments = parser.parse_args()
    command = arguments.command
    if command and command[0] == "--":
        command = command[1:]
    try:
        execute_bounded_encoder(command, arguments.max_file_bytes)
    except Exception:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
