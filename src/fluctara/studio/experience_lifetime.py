# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cooperative lifetime for original portable file processing
"""Share cancellation and actual monotonic deadlines across file-processing owners."""

import math
import time
from threading import Event


class ExperienceDeadlineExceeded(RuntimeError):
    """Portable processing was cancelled or exceeded its original finite work budget."""


class ExperienceLifetime:
    """Own one finite processing interval and a thread-safe irrevocable cancellation."""

    def __init__(self, seconds: float) -> None:
        """Start the actual monotonic interval, refusing absent or unlimited allowances.

        Parameters
        ----------
        seconds : float
            Positive finite elapsed-time allowance. HTTP/export callers pass the
            original validated operator job budget, without renewing it between reads.

        Raises
        ------
        ValueError
            The processing budget is not finite and positive.
        """
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("Experience processing requires a finite positive budget")
        self._deadline = time.monotonic() + seconds
        self._cancelled = Event()

    def checkpoint(self) -> None:
        """Refuse subsequent reads or saves after explicit cancellation or elapsed time.

        Raises
        ------
        ExperienceDeadlineExceeded
            This caller has cancelled or exhausted the original processing interval.
        """
        if self._cancelled.is_set() or time.monotonic() >= self._deadline:
            raise ExperienceDeadlineExceeded("Experience processing stopped")

    def cancel(self) -> None:
        """Irrevocably cancel this interval, including from another request or worker thread."""
        self._cancelled.set()
