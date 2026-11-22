# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fitbit
"""Fitbit Web API adapter — activity, sleep, HR, HRV, SpO2."""

from __future__ import annotations

from typing import Any

from fluctara.devices.oauth import OAuthClient
from fluctara.devices.provider_endpoints import PROVIDER_ENDPOINTS

SCOPES = "activity heartrate sleep profile weight oxygen_saturation respiratory_rate temperature"


class FitbitClient(OAuthClient):
    """Fitbit Web API client for the signed-in user (``-``); credentials from ``FITBIT_*``."""

    AUTH_URL = PROVIDER_ENDPOINTS["fitbit"].authorize_url
    TOKEN_URL = PROVIDER_ENDPOINTS["fitbit"].token_url
    API_BASE = PROVIDER_ENDPOINTS["fitbit"].api_base
    ENV_PREFIX = "FITBIT"

    def auth_url(self, redirect_uri: str, state: str = "") -> str:
        """Return the Fitbit authorization URL with this client's scopes."""
        return self.get_auth_url(redirect_uri, SCOPES, state)

    async def get_activity(self, date_str: str) -> dict[str, Any]:
        """Read the activity summary of the date ``date_str``."""
        return await self.api_get(f"/1/user/-/activities/date/{date_str}.json")

    async def get_sleep(self, start: str, end: str) -> dict[str, Any]:
        """Read the sleep logs from ``start`` to ``end``."""
        return await self.api_get(f"/1.2/user/-/sleep/date/{start}/{end}.json")

    async def get_heart_rate(self, date_str: str) -> dict[str, Any]:
        """Read the day's heart rate at one-minute resolution."""
        return await self.api_get(f"/1/user/-/activities/heart/date/{date_str}/1d/1min.json")

    async def get_hrv(self, date_str: str) -> dict[str, Any]:
        """Read the day's HRV summary."""
        return await self.api_get(f"/1/user/-/hrv/date/{date_str}.json")

    async def get_spo2(self, date_str: str) -> dict[str, Any]:
        """Read the day's SpO2 summary."""
        return await self.api_get(f"/1/user/-/spo2/date/{date_str}.json")
