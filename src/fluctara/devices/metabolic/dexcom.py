# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Dexcom
"""Dexcom CGM Share API adapter — continuous glucose readings."""

from __future__ import annotations

from typing import Any

from fluctara.devices.oauth import OAuthClient
from fluctara.devices.provider_endpoints import PROVIDER_ENDPOINTS


class DexcomClient(OAuthClient):
    """Dexcom API client for the signed-in user; the dates go into the query as given."""

    AUTH_URL = PROVIDER_ENDPOINTS["dexcom"].authorize_url
    TOKEN_URL = PROVIDER_ENDPOINTS["dexcom"].token_url
    API_BASE = PROVIDER_ENDPOINTS["dexcom"].api_base
    ENV_PREFIX = "DEXCOM"

    async def get_egvs(self, start: str, end: str) -> dict[str, Any]:
        """Estimated glucose values."""
        return await self.api_get(f"/users/self/egvs?startDate={start}&endDate={end}")

    async def get_events(self, start: str, end: str) -> dict[str, Any]:
        """Read the user's logged events from ``start`` to ``end``."""
        return await self.api_get(f"/users/self/events?startDate={start}&endDate={end}")

    async def get_devices(self) -> dict[str, Any]:
        """Read the user's Dexcom devices."""
        return await self.api_get("/users/self/devices")
