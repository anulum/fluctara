# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Dexcom CGM Share API adapter — continuous glucose readings."""

from __future__ import annotations

from typing import Any

from fluctara.devices.oauth import OAuthClient


class DexcomClient(OAuthClient):
    AUTH_URL = "https://api.dexcom.com/v2/oauth2/login"
    TOKEN_URL = "https://api.dexcom.com/v2/oauth2/token"
    API_BASE = "https://api.dexcom.com/v3"
    ENV_PREFIX = "DEXCOM"

    async def get_egvs(self, start: str, end: str) -> dict[str, Any]:
        """Estimated glucose values."""
        return await self.api_get(f"/users/self/egvs?startDate={start}&endDate={end}")

    async def get_events(self, start: str, end: str) -> dict[str, Any]:
        return await self.api_get(f"/users/self/events?startDate={start}&endDate={end}")

    async def get_devices(self) -> dict[str, Any]:
        return await self.api_get("/users/self/devices")
