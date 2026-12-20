# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Practice reporting windows
"""Shared rolling UTC windows for recorded practice and dashboard charts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

ReportRange = Literal["today", "week", "month", "quarter", "year", "all", "all_time"]
_DAYS = {"today": 1, "week": 7, "month": 30, "quarter": 90, "year": 365}


@dataclass(frozen=True)
class ReportWindow:
    """Inclusive rolling interval, with one clock reading per report."""

    start: datetime | None
    end: datetime

    @classmethod
    def for_range(cls, name: str) -> ReportWindow:
        """Resolve a public reporting range, retaining the dashboard all-time spelling."""
        now = datetime.now(UTC)
        if name in ("all", "all_time"):
            return cls(None, now)
        if name not in _DAYS:
            raise ValueError(f"Unknown reporting range: {name}")
        return cls(now - timedelta(days=_DAYS[name]), now)

    def includes(self, stamp: object) -> bool:
        """Treat naive ISO timestamps as UTC and keep undated records only for full history."""
        if self.start is None:
            return True
        if not isinstance(stamp, str):
            return False
        try:
            started = datetime.fromisoformat(stamp)
        except ValueError:
            return False
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        return self.start <= started <= self.end
