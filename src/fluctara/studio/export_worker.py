# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded durable Studio export dispatch
"""Own one finite export child, with shared durable custody across controllers."""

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
    ResourceWorkersBusy,
    inheritable_resource_worker_guard,
    resource_worker_guard,
)
from fluctara.logging import get_logger
from fluctara.studio.export_attempts import (
    record_studio_export_attempt,
    unstarted_studio_export_attempts,
)
from fluctara.studio.export_recovery import recover_studio_export
from fluctara.studio.export_runtime import StudioExportRuntime
from fluctara.studio.export_store import StudioExportStore

logger = get_logger(__name__)


class StudioExportWorker:
    """Dispatch bounded FIFO work under one cross-process exclusive export lease.

    Parameters
    ----------
    runtime : StudioExportRuntime
        Explicit local finite execution/storage contract.
    ledger, results, jobs
        Caller-owned real billing connections. Keep them open until ``stop`` returns
        True. The child opens its own connections and owns no controller objects.

    Notes
    -----
    Admission is an API concern. Disabling admission does not abandon existing
    reservations. Notification starts at most one controller thread, which exits
    after five idle seconds. Kernel custody prevents duplicate dispatch by another
    process and remains live in the child/encoder after controller death.
    """

    def __init__(
        self,
        runtime: StudioExportRuntime,
        ledger: ResourceLedger,
        results: ResourceResults,
        jobs: StudioExportStore,
    ) -> None:
        """Bind stores without starting a thread or modifying queued customer work."""
        if ledger.storage_path != runtime.billing_path:
            raise ValueError("Studio export worker and ledger must share durable storage")
        self.runtime, self.ledger, self.results, self.jobs = runtime, ledger, results, jobs
        self._condition = threading.Condition()
        self._thread: threading.Thread | None = None
        self._stopping = False
        self._cancel_on_stop = False

    def notify(self) -> bool:
        """Wake durable work, starting one idle controller; refuse after stop begins."""
        with self._condition:
            if self._stopping:
                return False
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._run, name="studio-export-controller", daemon=True
                )
                self._thread.start()
            self._condition.notify_all()
            return True

    def stop(self, *, cancel: bool = False, timeout: float = 10.0) -> bool:
        """Stop further dispatch and optionally request confirmed in-flight cancellation.

        Returns True only after this controller exits. False means its stores must
        remain open. Reservations without a launch attempt survive for explicit resume.
        This method signals only its own child process group, never unrelated work.
        """
        if not isinstance(timeout, int | float) or not 0 <= timeout <= 60:
            raise ValueError("Studio export stop timeout must be between zero and 60 seconds")
        with self._condition:
            self._stopping = True
            self._cancel_on_stop = self._cancel_on_stop or cancel
            thread = self._thread
            self._condition.notify_all()
        if thread is not None:
            thread.join(timeout)
        return thread is None or not thread.is_alive()

    def _run(self) -> None:
        """Drain actual durable jobs until stopped or five seconds of idle observation."""
        idle_since = time.monotonic()
        while True:
            with self._condition:
                if self._stopping:
                    return
            try:
                dispatched = self.run_once()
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

    def run_once(self) -> bool:
        """Recover fenced prior dispatch then execute at most one original FIFO input.

        Returns False when no queued job is runnable or another worker holds the
        lease. Corrupt/unverifiable custody raises and preserves reservations; it
        never silently replaces an earlier render with a new computation.
        """
        with self._condition:
            if self._stopping:
                return False
        try:
            with inheritable_resource_worker_guard(
                self.runtime.billing_path + ".studio-export", exclusive=True
            ) as guard:
                for owner, operation_id in unstarted_studio_export_attempts(
                    self.runtime.billing_path
                ):
                    recover_studio_export(
                        self.ledger,
                        self.results,
                        self.jobs,
                        owner,
                        operation_id,
                        export_guard=guard,
                    )
                for operation in self.jobs.started(self.ledger, limit=100):
                    recover_studio_export(
                        self.ledger,
                        self.results,
                        self.jobs,
                        operation.owner,
                        operation.operation_id,
                    )
                pending = self.jobs.pending(self.ledger, limit=1)
                if not pending:
                    return False
                operation = pending[0].operation
                # Prevent launching children that can only refuse an active recovery
                # lease. The child independently holds this same main guard through
                # computation; the export guard remains inherited across parent death.
                with resource_worker_guard(self.runtime.billing_path):
                    if not self._execute_child(operation, guard.descriptor):
                        return False
                recover_studio_export(
                    self.ledger,
                    self.results,
                    self.jobs,
                    operation.owner,
                    operation.operation_id,
                    export_guard=guard,
                )
                return True
        except ResourceWorkersBusy:
            return False

    def _execute_child(self, operation: ResourceOperation, descriptor: int) -> bool:
        """Launch and monitor one owned original job while both parent leases stay held."""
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
        with self._condition:
            if self._stopping:
                return False
        if not record_studio_export_attempt(
            self.runtime.billing_path, operation.owner, operation.operation_id, descriptor
        ):
            return False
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
                    return True
        if child is None:
            if cancel:
                self.jobs.request_cancel(self.ledger, operation.owner, operation.operation_id)
            return True
        with child:
            self._monitor(child, operation.owner, operation.operation_id)
        return True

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
