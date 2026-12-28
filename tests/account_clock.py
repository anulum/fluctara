# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test account clocks
"""Exercise account preferences with the running clock and real user store."""

import os
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, date, datetime, timedelta
from datetime import time as wall_time
from uuid import uuid4
from zoneinfo import ZoneInfo

from fluctara.platform.user_store_provider import get_user_store


def create_clock_account() -> str:
    """Create a distinct account in the configured test store."""
    return get_user_store().create_user(f"{uuid4().hex}@example.test", "Clock", "secret123").id


def set_local_hour(owner: str, utc_hour: int, target: int) -> None:
    """Choose a fixed offset for the sample hour. IANA Etc/GMT signs are reversed."""
    offset = (target - utc_hour + 12) % 24 - 12
    get_user_store().update_preferences(owner, {"time_zone": f"Etc/GMT{-offset:+d}"})


def zone_at_noon(utc_hour: int) -> str:
    """Choose a zone far from midnight during a write and a later read of today's data."""
    # Etc/GMT names reverse the sign of the offset from UTC.
    return f"Etc/GMT{utc_hour - 12:+d}"


def server_zone_on_another_day(now: datetime) -> AbstractContextManager[None]:
    """Run the process in a zone whose calendar day differs from the UTC day at ``now``."""
    return server_zone(f"FAR{-far_offset(now):+d}")


def far_offset(now: datetime) -> int:
    """Return an offset from UTC in hours at which the calendar shows another day."""
    return 14 if now.hour >= 10 else -12


@contextmanager
def server_zone(zone: str) -> Iterator[None]:
    """Run the process in a zone given in the POSIX form, whose signs are reversed."""
    previous = os.environ.get("TZ")
    os.environ["TZ"] = zone
    time.tzset()
    try:
        yield
    finally:
        if previous is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = previous
        time.tzset()


def nearest_day_without(wall: wall_time, zone: ZoneInfo, near: date) -> date:
    """Return the day nearest to ``near`` on which clocks in ``zone`` skip the time ``wall``.

    A test of the spring change needs a real one. A date written into the test leaves the
    period that a route accepts after a year, so the day comes from the zone data instead.

    Raises
    ------
    LookupError
        When the clocks of ``zone`` skip ``wall`` on no day within a year of ``near``.
    """
    for distance in range(366):
        for day in (near + timedelta(days=distance), near - timedelta(days=distance)):
            named = datetime.combine(day, wall, zone)
            if named.astimezone(UTC).astimezone(zone).time() != wall:
                return day
    raise LookupError(f"{zone.key} skips {wall} on no day within a year of {near}")
