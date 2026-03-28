# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Huawei Health Kit API adapter."""

from __future__ import annotations

from typing import Any

from fluctara.devices.oauth import OAuthClient


class HuaweiHealthClient(OAuthClient):
    AUTH_URL = "https://oauth-login.cloud.huawei.com/oauth2/v3/authorize"
    TOKEN_URL = "https://oauth-login.cloud.huawei.com/oauth2/v3/token"
    API_BASE = "https://health-api.cloud.huawei.com/healthkit/v1"
    ENV_PREFIX = "HUAWEI_HEALTH"

    async def get_activity(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/activityRecord/{date_str}")

    async def get_sleep(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/sleepRecord/{date_str}")

    async def get_heart_rate(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/heartRate/{date_str}")
