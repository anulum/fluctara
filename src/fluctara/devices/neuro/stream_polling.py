# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL inlet polling
"""Give each LSL subscription its own cancellation signal and exclusive inlet access."""

from __future__ import annotations

import threading
from collections.abc import Callable


class InletPolling:
    """Serialise readers without making a callback wait for its own thread to finish."""

    def __init__(self) -> None:
        """Start with no active reader or pending stop."""
        # A receiver can call start or stop while it holds the reader lock.
        # Neither operation waits for that lock or joins under the control lock.
        self._control = threading.Lock()
        self._reader = threading.Lock()
        self._worker: threading.Thread | None = None
        self._stopped = threading.Event()
        self._stopped.set()

    @property
    def active(self) -> bool:
        """Return whether the current subscription can still deliver data."""
        with self._control:
            return not self._stopped.is_set()

    def start(
        self,
        read: Callable[[threading.Event], str | None],
        lost: Callable[[str], None],
    ) -> None:
        """Retire any previous subscription and start a reader with a fresh signal."""
        with self._control:
            self._stopped.set()
            stopped = threading.Event()
            worker = threading.Thread(target=self._run, args=(stopped, read, lost), daemon=True)
            worker.start()
            self._stopped = stopped
            self._worker = worker

    def stop(self) -> None:
        """Retire the receiver before waiting for the worker, including during a restart."""
        with self._control:
            self._stopped.set()
            worker, self._worker = self._worker, None
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=2.0)

    def _run(
        self,
        stopped: threading.Event,
        read: Callable[[threading.Event], str | None],
        lost: Callable[[str], None],
    ) -> None:
        """Keep a replacement off the inlet until the old callback releases it."""
        with self._reader:
            try:
                reason = read(stopped)
            finally:
                with self._control:
                    retired = stopped.is_set()
                    stopped.set()
            if reason is not None and not retired:
                lost(reason)
