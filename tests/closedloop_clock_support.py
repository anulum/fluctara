# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — A wall clock for closed-loop tests that send live data faster than real time
"""A wall clock for closed-loop tests that send live data faster than real time.

A live coordinator evaluates its rules at most once per tick of wall time, so a burst of
buffered data is evaluated once. Tests that send seconds of live data in milliseconds pass
this clock to :class:`~fluctara.closedloop.coordinator.ClosedLoopCoordinator` to stand for
real-time delivery: every read advances it by ``step`` seconds, so each data tick also has
its wall tick.
"""

from __future__ import annotations


class PacedClock:
    """A monotonic clock that advances by ``step`` seconds each time it is read."""

    def __init__(self, step: float = 1.0, start: float = 1000.0) -> None:
        self.now = start
        self.step = step

    def __call__(self) -> float:
        """Advance by ``step`` and return the new time in seconds."""
        self.now += self.step
        return self.now
