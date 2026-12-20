# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded durable Studio export dispatch
"""Own up to ``max_concurrent_exports`` bounded export children with per-slot kernel custody."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time

from fluctara.billing.resource_ledger import ResourceLedger, ResourceOperation
from fluctara.billing.resource_results import ResourceResults
from fluctara.billing.resource_workers import (
    ResourceWorkerGuard,
    ResourceWorkersBusy,
    inheritable_resource_worker_guard,
    resource_worker_guard,
)
from fluctara.logging import get_logger
from fluctara.studio.export_attempts import record_studio_export_attempt
from fluctara.studio.export_leases import (
    mark_studio_export_clean_exit,
    orphaned_lease_slots,
    started_operations_for_slot,
    studio_export_slot_path,
    unstarted_attempts_for_slot,
)
from fluctara.studio.export_recovery import recover_studio_export
from fluctara.studio.export_runtime import StudioExportRuntime
from fluctara.studio.export_store import StudioExportStore

logger = get_logger(__name__)


def _controller_thread_name(slot_index: int) -> str:
    """Return the canonical thread name for ``slot_index``."""
    return (
        "studio-export-controller" if slot_index == 0 else f"studio-export-controller-{slot_index}"
    )


class StudioExportWorker:
    """Dispatch bounded FIFO work across ``1..max_concurrent_exports`` exclusive slot leases.

    Notes
    -----
    Admission is an API concern. Disabling admission does not abandon existing
    reservations. Notification starts at most ``runtime.max_concurrent_exports``
    slot controller threads, each exiting after five idle seconds. Per-slot kernel
    custody prevents duplicate dispatch across processes and remains live in the
    child/encoder after controller death.
    """

    def __init__(
        self,
        runtime: StudioExportRuntime,
        ledger: ResourceLedger,
        results: ResourceResults,
        jobs: StudioExportStore,
    ) -> None:
        """Bind stores without starting a thread or modifying queued customer work.

        Parameters
        ----------
        runtime : StudioExportRuntime
            Explicit local finite execution/storage contract.
        ledger : ResourceLedger
            Caller-owned real billing connections. Keep them open until ``stop`` returns
            True. Each child opens its own connections and owns no controller objects.
        results : ResourceResults
            Caller-owned real billing connections. Keep them open until ``stop`` returns
            True. Each child opens its own connections and owns no controller objects.
        jobs : StudioExportStore
            Caller-owned real billing connections. Keep them open until ``stop`` returns
            True. Each child opens its own connections and owns no controller objects.

        Raises
        ------
        ValueError
            The worker and ledger do not share durable storage.
        """
        if ledger.storage_path != runtime.billing_path:
            raise ValueError("Studio export worker and ledger must share durable storage")
        self.runtime, self.ledger, self.results, self.jobs = runtime, ledger, results, jobs
        self._condition = threading.Condition()
        self._threads: dict[int, threading.Thread] = {}
        self._stopping = False
        self._cancel_on_stop = False

    def notify(self) -> bool:
        """Wake durable work, starting up to ``max_concurrent_exports`` controllers."""
        with self._condition:
            if self._stopping:
                return False
            for slot_index in range(self.runtime.max_concurrent_exports):
                existing = self._threads.get(slot_index)
                if existing is None or not existing.is_alive():
                    thread = threading.Thread(
                        target=self._run,
                        args=(slot_index,),
                        name=_controller_thread_name(slot_index),
                        daemon=True,
                    )
                    self._threads[slot_index] = thread
                    thread.start()
            self._condition.notify_all()
            return True

    def stop(self, *, cancel: bool = False, timeout: float = 10.0) -> bool:
        """Stop further dispatch and optionally request confirmed in-flight cancellation.

        Returns True only after every slot controller exits. False means its stores must
        remain open. Reservations without a launch attempt survive for explicit resume.
        This method signals only its own child process groups, never unrelated work.
        """
        if not isinstance(timeout, int | float) or not 0 <= timeout <= 60:
            raise ValueError("Studio export stop timeout must be between zero and 60 seconds")
        with self._condition:
            self._stopping = True
            self._cancel_on_stop = self._cancel_on_stop or cancel
            threads = list(self._threads.values())
            self._condition.notify_all()
        deadline = time.monotonic() + timeout
        for thread in threads:
            remaining = max(0.0, deadline - time.monotonic())
            thread.join(remaining)
        return all(not thread.is_alive() for thread in threads)

    def _run(self, slot_index: int = 0) -> None:
        """Drain actual durable jobs on ``slot_index`` until stopped or five seconds idle."""
        idle_since = time.monotonic()
        while True:
            with self._condition:
                if self._stopping:
                    return
            try:
                dispatched = self.run_once(slot_index=slot_index)
            except Exception as error:
                # A dispatch exception may carry decrypted input in its frame locals.
                # Keep diagnostics finite and public while original custody stays charged.
                logger.error("studio_export_dispatch_refused", error_type=type(error).__name__)
                return
            if dispatched:
                idle_since = time.monotonic()
                continue
            unfinished = self.jobs.has_unfinished()
            with self._condition:
                if unfinished:
                    idle_since = time.monotonic()
                elif time.monotonic() - idle_since >= 5:
                    return
                self._condition.wait(timeout=0.1)

    def run_once(self, *, slot_index: int = 0) -> bool:
        """Recover fenced prior dispatch on ``slot_index`` then execute at most one FIFO input.

        Parameters
        ----------
        slot_index : int
            Zero-based worker slot index (default ``0``).
            Optional.

        Returns
        -------
        bool
            True when a child was dispatched (or attempted), else False when no runnable
            job is available or another worker holds this slot's kernel lease.
        """
        with self._condition:
            if self._stopping:
                return False
        slot_path = studio_export_slot_path(self.runtime.billing_path, slot_index)
        allow_re_lease = self.runtime.max_crash_re_leases > 0
        try:
            with inheritable_resource_worker_guard(slot_path, exclusive=True) as guard:
                self._recover_slot_under_guard(
                    guard, slot_index=slot_index, allow_re_lease=allow_re_lease
                )
                # Recover abandoned higher-slot leases left behind after a downsize and
                # count still-live inherited higher-slot children toward current capacity
                # so launching on lower slots can never exceed max_concurrent_exports.
                busy_orphans = self._recover_orphaned_slots(allow_re_lease=allow_re_lease)
                if slot_index >= self.runtime.max_concurrent_exports - busy_orphans:
                    return False
                single_slot = self.runtime.max_concurrent_exports == 1 and slot_index == 0
                limit = 1 if single_slot else min(100, self.runtime.max_concurrent_exports * 4)
                pending = self.jobs.pending(self.ledger, limit=limit)
                if not pending:
                    return False
                # Prevent launching children that can only refuse an active recovery
                # lease. Each child independently holds this shared main guard through
                # computation; the slot guard remains inherited across parent death.
                with resource_worker_guard(self.runtime.billing_path):
                    claimed = self._claim_pending(
                        [queued.operation for queued in pending],
                        guard.descriptor,
                        slot_index,
                        single_slot=single_slot,
                    )
                    if claimed is None:
                        return False
                    self._launch_and_monitor_claimed(claimed, guard.descriptor, slot_index)
                recover_studio_export(
                    self.ledger,
                    self.results,
                    self.jobs,
                    claimed.owner,
                    claimed.operation_id,
                    export_guard=guard,
                    slot_index=slot_index,
                    allow_re_lease=allow_re_lease,
                    max_crash_re_leases=self.runtime.max_crash_re_leases,
                )
                return True
        except ResourceWorkersBusy:
            return False

    def _recover_slot_under_guard(
        self,
        guard: ResourceWorkerGuard,
        *,
        slot_index: int,
        allow_re_lease: bool,
    ) -> None:
        """Recover all unstarted attempts and started jobs owned by ``slot_index``."""
        for owner, operation_id in unstarted_attempts_for_slot(
            self.runtime.billing_path, slot_index
        ):
            recover_studio_export(
                self.ledger,
                self.results,
                self.jobs,
                owner,
                operation_id,
                export_guard=guard,
                slot_index=slot_index,
            )
        for owner, operation_id in started_operations_for_slot(
            self.runtime.billing_path, slot_index
        ):
            recover_studio_export(
                self.ledger,
                self.results,
                self.jobs,
                owner,
                operation_id,
                export_guard=guard,
                slot_index=slot_index,
                allow_re_lease=allow_re_lease,
                max_crash_re_leases=self.runtime.max_crash_re_leases,
            )

    def _recover_orphaned_slots(self, *, allow_re_lease: bool) -> int:
        """Recover abandoned higher-slot leases and count live inherited higher-slot holders.

        Parameters
        ----------
        allow_re_lease : bool
            Whether recovered slots may be leased again.

        Returns
        -------
        int
            Number of higher slots (``>= max_concurrent_exports``) whose exclusive
            kernel slot guard is still actively held by an inherited child process.
        """
        busy_orphans = 0
        for orphan_slot in orphaned_lease_slots(
            self.runtime.billing_path, self.runtime.max_concurrent_exports
        ):
            orphan_path = studio_export_slot_path(self.runtime.billing_path, orphan_slot)
            try:
                with inheritable_resource_worker_guard(orphan_path, exclusive=True) as orphan_guard:
                    self._recover_slot_under_guard(
                        orphan_guard, slot_index=orphan_slot, allow_re_lease=allow_re_lease
                    )
            except ResourceWorkersBusy:
                busy_orphans += 1
        return busy_orphans

    def _claim_pending(
        self,
        candidates: list[ResourceOperation],
        descriptor: int,
        slot_index: int,
        *,
        single_slot: bool,
    ) -> ResourceOperation | None:
        """Atomically claim one pending FIFO job for ``slot_index`` under held guards."""
        with self._condition:
            if self._stopping:
                return None
        if single_slot:
            operation = candidates[0]
            # Preserve the exact 4-argument call signature for single-slot callers/tests.
            if not record_studio_export_attempt(
                self.runtime.billing_path, operation.owner, operation.operation_id, descriptor
            ):
                return None
            return operation
        for operation in candidates:
            if record_studio_export_attempt(
                self.runtime.billing_path,
                operation.owner,
                operation.operation_id,
                descriptor,
                slot_index=slot_index,
                allow_claimed_skip=True,
            ):
                return operation
        return None

    def _launch_and_monitor_claimed(
        self,
        operation: ResourceOperation,
        descriptor: int,
        slot_index: int,
    ) -> None:
        """Launch and monitor one already-claimed original job under both held leases."""
        command = [
            sys.executable,
            "-m",
            "fluctara.studio.export_worker_bootstrap",
            str(self.runtime.job_seconds),
            "--runtime",
            self.runtime.model_dump_json(),
            "--operation",
            operation.operation_id,
            "--guard",
            str(descriptor),
        ]
        if slot_index != 0:
            command.extend(["--slot", str(slot_index)])
        child: subprocess.Popen[bytes] | None = None
        with self._condition:
            cancel = self._cancel_on_stop
            if not self._stopping:
                try:
                    child = subprocess.Popen(
                        command,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                        pass_fds=(descriptor,),
                    )
                except OSError:
                    return
        if child is None:
            if cancel:
                self.jobs.request_cancel(self.ledger, operation.owner, operation.operation_id)
            return
        with child:
            self._monitor(child, operation.owner, operation.operation_id)
        if child.returncode in (-signal.SIGXCPU, -signal.SIGALRM):
            mark_studio_export_clean_exit(self.runtime.billing_path, operation.operation_id)

    def _monitor(self, child: subprocess.Popen[bytes], owner: str, operation_id: str) -> None:
        """Wait for the owned child, confirming cancellation with real process termination."""
        deadline = time.monotonic() + self.runtime.job_seconds
        termination: float | None = None
        while child.poll() is None:
            with self._condition:
                cancel = self._stopping and self._cancel_on_stop
            if cancel:
                self.jobs.request_cancel(self.ledger, owner, operation_id)
            cancelled = self.jobs.cancellation_requested(owner, operation_id)
            now = time.monotonic()
            if termination is None and (cancelled or now >= deadline):
                self._signal_child(child, signal.SIGTERM)
                termination = now
            elif termination is not None and now - termination >= 5:
                self._signal_child(child, signal.SIGKILL)
            with self._condition:
                self._condition.wait(timeout=0.05)

    @staticmethod
    def _signal_child(child: subprocess.Popen[bytes], sig: signal.Signals) -> None:
        """Signal only the process group established for this exact still-owned child."""
        try:
            os.killpg(child.pid, sig)
        except ProcessLookupError:
            # Exit raced the poll. Kernel guards still decide recovery quiescence.
            return
