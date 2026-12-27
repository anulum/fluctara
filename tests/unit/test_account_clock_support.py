# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for the clocks used by other tests
"""The day of a clock change comes from the zone data, for any day a test may run on."""

from __future__ import annotations

from datetime import date, time
from zoneinfo import ZoneInfo

import pytest

from tests.account_clock import nearest_day_without

_HALF_PAST_TWO = time(2, 30)


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2026, 3, 8), date(2026, 3, 8)),
        (date(2026, 9, 9), date(2026, 3, 8)),
        (date(2026, 9, 11), date(2027, 3, 14)),
        (date(2027, 3, 4), date(2027, 3, 14)),
        (date(2028, 2, 29), date(2028, 3, 12)),
        (date(2028, 12, 31), date(2029, 3, 11)),
    ],
)
def test_the_nearest_change_to_summer_time_is_found_from_any_day(
    today: date, expected: date
) -> None:
    """Before and after a change, at the middle of the year and in a leap year."""
    zone = ZoneInfo("America/Los_Angeles")
    assert nearest_day_without(_HALF_PAST_TWO, zone, today) == expected


def test_a_zone_that_never_skips_the_time_is_refused() -> None:
    """A test never continues with a day on which nothing special happens."""
    with pytest.raises(LookupError, match="UTC skips 02:30:00 on no day"):
        nearest_day_without(_HALF_PAST_TWO, ZoneInfo("UTC"), date(2026, 12, 27))
