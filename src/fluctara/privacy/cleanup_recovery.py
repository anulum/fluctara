# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recover interrupted consent erasure
"""Serialise consent transitions and drain unfinished erasures after a restart."""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager, suppress
from pathlib import Path
from threading import Lock

from fastapi import HTTPException

from fluctara.privacy._pending_cleanup import CleanupJournal

ERASED_PURPOSES = frozenset({"PUR-BIOMETRIC", "PUR-COGNITIVE", "PUR-DEVICE"})
_LOG = logging.getLogger(__name__)
_MEMORY = tuple(Lock() for _ in range(64))


class CleanupUnavailable(HTTPException):
    """Retryable error without store, identity or reading details."""

    def __init__(self) -> None:
        """Tell clients when to try again."""
        super().__init__(
            503,
            detail={
                "code": "consent_cleanup_pending",
                "message": "We are still removing earlier data. Please retry in a moment.",
            },
            headers={"Retry-After": "15"},
        )


@contextmanager
def _reserve(store: CleanupJournal, user: str, purpose: str) -> Iterator[None]:
    """Keep the journal itself free while another database commits a deletion."""
    if purpose not in ERASED_PURPOSES:
        yield
        return
    if store.path == ":memory:":
        with _MEMORY[hash((user, purpose)) % len(_MEMORY)]:
            yield
        return

    import fcntl

    # Fixed stripes bound the number of files and keep account names off disk.
    # Do not open and close the SQLite inode here. That can release SQLite's locks.
    stripe = store.subject_ref(user + "/" + purpose)[-2:]
    journal = Path(store.path).resolve()
    path = journal.with_name(journal.name + ".cleanup-" + stripe + ".lock")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


@contextmanager
def consent_change(store: CleanupJournal, user: str, purpose: str) -> Iterator[None]:
    """Order a grant, denial or retry with every server sharing this journal.

    Parameters
    ----------
    store : CleanupJournal
        Journal shared by the servers writing the protected stores.
    user : str
        Authenticated owner of the choice.
    purpose : str
        Choice whose protected stores are changing.

    Yields
    ------
    None
        Exclusive access to the pending decision until all stores have committed.

    Raises
    ------
    CleanupUnavailable
        Journal or reservation errors give a retryable HTTP 503.
    """
    try:
        with _reserve(store, user, purpose):
            yield
    except OSError, sqlite3.Error:
        raise CleanupUnavailable() from None


def retry_pending_cleanup(user: str, purpose: str) -> None:
    """Recheck a queued decision under reservation before opening a fresh session."""
    from fluctara.api.v1.privacy import _cleanup_choice, get_rights_store
    from fluctara.db.engine import get_session

    store = get_rights_store()
    with consent_change(store, user, purpose):
        # Another server may have finished and accepted a new grant since the snapshot.
        if purpose in store.pending_purposes(user):
            with get_session() as db:
                _cleanup_choice(purpose, user, db, store)


def retry_pending_cleanups() -> None:
    """Keep trying other accounts even if one erasure fails."""
    from fluctara.api.v1.privacy import get_rights_store

    try:
        pending = get_rights_store().pending_cleanups()
    except Exception as error:
        _LOG.error("Cannot read pending consent erasures (%s)", type(error).__name__)
        return
    for user, purpose in pending:
        try:
            retry_pending_cleanup(user, purpose)
        except Exception as error:
            _LOG.error("Consent erasure still pending (%s)", type(error).__name__)


@asynccontextmanager
async def cleanup_worker() -> AsyncIterator[None]:
    """Attempt recovery before accepting traffic, then retry every fifteen seconds.

    Yields
    ------
    None
        The running service. Shutdown joins the thread before storage closes.
    """
    # Routers import this module; the service storage would load the mail stack with it.
    from fluctara.platform.service_storage import drain_worker

    async with drain_worker("consent") as submit:
        await submit(retry_pending_cleanups)

        async def repeat() -> None:
            """Keep recovery off the event loop and independent of account recovery."""
            while True:
                await asyncio.sleep(15)
                await submit(retry_pending_cleanups)

        task = asyncio.create_task(repeat())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
