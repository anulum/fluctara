# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Disposable browser runtime resource lifetime
"""Own a browser fixture's bootstrap file, temporary stores and shutdown signals."""

from __future__ import annotations

import os
import signal
import tempfile
from collections.abc import Iterator, Mapping, MutableMapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import FrameType
from typing import NoReturn, TextIO

#: Environment variable prefixes cleared before a disposable runtime applies
#: its own isolated settings. Clearing by prefix forms an allowlist by
#: construction so newly added provider, telemetry, breach-screening, or
#: shared-store variables cannot leak from a developer shell into test runs.
ISOLATED_ENV_PREFIXES: tuple[str, ...] = (
    "FLUCTARA_",
    "POLAR_",
    "STRIPE_",
    "TERRA_",
    "EMOTIV_",
)


def isolate_runtime_environment(
    env: MutableMapping[str, str],
    overrides: Mapping[str, str],
    *,
    prefixes: Sequence[str] = ISOLATED_ENV_PREFIXES,
) -> list[str]:
    """Strip inherited Fluctara/provider variables and apply isolated overrides.

    Parameters
    ----------
    env : MutableMapping[str, str]
        Target process environment mapping mutated in place (typically
        ``os.environ``).
    overrides : Mapping[str, str]
        Exact isolated environment values required by the disposable runtime.
    prefixes : Sequence[str], optional
        Variable name prefixes removed before ``overrides`` are written.
        Defaults to :data:`ISOLATED_ENV_PREFIXES`.

    Returns
    -------
    list[str]
        Sorted list of inherited variable names that were removed and not
        re-established by ``overrides``.
    """
    matched = sorted(key for key in list(env) if any(key.startswith(prefix) for prefix in prefixes))
    for key in matched:
        env.pop(key, None)
    env.update(overrides)
    return [key for key in matched if key not in overrides]


def _finish_shutdown(signum: int, frame: FrameType | None) -> NoReturn:
    """Unwind the fixture when Uvicorn re-raises its handled shutdown signal."""
    raise SystemExit(0)


@contextmanager
def disposable_runtime(state: Path, *, prefix: str) -> Iterator[tuple[Path, TextIO]]:
    """Acquire and remove only this fixture's bootstrap file and temporary stores.

    Parameters
    ----------
    state : Path
        Caller-supplied bootstrap path in the ignored browser output directory.
        It must not already exist. Flush the returned stream before serving HTTP.
    prefix : str
        Descriptive prefix for the temporary directory below the state's parent.

    Yields
    ------
    tuple[Path, TextIO]
        Private temporary store directory and exclusively created 0600 stream.

    Raises
    ------
    FileExistsError
        The supplied state path already exists; existing bytes remain untouched.
    OSError
        Files cannot be acquired or removed. Filesystem errors are not suppressed.

    Notes
    -----
    Invoke on the launcher's main thread. Uvicorn handles its graceful shutdown
    before re-raising SIGTERM or SIGINT; this context then unwinds and restores
    the original handlers. Startup failure and normal return also clean up.
    A moved or replaced bootstrap path is preserved. SIGKILL and power loss
    cannot execute Python cleanup. Logs remain caller-owned.
    """
    state.parent.mkdir(parents=True, exist_ok=True)
    previous = {
        signum: signal.signal(signum, _finish_shutdown)
        for signum in (signal.SIGTERM, signal.SIGINT)
    }
    try:
        with (
            tempfile.TemporaryDirectory(prefix=prefix, dir=state.parent) as directory,
            state.open("x", encoding="utf-8") as output,
        ):
            identity = os.fstat(output.fileno())
            try:
                os.fchmod(output.fileno(), 0o600)
                yield Path(directory), output
            finally:
                try:
                    current = state.lstat()
                except FileNotFoundError:
                    pass
                else:
                    if (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino):
                        state.unlink()
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
