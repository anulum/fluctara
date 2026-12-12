# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Service database lifetimes
"""Give each polling worker one SQLite owner thread and share process resources safely."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, asynccontextmanager, contextmanager
from contextvars import copy_context

from fluctara.db.engine import service_engine_cleanup
from fluctara.mail.provider import service_mail_cleanup
from fluctara.platform.user_store_provider import close_drain_connections, service_auth_cleanup

_lock = threading.Lock()
_active = 0
_cleanup = ExitStack()


@contextmanager
def service_storage() -> Iterator[None]:
    """Release only service-created resources, after the last overlapping lifespan.

    Lifespans may belong to different event loops and can stop in either order.
    Snapshot caller bindings before the first startup touches a database.
    """
    global _active
    with _lock:
        if not _active:
            _cleanup.callback(service_engine_cleanup())
            _cleanup.callback(service_mail_cleanup())
            _cleanup.callback(service_auth_cleanup())
        _active += 1
    try:
        yield
    finally:
        with _lock:
            _active -= 1
            if not _active:
                _cleanup.close()


@asynccontextmanager
async def drain_worker(
    name: str,
) -> AsyncIterator[Callable[[Callable[[], object]], asyncio.Future[object]]]:
    """Run successive drains and cleanup on one thread without sharing it with requests.

    Cancelling the awaiter cannot interrupt a running SQLite transaction. Queue
    cleanup behind it and join the thread before releasing process-wide stores.
    """
    loop = asyncio.get_running_loop()
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"fluctara-drain-{name}") as pool:

        def submit(operation: Callable[[], object]) -> asyncio.Future[object]:
            """Propagate the caller's context as for the other synchronous service hooks."""
            return loop.run_in_executor(pool, copy_context().run, operation)

        try:
            yield submit
        finally:
            await asyncio.shield(submit(close_drain_connections))
