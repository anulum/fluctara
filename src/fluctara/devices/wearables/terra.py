# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Terra unified API adapter — single interface for 50+ wearable brands.

Terra (tryterra.co) aggregates data from Garmin, Fitbit, Oura, Whoop,
Apple Health, Samsung, Polar, Withings, Dexcom, etc. behind one REST API.
When available, this is the preferred integration path.
"""

from __future__ import annotations

import os
from typing import Any


class TerraClient:
    API_BASE = "https://api.tryterra.co/v2"

    def __init__(self) -> None:
        self._api_key = os.environ.get("TERRA_API_KEY", "")
        self._dev_id = os.environ.get("TERRA_DEV_ID", "")

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key and self._dev_id)

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self._api_key,
            "dev-id": self._dev_id,
            "Content-Type": "application/json",
        }

    async def generate_widget_session(self, reference_id: str) -> dict[str, Any]:
        try:
            import aiohttp  # type: ignore[import-not-found]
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
            return await resp.json()  # type: ignore[no-any-return]

    async def get_activity(self, user_id: str, start: str, end: str) -> dict[str, Any]:
        return await self._get(f"/activity?user_id={user_id}&start_date={start}&end_date={end}")

    async def get_sleep(self, user_id: str, start: str, end: str) -> dict[str, Any]:
        return await self._get(f"/sleep?user_id={user_id}&start_date={start}&end_date={end}")

    async def get_body(self, user_id: str, start: str, end: str) -> dict[str, Any]:
        return await self._get(f"/body?user_id={user_id}&start_date={start}&end_date={end}")

    async def get_daily(self, user_id: str, start: str, end: str) -> dict[str, Any]:
        return await self._get(f"/daily?user_id={user_id}&start_date={start}&end_date={end}")

    async def _get(self, endpoint: str) -> dict[str, Any]:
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
            return await resp.json()  # type: ignore[no-any-return]
