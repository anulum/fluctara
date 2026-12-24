# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded ambient render admission
"""Process-local admission; cancelled callers retain slots until work finishes."""

from __future__ import annotations

import asyncio
import time
from collections import Counter, deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock

from fluctara.audio.ambient_chunks import AmbientChunkError, render_ambient_chunk
from fluctara.contracts.ambient_playback import AmbientChunkRequest, AmbientChunkRequestV2

_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="fluctara-ambient")


class AmbientAdmission:
    """Limit accepted renders to 120/min/principal, 1200/min/process and 2/4 active.

    The sliding ledger stores at most 1200 successful admissions. No task is
    queued until a slot is reserved. Native work cannot be forcibly cancelled;
    detached HTTP callers leave a retained task which releases its slot only
    on completion. The process-wide four-thread executor joins on interpreter
    shutdown; native-future callbacks retain slots even if an event loop closes.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Track render admission using the supplied clock."""
        self._clock = clock
        self._lock = Lock()
        self._hits: deque[tuple[float, str]] = deque()
        self._rates: Counter[str] = Counter()
        self._active: Counter[str] = Counter()
        self._tasks: set[Future[bytes]] = set()
        self._observations: Counter[str] = Counter()

    def _reserve(self, principal: str) -> None:
        """Check rate and concurrency limits before reserving a render slot."""
        with self._lock:
            now = self._clock()
            while self._hits and self._hits[0][0] <= now - 60:
                _, expired = self._hits.popleft()
                self._rates[expired] -= 1
                if not self._rates[expired]:
                    del self._rates[expired]
            if len(self._hits) >= 1200 or self._rates[principal] >= 120:
                self._observations["rate_rejected"] += 1
                raise AmbientChunkError(429, "ambient_rate_limited")
            if sum(self._active.values()) >= 4 or self._active[principal] >= 2:
                self._observations["capacity_rejected"] += 1
                raise AmbientChunkError(429, "ambient_busy")
            self._hits.append((now, principal))
            self._rates[principal] += 1
            self._active[principal] += 1

    def _completed(self, task: Future[bytes], principal: str, started: float) -> None:
        """Release the render slot and record elapsed time, failures and source refusals."""
        with self._lock:
            self._tasks.discard(task)
            self._active[principal] -= 1
            if not self._active[principal]:
                del self._active[principal]
            self._observations["completed"] += 1
            self._observations["elapsed_microseconds"] += int(
                max(0, self._clock() - started) * 1_000_000
            )
            error = None if task.cancelled() else task.exception()
            if task.cancelled() or error is not None:
                self._observations["render_failed"] += 1
            if isinstance(error, AmbientChunkError) and error.status in (404, 410):
                self._observations["source_rejected"] += 1

    async def render(
        self, principal: str, request: AmbientChunkRequest | AmbientChunkRequestV2
    ) -> bytes:
        """Admit one bounded render and retain ownership if its caller disconnects."""
        self._reserve(principal)
        started = self._clock()
        try:
            task = _executor.submit(render_ambient_chunk, request)
        except RuntimeError:
            task = Future()
            task.set_exception(AmbientChunkError(503, "ambient_executor_unavailable"))
        with self._lock:
            self._tasks.add(task)
        task.add_done_callback(lambda done: self._completed(done, principal, started))
        try:
            return await asyncio.shield(asyncio.wrap_future(task))
        except asyncio.CancelledError:
            with self._lock:
                self._observations["caller_cancelled"] += 1
            raise

    def observations(self) -> dict[str, int]:
        """Return aggregate counters only, with no principal or correlation labels."""
        with self._lock:
            return {
                **self._observations,
                "active": sum(self._active.values()),
                "retained_tasks": len(self._tasks),
                "window_admissions": len(self._hits),
            }
