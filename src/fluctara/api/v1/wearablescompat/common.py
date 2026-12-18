# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compatibility Route Helpers
"""Request parsing shared by more than one wearable provider's routes."""

from __future__ import annotations

from datetime import date

from fastapi import HTTPException


def _iso_date(value: str, field: str) -> date:
    """Parse a query date, refusing a malformed one with a fixed sentence.

    The parser's own message ("Invalid isoformat string: ...") is not returned; the
    refusal names the query field and the expected form instead.

    Parameters
    ----------
    value : str
        The query value.
    field : str
        The query parameter name the caller used.

    Returns
    -------
    datetime.date
        The parsed calendar day.

    Raises
    ------
    fastapi.HTTPException
        400 when ``value`` is not an ISO calendar date.
    """
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(
            status_code=400, detail=f"{field} must be an ISO date (YYYY-MM-DD)"
        ) from None
