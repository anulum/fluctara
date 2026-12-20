# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings
"""Withings Health Mate API adapter — weight, BP, sleep, SpO2."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import quote, urlencode

from fluctara.devices.oauth import OAuthClient
from fluctara.devices.provider_endpoints import PROVIDER_ENDPOINTS


def _require_int(name: str, value: object) -> int:
    """Validate that ``value`` is a plain integer (refusing booleans and non-integers)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    return value


def _format_ymd(name: str, value: object) -> str:
    """Normalise an integer Unix timestamp, date/datetime, or ``YYYY-MM-DD`` string to ISO day."""
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a YYYY-MM-DD date, date/datetime, or integer timestamp")
    if isinstance(value, datetime):
        day = value.astimezone(UTC).date() if value.tzinfo is not None else value.date()
        return day.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, int):
        try:
            return datetime.fromtimestamp(value, tz=UTC).date().isoformat()
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError(f"{name} timestamp is out of supported date range") from exc
    if isinstance(value, str) and len(value) == 10:
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            parsed = None
        if parsed is not None and parsed.isoformat() == value:
            return value
    raise ValueError(f"{name} must be a valid YYYY-MM-DD date, date/datetime, or integer timestamp")


class WithingsClient(OAuthClient):
    """Withings API client; credentials from ``WITHINGS_*``. No route uses it yet."""

    AUTH_URL = PROVIDER_ENDPOINTS["withings"].authorize_url
    TOKEN_URL = PROVIDER_ENDPOINTS["withings"].token_url
    API_BASE = PROVIDER_ENDPOINTS["withings"].api_base
    ENV_PREFIX = "WITHINGS"

    async def get_measure(self, start_ts: int, end_ts: int, meas_type: int = 1) -> dict[str, Any]:
        """Read measures of ``meas_type`` (1 = weight) between two integer Unix times in seconds.

        Parameters
        ----------
        start_ts : int
            Inclusive start Unix timestamp in seconds (plain ``int`` only).
        end_ts : int
            Inclusive end Unix timestamp in seconds (plain ``int`` only), not earlier than
            ``start_ts``.
        meas_type : int
            Withings measure-type identifier (``1`` = weight; plain ``int`` only).
            Defaults to ``1``.

        Returns
        -------
        dict[str, Any]
            Decoded JSON response from ``/measure``.

        Raises
        ------
        ValueError
            If any argument is a boolean or non-integer (such as a float, string, or ``None``),
            or if ``start_ts > end_ts``.
        """
        start = _require_int("start_ts", start_ts)
        end = _require_int("end_ts", end_ts)
        mtype = _require_int("meas_type", meas_type)
        if start > end:
            raise ValueError("start_ts must not be after end_ts")
        query = urlencode(
            {"action": "getmeas", "startdate": start, "enddate": end, "meastype": mtype},
            quote_via=quote,
        )
        return await self.api_get(f"/measure?{query}")

    async def get_sleep(
        self, start_ts: int | date | str, end_ts: int | date | str
    ) -> dict[str, Any]:
        """Request sleep summaries using Withings ``YYYY-MM-DD`` date parameters.

        Parameters
        ----------
        start_ts : int | date | str
            Inclusive start day as an integer UTC Unix timestamp in seconds, a ``date`` or
            ``datetime`` (timezone-aware values are converted to UTC; naive ``datetime`` values
            keep their own calendar day), or a strict ``YYYY-MM-DD`` string. Floats, booleans,
            and ``None`` are refused.
        end_ts : int | date | str
            Inclusive end day in any of the same forms, not earlier than ``start_ts``.

        Returns
        -------
        dict[str, Any]
            Decoded JSON response from ``/v2/sleep``.

        Raises
        ------
        ValueError
            If either value is unsupported (including floats, booleans, or ``None``), invalid,
            out of date range, or ``start_ts > end_ts``.
        """
        start_ymd = _format_ymd("start_ts", start_ts)
        end_ymd = _format_ymd("end_ts", end_ts)
        if start_ymd > end_ymd:
            raise ValueError("start_ts must not be after end_ts")
        query = urlencode(
            {"action": "getsummary", "startdateymd": start_ymd, "enddateymd": end_ymd},
            quote_via=quote,
        )
        return await self.api_get(f"/v2/sleep?{query}")
