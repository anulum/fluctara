# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real Studio child termination and exit races
"""Confirm charged cancellation through real stopped children and kernel process groups."""

import os
import signal
import time
from contextlib import suppress
from pathlib import Path

import pytest

from fluctara.billing.resource_workers import ResourceWorkersBusy, resource_worker_guard
from tests.integration.test_studio_export_worker import WorkerStores, admitted
from tests.integration.test_studio_export_worker import stores as stores


def owned_child(stores: WorkerStores, operation: str) -> int:
    """Verify a running owned child within its actual configured execution budget.

    Parameters
    ----------
    stores : WorkerStores
        Real stores and the controller's unchanged finite execution configuration.
    operation : str
        Exact original admission whose running child must be observed.

    Returns
    -------
    int
        Kernel-observed child pid with matching operation argv and running ledger state.

    Raises
    ------
    AssertionError
        No matching running child is observed within the configured job budget.
    """
    deadline = time.monotonic() + stores.runtime.job_seconds
    while time.monotonic() < deadline:
        for children in Path("/proc/self/task").glob("*/children"):
            try:
                candidates = children.read_text().split()
            except FileNotFoundError:
                continue
            for candidate in candidates:
                try:
                    argv = (Path("/proc") / candidate / "cmdline").read_bytes().split(b"\0")
                except FileNotFoundError:
                    continue
                if (
                    b"fluctara.studio.export_worker_bootstrap" in argv
                    and operation.encode() in argv
                    and stores.jobs.job("owner", operation).state == "running"
                ):
                    return int(candidate)
        time.sleep(0.005)
    raise AssertionError("No actual child owns the requested Studio export")


def test_stopped_child_requires_sigkill_before_cancellation_can_release_capacity(
    stores: WorkerStores, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real SIGSTOP defeats cooperative TERM; the controller confirms KILL before refund."""
    operation = admitted(stores, duration=300.0)
    original_signal = os.killpg
    signals: list[tuple[int, int]] = []

    def observed_signal(group: int, sig: int) -> None:
        """Record actual process-group signals without replacing their kernel effect."""
        original_signal(group, sig)
        signals.append((group, sig))

    monkeypatch.setattr(os, "killpg", observed_signal)
    assert stores.worker.notify()
    child = owned_child(stores, operation)
    try:
        os.kill(child, signal.SIGSTOP)
        with (
            pytest.raises(ResourceWorkersBusy),
            resource_worker_guard(stores.runtime.billing_path + ".studio-export", exclusive=True),
        ):
            pass
        requested = stores.jobs.request_cancel(stores.ledger, "owner", operation)
        assert requested.cancellation_requested
        assert stores.worker.stop(cancel=True, timeout=120)
    finally:
        with suppress(ProcessLookupError):
            os.kill(child, signal.SIGCONT)
    assert (child, signal.SIGTERM) in signals and (child, signal.SIGKILL) in signals
    assert stores.jobs.job("owner", operation).state == "cancelled"
    assert stores.ledger.usage("owner", "exports", now=100).started == 0
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 0
    with pytest.raises(KeyError):
        stores.results.receipt("owner", operation)


def test_actual_exit_after_poll_is_not_mistaken_for_unconfirmed_cancellation(
    stores: WorkerStores, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An external kernel exit/reap races TERM while guard-based recovery confirms the outcome."""
    operation = admitted(stores, duration=300.0)
    original_signal = os.killpg
    reaped: list[int] = []

    def exit_before_signal(group: int, sig: int) -> None:
        """Kill and reap the owned child, then let the original TERM observe its actual absence."""
        assert sig == signal.SIGTERM and not reaped
        original_signal(group, signal.SIGKILL)
        pid, status = os.waitpid(group, 0)
        assert pid == group and os.WIFSIGNALED(status)
        reaped.append(pid)
        original_signal(group, sig)

    monkeypatch.setattr(os, "killpg", exit_before_signal)
    assert stores.worker.notify()
    child = owned_child(stores, operation)
    stores.jobs.request_cancel(stores.ledger, "owner", operation)
    assert stores.worker.stop(cancel=True, timeout=120)
    assert reaped == [child]
    assert stores.jobs.job("owner", operation).state == "cancelled"
    assert stores.ledger.usage("owner", "exports", now=100).started == 0
    with pytest.raises(KeyError):
        stores.results.receipt("owner", operation)
