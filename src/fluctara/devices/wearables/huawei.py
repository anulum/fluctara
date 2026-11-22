# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Huawei
"""Huawei Health Kit API adapter."""

from __future__ import annotations

from typing import Any

from fluctara.devices.oauth import OAuthClient


class HuaweiHealthClient(OAuthClient):
    """Huawei Health Kit client; credentials from ``HUAWEI_HEALTH_*``."""

    AUTH_URL = "https://oauth-login.cloud.huawei.com/oauth2/v3/authorize"
    TOKEN_URL = "https://oauth-login.cloud.huawei.com/oauth2/v3/token"
    API_BASE = "https://health-api.cloud.huawei.com/healthkit/v1"
    ENV_PREFIX = "HUAWEI_HEALTH"

    async def get_activity(self, date_str: str) -> dict[str, Any]:
        """Read the activity records of the date ``date_str``."""
        return await self.api_get(f"/activityRecord/{date_str}")

    async def get_sleep(self, date_str: str) -> dict[str, Any]:
        """Read the sleep records of the date ``date_str``."""
        return await self.api_get(f"/sleepRecord/{date_str}")

    async def get_heart_rate(self, date_str: str) -> dict[str, Any]:
        """Read the heart rate of the date ``date_str``."""
        return await self.api_get(f"/heartRate/{date_str}")
