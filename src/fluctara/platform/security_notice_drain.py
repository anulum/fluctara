# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable auth security-notice outbox drainer
"""Production drainer transferring committed auth security notices into the mail outbox."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fluctara.config import auth_db_in_memory
from fluctara.mail.provider import get_mail_service, get_mail_store
from fluctara.platform.auth_tx import (
    DEFAULT_SECURITY_NOTICE_MAX_ATTEMPTS,
    has_pending_security_notices,
    list_pending_security_notices,
    mark_security_notice_result,
)
from fluctara.platform.security_notification_service import SecurityNotificationFlow
from fluctara.platform.service_storage import drain_worker
from fluctara.platform.user_store_provider import get_mfa_store, get_user_store

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SecurityNoticeDrainReport:
    """Outcome summary of one durable security-notice drain cycle.

    Attributes
    ----------
    sent : int
        Notices idempotently enqueued into the mail outbox and marked ``sent``.
    retried : int
        Notices that hit a transient mail-store failure and stay ``pending``.
    dead_lettered : int
        Notices retired to ``dead_letter`` after exhausting bounded retries or
        when the owning account or event type is no longer dispatchable.
    """

    sent: int
    retried: int
    dead_lettered: int


def drain_auth_security_notice_outbox(
    *,
    user_id: str | None = None,
    limit: int = 100,
    max_attempts: int = DEFAULT_SECURITY_NOTICE_MAX_ATTEMPTS,
) -> SecurityNoticeDrainReport:
    """Drain committed ``security_notice_outbox`` intents into the durable mail outbox.

    Every mail template enqueue carries an ``event_id``-scoped idempotency key, so
    retries after partial failures or overlapping worker ticks never duplicate email.

    Parameters
    ----------
    user_id : str | None
        Optional account identifier to restrict draining to one user during
        opportunistic authenticated-route checks. ``None`` drains all pending rows.
    limit : int
        Maximum pending rows inspected in one pass.
    max_attempts : int
        Bounded maximum attempts before retiring a failing row to ``dead_letter``.

    Returns
    -------
    SecurityNoticeDrainReport
        Counts of notices sent, kept pending for retry, and dead-lettered.
    """
    conn = get_mfa_store()._conn()
    if not has_pending_security_notices(conn, user_id=user_id):
        return SecurityNoticeDrainReport(sent=0, retried=0, dead_lettered=0)

    pending = list_pending_security_notices(conn, user_id=user_id, limit=max(1, limit))
    if not pending:
        return SecurityNoticeDrainReport(sent=0, retried=0, dead_lettered=0)

    users = get_user_store()
    sent = 0
    retried = 0
    dead_lettered = 0

    for item in pending:
        event_id = str(item["event_id"])
        item_user_id = str(item["user_id"])
        event_type = str(item["event_type"])
        user = users.get_user(item_user_id)
        if user is None:
            outcome = mark_security_notice_result(
                conn,
                event_id=event_id,
                delivered=False,
                error="user_not_found",
                max_attempts=max_attempts,
                permanent_failure=True,
            )
            if outcome == "dead_letter":
                dead_lettered += 1
            continue
        try:
            flow = SecurityNotificationFlow(
                mail_store=get_mail_store(),
                mail_service=get_mail_service(),
            )
            if event_type == "mfa_enabled":
                flow.queue_mfa_enabled(user=user, event_id=event_id)
            elif event_type == "mfa_disabled":
                flow.queue_mfa_disabled(user=user, event_id=event_id)
            elif event_type == "mfa_recovery_codes_regenerated":
                flow.queue_mfa_recovery_codes_regenerated(user=user, event_id=event_id)
            elif event_type == "passkey_removed":
                flow.queue_passkey_removed(user=user, event_id=event_id)
            else:
                outcome = mark_security_notice_result(
                    conn,
                    event_id=event_id,
                    delivered=False,
                    error=f"unknown_event_type:{event_type}",
                    max_attempts=max_attempts,
                    permanent_failure=True,
                )
                if outcome == "dead_letter":
                    dead_lettered += 1
                continue
        except Exception as exc:
            logger.warning(
                "Security notice outbox retry deferred for event_id=%s (%s)",
                event_id,
                type(exc).__name__,
            )
            outcome = mark_security_notice_result(
                conn,
                event_id=event_id,
                delivered=False,
                error=type(exc).__name__,
                max_attempts=max_attempts,
            )
            if outcome == "dead_letter":
                dead_lettered += 1
            elif outcome == "pending":
                retried += 1
            continue

        mark_security_notice_result(conn, event_id=event_id, delivered=True)
        sent += 1

    return SecurityNoticeDrainReport(sent=sent, retried=retried, dead_lettered=dead_lettered)


@asynccontextmanager
async def security_notice_worker(poll_interval: float) -> AsyncIterator[Callable[[], bool]]:
    """Run one lifespan's outbox worker and expose its own readiness check.

    With an in-memory auth database (dev and tests) a cycle does no work: that database's
    one connection belongs to the requests, whose own drains deliver its notices.
    """
    stop: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    last_cycle_ok = False

    async def poll() -> None:
        """Drain pending notices until this lifespan shuts down."""
        nonlocal last_cycle_ok
        async with drain_worker("notices") as submit:
            while not stop.done():
                try:
                    # An in-memory auth database is drained by the requests that use it.
                    if not auth_db_in_memory():
                        await submit(drain_auth_security_notice_outbox)
                except Exception:
                    last_cycle_ok = False
                else:
                    last_cycle_ok = True
                # A timeout must not cancel the poller, even momentarily.
                # The readiness probe can observe task.cancelling() from another thread.
                await asyncio.wait((stop,), timeout=poll_interval)

    task = asyncio.create_task(poll(), name="security-notice-poller")

    def ready() -> bool:
        """Require a successful cycle and a worker that is still running."""
        return last_cycle_ok and not task.cancelling() and not task.done()

    try:
        yield ready
    finally:
        # Finish any in-flight drain without intercepting cancellation of the lifespan.
        stop.set_result(None)
        await asyncio.wait((task,))
        if not task.cancelled():
            task.result()
