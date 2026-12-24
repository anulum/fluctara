# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Terra
"""Terra unified API adapter — single interface for 50+ wearable brands.

Terra (tryterra.co) aggregates data from Garmin, Fitbit, Oura, Whoop,
Apple Health, Samsung, Polar, Withings, Dexcom, etc. behind one REST API.
When available, this is the preferred integration path.
"""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote, urlencode


class TerraClient:
    """Terra REST client keyed by ``TERRA_API_KEY`` and ``TERRA_DEV_ID``; no route uses it yet.

    All query parameters are percent-encoded with ``urllib.parse.urlencode``.
    """

    API_BASE = "https://api.tryterra.co/v2"

    def __init__(self) -> None:
        """Read the API key and developer id from the environment (empty when unset)."""
        self._api_key = os.environ.get("TERRA_API_KEY", "")
        self._dev_id = os.environ.get("TERRA_DEV_ID", "")

    @property
    def is_configured(self) -> bool:
        """Whether both the API key and the developer id are set."""
        return bool(self._api_key and self._dev_id)

    def _headers(self) -> dict[str, str]:
        """Prepare Terra API credentials and the JSON content type for a request."""
        return {
            "x-api-key": self._api_key,
            "dev-id": self._dev_id,
            "Content-Type": "application/json",
        }

    async def generate_widget_session(self, reference_id: str) -> dict[str, Any]:
        """Ask Terra for a connection widget session tagged with ``reference_id``.

        Raises ``RuntimeError`` without ``aiohttp``; an HTTP error status raises from ``aiohttp``.
        """
        try:
            import aiohttp
        except ImportError as exc:
            raise RuntimeError("aiohttp required") from exc

        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{self.API_BASE}/auth/generateWidgetSession",
                headers=self._headers(),
                json={"reference_id": reference_id},
            ) as resp,
        ):
            resp.raise_for_status()
            result: dict[str, Any] = await resp.json()
            return result

    async def _query(self, path: str, user_id: str, start: str, end: str) -> dict[str, Any]:
        """Encode the user ID and date range into a Terra query and fetch its result."""
        query = urlencode(
            {"user_id": user_id, "start_date": start, "end_date": end},
            quote_via=quote,
        )
        return await self._get(f"{path}?{query}")

    async def get_activity(self, user_id: str, start: str, end: str) -> dict[str, Any]:
        """Read a Terra user's activity from ``start`` to ``end``."""
        return await self._query("/activity", user_id, start, end)

    async def get_sleep(self, user_id: str, start: str, end: str) -> dict[str, Any]:
        """Read a Terra user's sleep from ``start`` to ``end``."""
        return await self._query("/sleep", user_id, start, end)

    async def get_body(self, user_id: str, start: str, end: str) -> dict[str, Any]:
        """Read a Terra user's body data from ``start`` to ``end``."""
        return await self._query("/body", user_id, start, end)

    async def get_daily(self, user_id: str, start: str, end: str) -> dict[str, Any]:
        """Read a Terra user's daily summaries from ``start`` to ``end``."""
        return await self._query("/daily", user_id, start, end)

    async def _get(self, endpoint: str) -> dict[str, Any]:
        """Issue an authenticated Terra GET request and decode the JSON response."""
        try:
            import aiohttp
        except ImportError as exc:
            raise RuntimeError("aiohttp required") from exc

        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{self.API_BASE}{endpoint}",
                headers=self._headers(),
            ) as resp,
        ):
            resp.raise_for_status()
            result: dict[str, Any] = await resp.json()
            return result
