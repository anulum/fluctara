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

When ``FLUCTARA_THREAD_CPU_REPORT`` names a file, each module also appends one JSON line with
the CPU time every live thread used while the module ran, read from ``/proc`` (Linux only).
That report never fails a test; it is how a CPU-busy thread of any origin, which the guard
above does not look for, can be traced to the module that started it.
"""

from __future__ import annotations

import functools
import json
import os
import threading
import time
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

#: Environment variable naming the JSON-lines file of the per-module thread CPU report.
CPU_REPORT_ENV = "FLUCTARA_THREAD_CPU_REPORT"

#: Module prefixes whose code a test-started thread may not leave running.
PROJECT_MODULE_PREFIXES = ("fluctara", "tests")

#: How long the check lets left-over threads finish before it reports them. It covers a
#: synthetic device's last tick and a worker's short idle exit, and costs nothing when no
#: thread is left.
EXIT_WAIT_SECONDS = 120.0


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


def thread_cpu_seconds(thread: threading.Thread) -> float | None:
    """Return the CPU seconds ``thread`` has used, or ``None`` when it cannot be read.

    Parameters
    ----------
    thread
        A started thread of this process.

    Returns
    -------
    float or None
        User plus system time from ``/proc/self/task/<native id>/stat``; ``None`` for a
        thread that has not started, has finished, or on a system without ``/proc``.
    """
    native_id = thread.native_id
    # The kernel task can outlive join() by a moment, so a finished thread's /proc
    # entry may still be readable; liveness, not the entry, decides.
    if native_id is None or not thread.is_alive():
        return None
    try:
        stat = Path(f"/proc/self/task/{native_id}/stat").read_text(encoding="ascii")
    except OSError:
        return None
    fields = stat.rpartition(")")[2].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


def cpu_snapshot() -> dict[threading.Thread, float]:
    """Return the CPU seconds of every live thread whose time can be read.

    Returns
    -------
    dict[threading.Thread, float]
        Each readable live thread, the main thread included, with its CPU seconds so far.
    """
    snapshot: dict[threading.Thread, float] = {}
    for thread in threading.enumerate():
        seconds = thread_cpu_seconds(thread)
        if seconds is not None:
            snapshot[thread] = seconds
    return snapshot


def append_cpu_report(
    path: Path, module: str, start: Mapping[threading.Thread, float], elapsed: float
) -> None:
    """Append one module's thread CPU usage to the JSON-lines report at ``path``.

    Parameters
    ----------
    path
        The report file; it is created on first use.
    module
        The module's node id.
    start
        :func:`cpu_snapshot` taken when the module started.
    elapsed
        The module's wall-clock seconds.
    """
    main = threading.main_thread()
    rows: list[dict[str, Any]] = []
    main_seconds = 0.0
    for thread, seconds in cpu_snapshot().items():
        used = round(seconds - start.get(thread, 0.0), 3)
        if thread is main:
            main_seconds = used
            continue
        rows.append(
            {
                "cpu_seconds": used,
                "started_here": thread not in start,
                "thread": describe(thread),
            }
        )
    rows.sort(key=lambda row: (-row["cpu_seconds"], row["thread"]))
    record = {
        "elapsed_seconds": round(elapsed, 3),
        "main_cpu_seconds": main_seconds,
        "module": module,
        "threads": rows,
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")
