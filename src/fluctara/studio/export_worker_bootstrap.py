# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio startup and orphan deadline
"""Arm an independent finite alarm and resource limits before importing renderer dependencies."""

import json
import resource
import runpy
import signal
import sys


def _set_clamped_rlimit(
    limit_kind: int, soft_requested: int, hard_requested: int | None = None
) -> None:
    """Lower a process resource limit without exceeding the kernel hard ceiling."""
    _, hard = resource.getrlimit(limit_kind)
    hard_target = soft_requested if hard_requested is None else hard_requested
    soft_eff = soft_requested if hard == resource.RLIM_INFINITY else min(soft_requested, hard)
    hard_eff = hard_target if hard == resource.RLIM_INFINITY else min(hard_target, hard)
    resource.setrlimit(limit_kind, (soft_eff, max(soft_eff, hard_eff)))


def _apply_runtime_resource_limits(worker_argv: list[str]) -> None:
    """Apply optional CPU-time and address-space limits declared in ``--runtime`` JSON."""
    try:
        idx = worker_argv.index("--runtime")
        payload = json.loads(worker_argv[idx + 1])
    except (ValueError, IndexError, TypeError):
        return
    if not isinstance(payload, dict):
        return
    cpu_seconds = payload.get("max_cpu_seconds")
    if type(cpu_seconds) is int and 1 <= cpu_seconds <= 21600:
        _set_clamped_rlimit(resource.RLIMIT_CPU, cpu_seconds, cpu_seconds + 1)
    memory_bytes = payload.get("max_memory_bytes")
    if type(memory_bytes) is int and memory_bytes >= 32 * 2**20:
        _set_clamped_rlimit(resource.RLIMIT_AS, memory_bytes)


def main() -> None:
    """Consume a bounded integer budget and enter only the fixed Studio worker.

    The remaining arguments belong to the existing worker CLI. This bootstrap
    accepts no caller-selected module, command or code. SIGALRM and any declared
    ``RLIMIT_CPU`` / ``RLIMIT_AS`` bounds remain effective before renderer
    imports begin.
    """
    try:
        seconds = int(sys.argv[1])
        if not 1 <= seconds <= 21600:
            raise SystemExit(2)
    except (IndexError, ValueError):
        raise SystemExit(2) from None
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    worker_argv = sys.argv[2:]
    _apply_runtime_resource_limits(worker_argv)
    sys.argv = ["fluctara.studio.export_worker_execute", *worker_argv]
    runpy.run_module("fluctara.studio.export_worker_execute", run_name="__main__")


if __name__ == "__main__":
    main()
