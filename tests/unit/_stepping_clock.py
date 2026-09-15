# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stepping clock for time-dependent store tests
"""A ``datetime`` replacement whose ``now`` advances by a fixed step on every call.

Patch it over a module's ``datetime`` name so readings recorded one after another carry
known, evenly spaced times (for example one reading per day).
"""

from __future__ import annotations

import itertools
from datetime import datetime, timedelta, tzinfo


def stepping_datetime(start: datetime, step: timedelta) -> type[datetime]:
    """Return a ``datetime`` subclass whose ``now`` gives ``start``, ``start + step``, … in turn."""
    calls = itertools.count()

    class _SteppingDatetime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> _SteppingDatetime:
            moment = start + step * next(calls)
            return cls.fromtimestamp(moment.timestamp(), tz)

    return _SteppingDatetime
