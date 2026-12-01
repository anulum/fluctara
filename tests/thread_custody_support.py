# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Threads a test module leaves running
"""Find the project threads a test module started and left running.

A device generator, a polling adapter or a worker that a test starts and never stops keeps
running for the rest of the process, competing for the GIL with every later test. In one
single-process suite run that slowed a wall-clock budget by 55–90 times. The suite therefore
checks, after each module, that no thread running project code outlives it.

Only threads whose target is project code (``fluctara`` or ``tests``) count. Threads that
libraries start for themselves (an executor's idle workers, pytest-timeout's timer, a test
client's event-loop portal) are those libraries' responsibility, and an executor worker runs
the standard library's loop even when it executes project tasks.
"""

from __future__ import annotations

import functools
import threading
import time
from collections.abc import Collection

#: Module prefixes whose code a test-started thread may not leave running.
PROJECT_MODULE_PREFIXES = ("fluctara", "tests")

#: How long the check lets left-over threads finish before it reports them. It covers a
#: synthetic device's last tick and a worker's short idle exit, and costs nothing when no
#: thread is left.
EXIT_WAIT_SECONDS = 6.0


def runs_project_code(thread: threading.Thread) -> bool:
    """Say whether ``thread`` runs a target defined in project code.

    Parameters
    ----------
    thread
        The thread to classify.

    Returns
    -------
    bool
        ``True`` when the thread's target function (unwrapped from any
        :func:`functools.partial`), or the ``Thread`` subclass itself, is defined in a module
        under :data:`PROJECT_MODULE_PREFIXES`.
    """
    target = getattr(thread, "_target", None)
    while isinstance(target, functools.partial):
        target = target.func
    module = getattr(target, "__module__", None) if target is not None else type(thread).__module__
    if not isinstance(module, str):
        return False
    return any(
        module == prefix or module.startswith(f"{prefix}.") for prefix in PROJECT_MODULE_PREFIXES
    )


def left_running(
    before: Collection[threading.Thread], *, wait_seconds: float = EXIT_WAIT_SECONDS
) -> list[threading.Thread]:
    """Return the project threads started since ``before`` that are still running.

    Each such thread gets the rest of one shared ``wait_seconds`` budget to finish, so a
    module with nothing left over is not slowed at all.

    Parameters
    ----------
    before
        The threads that were alive when the module started.
    wait_seconds
        Total time to let the left-over threads finish.

    Returns
    -------
    list[threading.Thread]
        The project threads still alive once the budget is spent.
    """
    deadline = time.monotonic() + wait_seconds
    current = threading.current_thread()
    survivors: list[threading.Thread] = []
    for thread in threading.enumerate():
        if thread in before or thread is current or not runs_project_code(thread):
            continue
        thread.join(max(0.0, deadline - time.monotonic()))
        if thread.is_alive():
            survivors.append(thread)
    return survivors


def describe(thread: threading.Thread) -> str:
    """Name a left-over thread by its name, daemon flag and target.

    Parameters
    ----------
    thread
        The thread to describe.

    Returns
    -------
    str
        One line such as ``Thread-3 (_run) daemon=True target=fluctara.x.Device._run``.
    """
    target = getattr(thread, "_target", None)
    if target is None:
        where = f"{type(thread).__module__}.{type(thread).__qualname__}"
    else:
        where = f"{getattr(target, '__module__', '?')}.{getattr(target, '__qualname__', '?')}"
    return f"{thread.name} daemon={thread.daemon} target={where}"
