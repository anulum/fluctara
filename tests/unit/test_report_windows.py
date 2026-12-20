# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Practice report window boundaries
"""Pin the inclusive UTC cutoffs shared by the dashboard and session stores."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from fluctara.analytics.windows import ReportWindow


@pytest.mark.parametrize(
    ("name", "days"),
    [("today", 1), ("week", 7), ("month", 30), ("quarter", 90), ("year", 365)],
)
def test_rolling_cutoffs(name: str, days: int) -> None:
    """Use the report's own clock reading to exercise both exact endpoints."""
    before = datetime.now(UTC)
    window = ReportWindow.for_range(name)
    assert before <= window.end <= datetime.now(UTC)
    assert window.start is not None
    assert window.end - window.start == timedelta(days=days)

    tick = timedelta.resolution
    for zone in (UTC, timezone(timedelta(hours=-7)), timezone(timedelta(hours=5, minutes=30))):
        start = window.start.astimezone(zone)
        end = window.end.astimezone(zone)
        assert not window.includes((start - tick).isoformat())
        assert window.includes(start.isoformat())
        assert window.includes(end.isoformat())
        assert not window.includes((end + tick).isoformat())

    assert window.includes(window.start.astimezone(UTC).replace(tzinfo=None).isoformat())
    assert window.includes(window.end.astimezone(UTC).replace(tzinfo=None).isoformat())


@pytest.mark.parametrize("stamp", [None, "", "invalid-date"])
def test_undated_history(stamp: str | None) -> None:
    """Only full history can count a practice record without a usable timestamp."""
    assert not ReportWindow.for_range("month").includes(stamp)
    for name in ("all", "all_time"):
        assert ReportWindow.for_range(name).includes(stamp)


def test_unknown_range() -> None:
    """Never silently widen a misspelled report to full history."""
    with pytest.raises(ValueError, match="Unknown reporting range"):
        ReportWindow.for_range("monthly")
