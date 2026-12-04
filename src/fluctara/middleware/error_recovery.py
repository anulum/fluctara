# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Error Recovery
"""Circuit breaker, retry and fallback helpers.

Callers use these classes directly. ``create_app`` does not mount this module.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from enum import StrEnum


class CircuitState(StrEnum):
    """Name the closed, open and half-open states of a circuit."""

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass
class CircuitBreakerStats:
    """Report the circuit state, counters and most recent observations.

    Observation times use a monotonic clock and are represented in
    seconds. An unobserved success or failure has a None timestamp.
    """

    state: CircuitState
    failure_count: int
    success_count: int
    last_failure_time: float | None
    last_success_time: float | None


class CircuitBreaker:
    """Circuit breaker pattern: open after N failures, half-open after timeout."""

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout_s: float = 30.0,
        success_threshold: int = 2,
    ):
        """Start a closed circuit with failure and recovery thresholds.

        Configure the recovery timeout in seconds and the number of
        half-open successes needed to close the circuit.
        """
        self._failure_threshold = failure_threshold
        self._recovery_timeout = recovery_timeout_s
        self._success_threshold = success_threshold
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time: float | None = None
        self._last_success_time: float | None = None

    @property
    def state(self) -> CircuitState:
        """Return the current state and advance an expired open circuit.

        A transition to half-open clears the trial success counter.
        """
        if self._state == CircuitState.OPEN and self._last_failure_time:
            elapsed = time.monotonic() - self._last_failure_time
            if elapsed >= self._recovery_timeout:
                self._state = CircuitState.HALF_OPEN
                self._success_count = 0
        return self._state

    @property
    def is_available(self) -> bool:
        """Indicate whether the circuit currently admits an attempt."""
        return self.state != CircuitState.OPEN

    def record_success(self) -> None:
        """Record a successful attempt and update circuit counters.

        In half-open state, count successes toward closing the circuit.
        In other states, reduce the recorded failure count toward zero.
        """
        self._last_success_time = time.monotonic()
        if self._state == CircuitState.HALF_OPEN:
            self._success_count += 1
            if self._success_count >= self._success_threshold:
                self._state = CircuitState.CLOSED
                self._failure_count = 0
        else:
            self._failure_count = max(0, self._failure_count - 1)

    def record_failure(self) -> None:
        """Record a failed attempt and open the circuit at the failure threshold."""
        self._failure_count += 1
        self._last_failure_time = time.monotonic()
        if self._failure_count >= self._failure_threshold:
            self._state = CircuitState.OPEN

    def stats(self) -> CircuitBreakerStats:
        """Snapshot the current state, counters and latest observation times."""
        return CircuitBreakerStats(
            state=self.state,
            failure_count=self._failure_count,
            success_count=self._success_count,
            last_failure_time=self._last_failure_time,
            last_success_time=self._last_success_time,
        )

    def reset(self) -> None:
        """Close the circuit and clear its success and failure counters.

        The observation timestamps remain available in the snapshot.
        """
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0


class RetryPolicy:
    """Exponential backoff retry with max attempts."""

    def __init__(self, max_attempts: int = 3, base_delay_s: float = 1.0, max_delay_s: float = 30.0):
        """Store the attempt limit and base and maximum delays in seconds."""
        self.max_attempts = max_attempts
        self.base_delay = base_delay_s
        self.max_delay = max_delay_s

    def get_delay(self, attempt: int) -> float:
        """Return the capped exponential delay in seconds for an attempt index.

        Index zero uses the configured base delay, subject to the cap.
        """
        delay: float = self.base_delay * (2**attempt)
        return min(delay, self.max_delay)

    def should_retry(self, attempt: int) -> bool:
        """Return whether the attempt index is below the configured limit."""
        return attempt < self.max_attempts


class FallbackRegistry:
    """Store fallback values by service name."""

    def __init__(self) -> None:
        """Start with an empty mapping of services to fallback values."""
        self._fallbacks: dict[str, object] = {}

    def register(self, service: str, fallback_value: object) -> None:
        """Store the fallback value for a service, replacing its previous entry."""
        self._fallbacks[service] = fallback_value

    def get(self, service: str) -> object | None:
        """Return the stored fallback value or None for an unregistered service."""
        return self._fallbacks.get(service)

    def has(self, service: str) -> bool:
        """Check whether the service has an entry, including a stored None."""
        return service in self._fallbacks
