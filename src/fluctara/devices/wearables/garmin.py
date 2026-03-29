# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Garmin
"""Garmin Connect API adapter — stress, Body Battery, sleep, activity."""

from __future__ import annotations

from typing import Any

from fluctara.devices.oauth import OAuthClient


class GarminClient(OAuthClient):
    AUTH_URL = "https://connect.garmin.com/oauth2/authorize"
    TOKEN_URL = "https://connect.garmin.com/oauth2/token"
    API_BASE = "https://connect.garmin.com/modern/proxy"
    ENV_PREFIX = "GARMIN"

    async def get_stress(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/userstats-service/stats/stress/daily/{date_str}")

    async def get_body_battery(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/userstats-service/stats/body-battery/daily/{date_str}")

    async def get_sleep(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/wellness-service/wellness/dailySleep/{date_str}")

    async def get_activity(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/usersummary-service/usersummary/daily/{date_str}")

    async def get_heart_rate(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/wellness-service/wellness/dailyHeartRate/{date_str}")
