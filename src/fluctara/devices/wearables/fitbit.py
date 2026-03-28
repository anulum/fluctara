# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Fitbit Web API adapter — activity, sleep, HR, HRV, SpO2."""

from __future__ import annotations

from typing import Any

from fluctara.devices.oauth import OAuthClient

SCOPES = "activity heartrate sleep profile weight oxygen_saturation respiratory_rate temperature"


class FitbitClient(OAuthClient):
    AUTH_URL = "https://www.fitbit.com/oauth2/authorize"
    TOKEN_URL = "https://api.fitbit.com/oauth2/token"
    API_BASE = "https://api.fitbit.com"
    ENV_PREFIX = "FITBIT"

    def auth_url(self, redirect_uri: str, state: str = "") -> str:
        return self.get_auth_url(redirect_uri, SCOPES, state)

    async def get_activity(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/1/user/-/activities/date/{date_str}.json")

    async def get_sleep(self, start: str, end: str) -> dict[str, Any]:
        return await self.api_get(f"/1.2/user/-/sleep/date/{start}/{end}.json")

    async def get_heart_rate(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/1/user/-/activities/heart/date/{date_str}/1d/1min.json")

    async def get_hrv(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/1/user/-/hrv/date/{date_str}.json")

    async def get_spo2(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/1/user/-/spo2/date/{date_str}.json")
