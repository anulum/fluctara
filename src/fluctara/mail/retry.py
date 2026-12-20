# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Retry Policy
"""Exponential-backoff retry schedule for transient mail delivery failures."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MailRetryPolicy:
    """Bounded exponential-backoff schedule with jitter for transient failures.

    Attributes
    ----------
    max_attempts : int
        Total delivery attempts allowed before a transient failure is
        dead-lettered. The first attempt counts, so ``max_attempts=5`` permits
        four retries after the initial send.
    base_delay_seconds : float
        Delay applied before the first retry.
    backoff_factor : float
        Multiplier applied per additional retry, producing the exponential
        growth ``base * factor**(retry_index)``.
    max_delay_seconds : float
        Upper bound on the exponential term before jitter, so a long-failing
        mailbox does not push retries arbitrarily far into the future.
    jitter_ratio : float
        Fraction of the capped delay that random jitter may add, spreading
        retries so a provider outage does not produce a synchronised retry
        stampede when the outbox holds many rows.
    """

    max_attempts: int = 5
    base_delay_seconds: float = 60.0
    backoff_factor: float = 2.0
    max_delay_seconds: float = 3600.0
    jitter_ratio: float = 0.2

    def __post_init__(self) -> None:
        """Validate the attempt limit and backoff settings."""
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.base_delay_seconds <= 0:
            raise ValueError("base_delay_seconds must be positive")
        if self.backoff_factor < 1:
            raise ValueError("backoff_factor must be at least 1")
        if self.max_delay_seconds < self.base_delay_seconds:
            raise ValueError("max_delay_seconds must be at least base_delay_seconds")
        if not 0 <= self.jitter_ratio <= 1:
            raise ValueError("jitter_ratio must be between 0 and 1")

    def should_retry(self, attempts: int) -> bool:
        """Return whether another attempt is allowed after ``attempts`` failures.

        Parameters
        ----------
        attempts : int
            The number of attempts already made, counting the one that just
            failed.

        Returns
        -------
        bool
            Whether another delivery attempt is allowed.
        """
        return attempts < self.max_attempts

    def delay_seconds(self, attempts: int, jitter: float) -> float:
        """Compute the backoff delay before the retry following ``attempts``.

        Parameters
        ----------
        attempts : int
            The number of attempts already made, counting the one that just
            failed; ``1`` schedules the first retry at ``base_delay_seconds``.
        jitter : float
            A value in ``[0, 1)`` (for example ``random.random()``) scaling the
            jitter band. Values outside the range are clamped so a misbehaving
            source cannot shorten or overshoot the schedule.

        Returns
        -------
        float
            Delay in seconds before the next attempt.
        """
        retry_index = max(0, attempts - 1)
        capped = min(
            self.base_delay_seconds * (self.backoff_factor**retry_index),
            self.max_delay_seconds,
        )
        bounded_jitter = min(1.0, max(0.0, jitter))
        return capped + capped * self.jitter_ratio * bounded_jitter
