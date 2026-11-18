# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — UTC Instant Normalisation Tests
"""Offset instants become UTC; naive and unrepresentable ones become ValueError."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from fluctara.utc_instants import OUT_OF_RANGE_MESSAGE, utc_instant

PLUS_ONE = timezone(timedelta(hours=1))
MINUS_FOURTEEN = timezone(timedelta(hours=-14))


def test_offset_instants_are_converted_to_utc() -> None:
    """A non-UTC offset is converted; a UTC instant comes back equal and in UTC."""

    converted = utc_instant(datetime(2026, 11, 18, 8, tzinfo=PLUS_ONE), "unused")
    assert converted == datetime(2026, 11, 18, 7, tzinfo=UTC)
    assert converted.tzinfo is UTC
    assert utc_instant(datetime(2026, 11, 18, tzinfo=UTC), "unused").tzinfo is UTC


def test_naive_instants_use_the_contract_message() -> None:
    """Each contract keeps its own wording for a missing offset."""

    with pytest.raises(ValueError, match="^compile_at must include a UTC offset$"):
        utc_instant(datetime(2026, 11, 18), "compile_at must include a UTC offset")


@pytest.mark.parametrize(
    "value",
    [
        datetime(9999, 12, 31, 23, 59, 59, tzinfo=MINUS_FOURTEEN),
        datetime(1, 1, 1, tzinfo=PLUS_ONE),
    ],
)
def test_unrepresentable_instants_are_value_errors(value: datetime) -> None:
    """The overflow becomes a ValueError chained to the original OverflowError."""

    with pytest.raises(ValueError, match=f"^{OUT_OF_RANGE_MESSAGE}$") as caught:
        utc_instant(value, "unused")
    assert isinstance(caught.value.__cause__, OverflowError)


def test_the_edges_of_the_utc_range_are_kept() -> None:
    """The first and last representable UTC instants pass unchanged."""

    latest = datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC)
    assert utc_instant(latest, "unused") == latest
    earliest = utc_instant(datetime(1, 1, 1, 1, tzinfo=PLUS_ONE), "unused")
    assert earliest == datetime(1, 1, 1, tzinfo=UTC)
