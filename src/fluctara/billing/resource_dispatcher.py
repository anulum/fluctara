# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded render queue dispatcher
"""Run queued render work in a bounded set of worker threads outside request lifetimes.

Workers claim the oldest runnable queue entry only through the ledger's
``reserved`` to ``started`` transition while holding the shared kernel worker
guard, so competing threads and processes never render one operation twice.
Stopping ends new claims and waits for running renders; it never releases,
deletes or rewrites queued or running custody.

The worker count bounds simultaneous native renders in this process. It is not a
measured memory or CPU ceiling; operators must size it from their own workload.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

from fluctara.billing.resource_execution import Render, RenderedContent, render_started
from fluctara.billing.resource_ledger import ResourceLedger, ResourceOperation
from fluctara.billing.resource_queue import QueuedWork, RenderFailure, ResourceQueue
from fluctara.billing.resource_results import ResourceResults
from fluctara.billing.resource_workers import ResourceWorkersBusy, resource_worker_guard
from fluctara.logging import get_logger

logger = get_logger(__name__)

RenderFactory = Callable[[ResourceOperation, dict[str, Any]], Render]
"""Build the renderer for a verified queued request; it may raise to refuse it."""

FailureMapper = Callable[[BaseException], RenderFailure]
"""Translate a confirmed render failure into its public HTTP reason."""

MAX_RENDER_WORKERS = 8

_waiters_lock = threading.Lock()
_waiters: dict[tuple[str, str], list[tuple[asyncio.AbstractEventLoop, asyncio.Event]]] = {}


def _waiter_key(storage_path: str, operation_id: str) -> tuple[str, str]:
    """Identify one operation across every store instance opened on the same file."""
    return str(Path(storage_path).resolve()), operation_id


def announce_operation_change(storage_path: str, operation_id: str) -> None:
    """Wake every coroutine in this process waiting on the operation's ledger state.

    Waiters must reread the ledger: an announcement carries no state itself.
    Event loops that have already closed are skipped.
    """
    with _waiters_lock:
        targets = list(_waiters.get(_waiter_key(storage_path, operation_id), ()))
    for loop, event in targets:
        try:
            loop.call_soon_threadsafe(event.set)
        except RuntimeError:
            continue


async def wait_for_operation_change(storage_path: str, operation_id: str, timeout: float) -> None:
    """Suspend without a worker thread until an announcement or the timeout.

    Parameters
    ----------
    storage_path : str
        Billing database path of the ledger that owns the operation.
    operation_id : str
        Operation whose ledger state the caller will reread afterwards.
    timeout : float
        Maximum seconds to wait. Changes made by another process are not
        announced here, so callers must bound this and poll the ledger.
    """
    key = _waiter_key(storage_path, operation_id)
    entry = (asyncio.get_running_loop(), asyncio.Event())
    with _waiters_lock:
        _waiters.setdefault(key, []).append(entry)
    try:
        await asyncio.wait_for(entry[1].wait(), timeout=max(0.0, timeout))
    except TimeoutError:
        return
    finally:
        # Runs on wake, timeout, cancellation, or collection of a coroutine whose loop closed.
        with _waiters_lock:
            listeners = _waiters[key]
            listeners.remove(entry)
            if not listeners:
                del _waiters[key]


class ResourceDispatcher:
    """Claim and render queued operations with a fixed maximum of worker threads."""

    def __init__(
        self,
        ledger: ResourceLedger,
        results: ResourceResults,
        queue: ResourceQueue,
        *,
        renderer: RenderFactory,
        failure: FailureMapper,
        workers: int,
        poll_seconds: float = 1.0,
        idle_exit_seconds: float | None = None,
    ) -> None:
        """Validate the bound and prepare stopped worker state.

        Parameters
        ----------
        ledger : ResourceLedger
            Application-owned stores sharing one file-backed billing database.
        results : ResourceResults
            Application-owned stores sharing one file-backed billing database.
        queue : ResourceQueue
            Application-owned stores sharing one file-backed billing database.
        renderer : RenderFactory
            Builds the renderer for a verified request. Validation failures raised
            by it or by the renderer confirm that no result was produced.
        failure : FailureMapper
            Maps a confirmed render failure to its public reason.
        workers : int
            Maximum simultaneous renders in this process, 1..8.
        poll_seconds : float
            Longest wait before rechecking the queue for work admitted elsewhere.
        idle_exit_seconds : float | None
            Let idle worker threads exit after this many seconds; ``notify`` starts
            them again. None keeps them running until ``stop``.

        Raises
        ------
        ValueError
            The worker count or timing parameters are out of range.
        """
        if type(workers) is not int or not 1 <= workers <= MAX_RENDER_WORKERS:
            raise ValueError(f"Render workers must be between 1 and {MAX_RENDER_WORKERS}")
        if not 0 < poll_seconds <= 60:
            raise ValueError("Queue poll interval must be within (0, 60] seconds")
        if idle_exit_seconds is not None and idle_exit_seconds <= 0:
            raise ValueError("Idle worker exit must be positive when configured")
        self.ledger, self.results, self.queue = ledger, results, queue
        self.workers = workers
        self._renderer = renderer
        self._failure = failure
        self._poll_seconds = poll_seconds
        self._idle_exit_seconds = idle_exit_seconds
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._threads: list[threading.Thread] = []
        self._inflight: set[str] = set()
        self._unreadable: set[str] = set()
        self._generation = 0
        self._stopping = False

    @property
    def active(self) -> bool:
        """Whether new claims are allowed; False after ``stop`` begins."""
        with self._lock:
            return not self._stopping

    def start(self) -> None:
        """Start worker threads so queued work, including work from before a restart, runs."""
        with self._lock:
            if self._stopping:
                raise RuntimeError("A stopped render dispatcher cannot be restarted")
            self._ensure_threads()
        self.queue.prune()

    def notify(self) -> None:
        """Signal newly admitted work and restart idle-exited workers."""
        with self._lock:
            if self._stopping:
                return
            self._generation += 1
            self._ensure_threads()
            self._wake.notify_all()

    def stop(self, timeout: float) -> bool:
        """End new claims and wait for running renders.

        Parameters
        ----------
        timeout : float
            Seconds to wait for worker threads; native renders cannot be interrupted.

        Returns
        -------
        bool
            True when every worker has exited, so the stores may be closed.
            False leaves the stores to the still-running renders.
        """
        with self._lock:
            self._stopping = True
            self._wake.notify_all()
            threads = list(self._threads)
        deadline = time.monotonic() + max(0.0, timeout)
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        with self._lock:
            self._threads = [thread for thread in self._threads if thread.is_alive()]
            return not self._threads

    def _ensure_threads(self) -> None:
        """Keep exactly the configured number of live workers; caller holds the lock."""
        self._threads = [thread for thread in self._threads if thread.is_alive()]
        while len(self._threads) < self.workers:
            thread = threading.Thread(
                target=self._work, name=f"fluctara-render-{len(self._threads)}", daemon=True
            )
            self._threads.append(thread)
            thread.start()

    def _work(self) -> None:
        """Claim, render and announce until stopped or idle past the exit bound."""
        idle_since = time.monotonic()
        while True:
            with self._lock:
                if self._stopping:
                    return
                generation = self._generation
                excluded = self._inflight | self._unreadable
            entries = self._read_pending(excluded)
            with self._lock:
                # Stopping during the queue read must not start one more claim.
                if self._stopping:
                    return
                claimed = self._claim(entries)
                if claimed is None:
                    idle = time.monotonic() - idle_since
                    if (
                        self._idle_exit_seconds is not None
                        and idle >= self._idle_exit_seconds
                        and generation == self._generation
                    ):
                        current = threading.current_thread()
                        self._threads = [t for t in self._threads if t is not current]
                        return
                    # Work announced during the read has already advanced the generation.
                    self._wake.wait_for(partial(self._changed, generation), self._poll_seconds)
                    continue
            operation, request = claimed
            try:
                self._render(operation, request)
            finally:
                with self._lock:
                    self._inflight.discard(operation.operation_id)
                announce_operation_change(self.ledger.storage_path, operation.operation_id)
            idle_since = time.monotonic()

    def _changed(self, generation: int) -> bool:
        """Whether stop began or work was announced since ``generation``; caller holds the lock."""
        return self._stopping or generation != self._generation

    def _read_pending(self, excluded: set[str]) -> list[QueuedWork]:
        """Read the oldest runnable entries, treating an unreadable queue as empty."""
        try:
            return self.queue.pending(limit=self.workers + 1, exclude=excluded)
        except Exception:
            logger.exception("render_queue_read_failed")
            return []

    def _claim(self, entries: list[QueuedWork]) -> tuple[ResourceOperation, dict[str, Any]] | None:
        """Reserve the oldest readable entry for this process; caller holds the lock.

        The reservation is local to this process. Only the ledger's ``start``
        transition decides which thread or process renders the operation.
        """
        for entry in entries:
            operation_id = entry.operation.operation_id
            if operation_id in self._inflight:
                continue
            if entry.request is None:
                self._unreadable.add(operation_id)
                logger.error(
                    "render_queue_entry_unreadable",
                    operation_id=operation_id,
                    error=type(entry.error).__name__,
                )
                continue
            self._inflight.add(operation_id)
            return entry.operation, entry.request
        return None

    def _render(self, operation: ResourceOperation, request: dict[str, Any]) -> None:
        """Claim dispatch under the shared guard, render, and retain the failure reason."""
        try:
            with resource_worker_guard(self.ledger.storage_path) as guard:
                worker = self.ledger.start(
                    operation.owner, operation.operation_id, guard_identity=guard
                )
                if worker is None:
                    # Another thread or process started or cancelled it after the queue read.
                    return
                self.queue.detach(operation.operation_id)

                def render() -> (
                    tuple[RenderedContent, str] | tuple[RenderedContent, str, dict[str, str]]
                ):
                    """Validate the stored request, then run its original generator."""
                    return self._renderer(operation, request)()

                def record(exc: Exception) -> None:
                    """Store the public reason before the ledger releases the reservation."""
                    self.queue.record_failure(
                        operation.owner, operation.operation_id, self._failure(exc)
                    )

                try:
                    render_started(
                        self.ledger, self.results, operation, worker, render, before_release=record
                    )
                except Exception as exc:
                    self._report_unresolved(operation, exc)
        except ResourceWorkersBusy:
            # Exclusive recovery holds the guard; the entry stays reserved and runnable.
            with self._lock:
                self._wake.wait_for(lambda: self._stopping, self._poll_seconds)
        except Exception:
            logger.exception("render_queue_dispatch_failed", operation_id=operation.operation_id)

    def _report_unresolved(self, operation: ResourceOperation, exc: Exception) -> None:
        """Log a failed render whose reservation could not be released as confirmed."""
        current = self.ledger.get(operation.owner, operation.operation_id)
        if current.status != "released":
            logger.error(
                "render_queue_outcome_unresolved",
                operation_id=operation.operation_id,
                status=current.status,
                error=type(exc).__name__,
            )
