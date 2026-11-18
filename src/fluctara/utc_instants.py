# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offset-aware instants normalised to UTC for contract validators
"""Offset-aware instants normalised to UTC, refused as field errors when they cannot be.

Pydantic turns only ``ValueError`` and ``AssertionError`` raised by a validator into
a field error. ``datetime.astimezone`` raises ``OverflowError`` when the UTC instant
lies outside the range of ``datetime`` (``9999-12-31T23:59:59-14:00`` or
``0001-01-01T00:00:00+01:00``), so a validator that normalised such a caller
timestamp let the overflow escape request parsing and the route answered 500.
Validators that accept caller timestamps normalise through :func:`utc_instant`
instead. The module imports nothing from the package, so any contract can use it
without an import cycle.
"""

from __future__ import annotations

from datetime import UTC, datetime

#: Field error for an offset instant whose UTC equivalent ``datetime`` cannot hold.
OUT_OF_RANGE_MESSAGE = "timestamp is outside the representable UTC range"


def utc_instant(value: datetime, naive_message: str) -> datetime:
    """Return ``value`` converted to UTC, refusing what has no UTC form.

    A value without a UTC offset raises ``ValueError(naive_message)``, so each
    contract keeps its own wording for that case. A value whose UTC instant falls
    outside the range of ``datetime`` raises ``ValueError(OUT_OF_RANGE_MESSAGE)``
    chained to the original ``OverflowError``.
    """

    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(naive_message)
    try:
        return value.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError(OUT_OF_RANGE_MESSAGE) from exc


__all__ = ["OUT_OF_RANGE_MESSAGE", "utc_instant"]
