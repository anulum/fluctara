# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device sample subscriptions
"""Route device readings to trusted queues and to the current account's subscribers."""

from __future__ import annotations

import threading
from queue import Full, Queue, ShutDown
from typing import Any


class DeviceSubscription:
    """Own a single registration, even when a queue is later registered again."""

    def __init__(self, queue: Queue[Any], owner: str | None) -> None:
        """Start accepting samples for one queue."""
        self.owner = owner
        self._queue = queue
        self._delivery = threading.RLock()
        self._active = True

    def retire(self) -> None:
        """Finish a current offer and prevent later offers through this registration."""
        with self._delivery:
            self._active = False

    def deliver(self, sample: dict[str, Any]) -> bool:
        """Return false when a closed or full queue cannot accept a reading."""
        with self._delivery:
            if not self._active:
                return True
            try:
                self._queue.put_nowait(sample)
            except ShutDown:
                return False
            except Full:
                return self._replace_oldest(sample)
            return True

    def _replace_oldest(self, sample: dict[str, Any]) -> bool:
        """Account for the item we consume, even if the replacement fails."""
        try:
            self._queue.get_nowait()
            try:
                self._queue.put_nowait(sample)
            finally:
                # A consumer waiting in join must also see the replacement.
                self._queue.task_done()
        except Exception:
            # A consumer can win the race to the oldest item. Keep other queues running.
            return False
        return True


class DeviceListeners:
    """Keep ordered subscriptions by account without holding the registry lock during delivery."""

    def __init__(self) -> None:
        """Create an empty registry of trusted and account-specific subscriptions."""
        self._lock = threading.Lock()
        self._registered: dict[Queue[Any], DeviceSubscription] = {}
        self._groups: dict[str | None, tuple[DeviceSubscription, ...]] = {}
        self._drops = 0

    @property
    def drops(self) -> int:
        """Count samples that an active queue could not receive."""
        with self._lock:
            return self._drops

    def add(self, queue: Queue[Any], owner: str | None) -> None:
        """Register the queue once for this owner.

        Parameters
        ----------
        queue : Queue[Any]
            Destination for the samples.
        owner : str | None
            Account to follow, or all accounts for a trusted consumer.

        Raises
        ------
        ValueError
            The queue is still registered with another scope.
        """
        with self._lock:
            existing = self._registered.get(queue)
            if existing is not None:
                if existing.owner != owner:
                    raise ValueError("Remove the listener before changing its owner")
                return
            entry = DeviceSubscription(queue, owner)
            self._registered[queue] = entry
            self._groups[owner] = (*self._groups.get(owner, ()), entry)

    def remove(self, queue: Queue[Any]) -> None:
        """Retire the selected registration while unrelated accounts keep receiving data."""
        with self._lock:
            entry = self._registered.get(queue)
        if entry is None:
            return
        entry.retire()
        with self._lock:
            # A concurrent removal may have finished and the queue may be in use again.
            if self._registered.get(queue) is not entry:
                return
            del self._registered[queue]
            group = tuple(item for item in self._groups[entry.owner] if item is not entry)
            if group:
                self._groups[entry.owner] = group
            else:
                del self._groups[entry.owner]

    def publish(self, owner: str | None, sample: dict[str, Any]) -> None:
        """Offer the same reading to trusted subscribers first, then to its account."""
        with self._lock:
            trusted = self._groups.get(None, ())
            scoped = self._groups.get(owner, ()) if owner is not None else ()
        for entry in trusted + scoped:
            if not entry.deliver(sample):
                with self._lock:
                    self._drops += 1
