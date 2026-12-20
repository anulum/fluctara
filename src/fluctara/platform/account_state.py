# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Per-account in-memory state
"""Bounded per-account instances of stateful signal engines.

Streaming engines (EVS scorer, HRV buffer, closed-loop controller) keep state between
requests. Held in one module global, that state is shared by every signed-in account, so one
person's samples change another person's scores. :class:`AccountState` gives each account its
own instance, created on first use, and bounds memory by evicting the least recently used
account beyond a cap and any account idle longer than a limit. The state is process-local and
lost on restart; it is working state for a live session, not a record.

An instance can own running resources (a session's device thread, for example). The optional
``on_evict`` callback receives every instance the state drops without handing it back to a
caller, so its owner can release them; it runs outside the lock.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable

logger = logging.getLogger(__name__)

DEFAULT_MAX_ACCOUNTS = 1024
DEFAULT_IDLE_SECONDS = 1800.0


class AccountState[T]:
    """One lazily created instance per account, bounded in count and idle time."""

    def __init__(
        self,
        factory: Callable[[], T],
        *,
        max_accounts: int = DEFAULT_MAX_ACCOUNTS,
        idle_seconds: float = DEFAULT_IDLE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        on_evict: Callable[[T], None] | None = None,
    ) -> None:
        """Hold no instances until an account asks for one.

        ``on_evict`` is called once for each instance dropped by idle expiry, by the account
        cap, by :meth:`set` replacing a different instance, by :meth:`discard` or by
        :meth:`clear`. :meth:`pop` hands the instance to its caller instead.

        Parameters
        ----------
        factory : Callable[[], T]
            Constructor for a new account's state.
        max_accounts : int
            Maximum number of account states retained.
        idle_seconds : float
            Inactivity period before an account becomes eligible for eviction.
        clock : Callable[[], float]
            Time source for account inactivity tracking.
        on_evict : Callable[[T], None] | None
            Cleanup callback for a discarded account state.

        Raises
        ------
        ValueError
            If ``max_accounts`` is below one or ``idle_seconds`` is not a positive finite number.
        """
        if max_accounts < 1:
            raise ValueError("max_accounts must be at least 1")
        if not (math.isfinite(idle_seconds) and idle_seconds > 0):
            raise ValueError("idle_seconds must be a positive finite number")
        self._factory = factory
        self._max_accounts = max_accounts
        self._idle_seconds = idle_seconds
        self._clock = clock
        self._on_evict = on_evict
        self._entries: OrderedDict[str, tuple[T, float]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, account_id: str, factory: Callable[[], T] | None = None) -> T:
        """Return the account's instance, creating it on first use.

        ``factory`` builds this account's instance instead of the default one, which lets a
        caller pass a builder that needs the account it is building for.

        A factory exception (for example a missing compiled engine) propagates and stores
        nothing.
        """
        now = self._clock()
        with self._lock:
            dropped = self._expire(now)
            entry = self._entries.get(account_id)
            if entry is None:
                instance = (factory or self._factory)()
                if len(self._entries) >= self._max_accounts:
                    dropped.append(self._entries.popitem(last=False)[1][0])
            else:
                instance = entry[0]
            self._entries[account_id] = (instance, now)
            self._entries.move_to_end(account_id)
        self._release(dropped)
        return instance

    def set(self, account_id: str, instance: T) -> None:
        """Hold ``instance`` for the account, replacing whatever it held before."""
        now = self._clock()
        with self._lock:
            dropped = self._expire(now)
            previous = self._entries.get(account_id)
            if previous is None:
                if len(self._entries) >= self._max_accounts:
                    dropped.append(self._entries.popitem(last=False)[1][0])
            elif previous[0] is not instance:
                dropped.append(previous[0])
            self._entries[account_id] = (instance, now)
            self._entries.move_to_end(account_id)
        self._release(dropped)

    def discard(self, account_id: str) -> None:
        """Forget the account's instance, if any."""
        with self._lock:
            entry = self._entries.pop(account_id, None)
        self._release([] if entry is None else [entry[0]])

    def pop(self, account_id: str) -> T | None:
        """Forget the account's instance and return it, or ``None`` when it held none.

        Nothing is created: an account without an instance stays without one. An instance
        idle beyond the limit counts as gone, as it would for :meth:`get`.
        """
        with self._lock:
            dropped = self._expire(self._clock())
            entry = self._entries.pop(account_id, None)
        self._release(dropped)
        return None if entry is None else entry[0]

    def clear(self) -> None:
        """Forget every account's instance."""
        with self._lock:
            dropped = [instance for instance, _ in self._entries.values()]
            self._entries.clear()
        self._release(dropped)

    def __len__(self) -> int:
        """Return the number of accounts currently holding an instance."""
        with self._lock:
            dropped = self._expire(self._clock())
            count = len(self._entries)
        self._release(dropped)
        return count

    def _expire(self, now: float) -> list[T]:
        """Drop accounts idle for longer than the limit and return their instances.

        The caller holds the lock and passes the result to :meth:`_release` after leaving it.
        """
        dropped: list[T] = []
        while self._entries:
            account_id, (instance, last_used) = next(iter(self._entries.items()))
            if now - last_used <= self._idle_seconds:
                break
            del self._entries[account_id]
            dropped.append(instance)
        return dropped

    def _release(self, dropped: list[T]) -> None:
        """Hand each dropped instance to ``on_evict``; the caller must not hold the lock.

        One failing release is logged by exception type only and does not stop the others:
        the request that happened to trigger an eviction belongs to another account and must
        not fail because of it.
        """
        if self._on_evict is None:
            return
        for instance in dropped:
            try:
                self._on_evict(instance)
            except Exception as error:
                logger.error(
                    "Releasing an evicted per-account instance failed: %s", type(error).__name__
                )
