# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device samples on their way to a socket
"""A queue between the thread of a device and the socket that shows its samples.

A device delivers from a thread of its own, the socket sends on the event loop. Waiting for
the next sample in a thread would take one thread for every connected device, so the queue
wakes the event loop instead.
"""

from __future__ import annotations

import asyncio
import contextlib
from queue import Empty, Queue
from typing import Any


class SampleQueue(Queue[dict[str, Any]]):
    """A queue that any thread fills and the event loop that made it empties."""

    def __init__(self, maxsize: int) -> None:
        """Bind the queue to the running event loop.

        Parameters
        ----------
        maxsize : int
            Samples that wait at most.
        """
        super().__init__(maxsize)
        self._loop = asyncio.get_running_loop()
        self._filled = asyncio.Event()

    def put(self, item: dict[str, Any], block: bool = True, timeout: float | None = None) -> None:
        """Add a sample and wake the reader.

        Parameters
        ----------
        item : dict[str, Any]
            Sample of a device.
        block : bool
            Wait for room instead of raising :class:`queue.Full`.
        timeout : float | None
            Longest wait for room in seconds, or None for no limit.
        """
        super().put(item, block, timeout)
        # A device may deliver once more after the server has closed its event loop.
        with contextlib.suppress(RuntimeError):
            self._loop.call_soon_threadsafe(self._filled.set)

    async def next(self) -> dict[str, Any]:
        """Wait for the next sample without occupying a thread.

        Returns
        -------
        dict[str, Any]
            Oldest sample in the queue.
        """
        while True:
            try:
                return self.get_nowait()
            except Empty:
                # The event is set on this loop only, so a sample added since then wakes it.
                self._filled.clear()
                await self._filled.wait()
