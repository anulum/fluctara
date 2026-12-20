# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Delivery
"""Retry-aware delivery worker that drains the durable mail outbox."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fluctara.mail.retry import MailRetryPolicy
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.mail.transport import (
    MailTransport,
    PermanentMailDeliveryError,
    TransientMailDeliveryError,
)

DELIVERED = "delivered"
RETRY_SCHEDULED = "retry_scheduled"
DEAD_LETTER = "dead_letter"


@dataclass(frozen=True)
class MailDeliveryAttempt:
    """Outcome of one outbox row passing through the transport.

    A delivery failure is reported as data, not raised, so the drain loop can
    process the rest of the batch. ``status`` is one of ``delivered``,
    ``retry_scheduled``, or ``dead_letter``.
    """

    outbox_id: str
    status: str
    provider_message_id: str | None = None
    error: str | None = None
    attempts: int = 0
    next_attempt_at: str | None = None


@dataclass(frozen=True)
class MailDrainSummary:
    """Aggregate result of a bounded drain pass over the outbox."""

    delivered: int = 0
    retried: int = 0
    dead_lettered: int = 0

    @property
    def attempted(self) -> int:
        """Return the number of rows acted on during the drain pass."""
        return self.delivered + self.retried + self.dead_lettered


class MailDeliveryWorker:
    """Drain queued mail through a transport with bounded backoff retries.

    Permanent provider rejections are dead-lettered immediately. Transient
    failures are rescheduled with exponential backoff until the retry budget is
    exhausted, after which they are dead-lettered for operator review. The
    ``clock`` and ``jitter`` seams keep retry scheduling deterministic in tests.
    """

    def __init__(
        self,
        store: SQLiteMailStore,
        transport: MailTransport,
        *,
        retry_policy: MailRetryPolicy | None = None,
        clock: Callable[[], datetime] | None = None,
        jitter: Callable[[], float] | None = None,
    ) -> None:
        """Configure queued delivery with its transport and retry policy."""
        self._store = store
        self._transport = transport
        self._retry_policy = retry_policy or MailRetryPolicy()
        self._clock = clock or (lambda: datetime.now(UTC))
        self._jitter = jitter or random.random

    def deliver_next(self) -> MailDeliveryAttempt | None:
        """Attempt the next due outbox row and persist its delivery outcome.

        Returns
        -------
        MailDeliveryAttempt | None
            The attempt outcome, or ``None`` when no due row is queued.
        """
        message = self._store.next_queued(now=self._clock().isoformat())
        if message is None:
            return None
        outbox_id = str(message["id"])
        attempts = int(message.get("attempts", 0) or 0) + 1
        try:
            result = self._transport.deliver(message)
        except PermanentMailDeliveryError as exc:
            return self._dead_letter(outbox_id, str(exc), attempts)
        except TransientMailDeliveryError as exc:
            return self._retry_or_dead_letter(outbox_id, str(exc), attempts)
        except Exception as exc:
            # Unexpected failure: a malformed row (e.g. invalid header characters
            # raising ValueError while building the message), a transport defect,
            # or any other non-delivery error. Never let one row crash the drain
            # or re-select first on every pass — dead-letter it with the recorded
            # cause so it leaves the queue and is visible to operators.
            return self._dead_letter(outbox_id, f"unexpected delivery error: {exc}", attempts)
        self._store.mark_sent(outbox_id, result.provider_message_id, result.event_type)
        return MailDeliveryAttempt(
            outbox_id=outbox_id,
            status=DELIVERED,
            provider_message_id=result.provider_message_id,
            attempts=attempts,
        )

    def drain(self, limit: int) -> MailDrainSummary:
        """Process up to ``limit`` due outbox rows and return an outcome tally.

        Rescheduled rows move their ``scheduled_at`` into the future, so they are
        not re-fetched within the same pass; the loop therefore makes progress
        and stops once the queue is drained or the limit is reached.
        """
        delivered = 0
        retried = 0
        dead_lettered = 0
        for _ in range(max(0, limit)):
            attempt = self.deliver_next()
            if attempt is None:
                break
            if attempt.status == DELIVERED:
                delivered += 1
            elif attempt.status == RETRY_SCHEDULED:
                retried += 1
            else:
                dead_lettered += 1
        return MailDrainSummary(
            delivered=delivered,
            retried=retried,
            dead_lettered=dead_lettered,
        )

    def _retry_or_dead_letter(
        self,
        outbox_id: str,
        error: str,
        attempts: int,
    ) -> MailDeliveryAttempt:
        if not self._retry_policy.should_retry(attempts):
            return self._dead_letter(outbox_id, error, attempts)
        delay = self._retry_policy.delay_seconds(attempts, self._jitter())
        retry_at = (self._clock() + timedelta(seconds=delay)).isoformat()
        self._store.mark_for_retry(outbox_id, error, retry_at)
        return MailDeliveryAttempt(
            outbox_id=outbox_id,
            status=RETRY_SCHEDULED,
            error=error,
            attempts=attempts,
            next_attempt_at=retry_at,
        )

    def _dead_letter(
        self,
        outbox_id: str,
        error: str,
        attempts: int,
    ) -> MailDeliveryAttempt:
        self._store.mark_failed(outbox_id, error)
        return MailDeliveryAttempt(
            outbox_id=outbox_id,
            status=DEAD_LETTER,
            error=error,
            attempts=attempts,
        )
