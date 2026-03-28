# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Eight Sleep Pod API adapter — bed temperature, sleep stages, HR."""

from __future__ import annotations

from typing import Any

from fluctara.devices.oauth import OAuthClient


class EightSleepClient(OAuthClient):
    AUTH_URL = "https://auth-api.8slp.net/v1/tokens"
    TOKEN_URL = "https://auth-api.8slp.net/v1/tokens"
    API_BASE = "https://client-api.8slp.net/v1"
    ENV_PREFIX = "EIGHTSLEEP"

    async def get_user_device(self) -> dict[str, Any]:
        return await self.api_get("/users/me/devices")

    async def get_sleep_fitness(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/users/me/sleepFitness/{date_str}")

    async def get_intervals(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/users/me/intervals/{date_str}")
