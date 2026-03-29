# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Samsung
"""Samsung Health Platform API adapter."""

from __future__ import annotations

from typing import Any

from fluctara.devices.oauth import OAuthClient


class SamsungHealthClient(OAuthClient):
    AUTH_URL = "https://account.samsung.com/accounts/v1/STGCCNT/signInGate"
    TOKEN_URL = "https://account.samsung.com/accounts/v1/STGCCNT/token"
    API_BASE = "https://data.samsunghealth.com/api"
    ENV_PREFIX = "SAMSUNG_HEALTH"

    async def get_steps(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/v1/steps/{date_str}")

    async def get_sleep(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/v1/sleep/{date_str}")

    async def get_heart_rate(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/v1/heart-rate/{date_str}")
