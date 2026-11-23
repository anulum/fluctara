# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group-room average clock test support
"""A settable server clock for the group-room average release, shared by the group tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

import fluctara.sessions.group as group_module
from fluctara.sessions.group import AVERAGE_TICK_MS

#: A moment on a tick boundary, so ``advance_ticks(1)`` crosses exactly one boundary.
START = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


class GroupClock:
    """The clock :func:`fluctara.sessions.group.server_now` reads while a test runs."""

    def __init__(self, start: datetime = START) -> None:
        """Start at ``start``."""
        self.moment = start

    def now(self) -> datetime:
        """Return the current test moment."""
        return self.moment

    def advance_ticks(self, ticks: int = 1) -> None:
        """Move the clock ``ticks`` whole release ticks forward."""
        self.moment += timedelta(milliseconds=AVERAGE_TICK_MS * ticks)


def install_group_clock(monkeypatch: pytest.MonkeyPatch) -> GroupClock:
    """Point the group engine's public clock at a new :class:`GroupClock` and return it."""
    clock = GroupClock()
    monkeypatch.setattr(group_module, "server_now", clock.now)
    return clock
