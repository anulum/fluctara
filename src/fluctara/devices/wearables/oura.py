# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Oura
"""Oura Ring BLE adapter — reads HR via standard Heart Rate Service."""

from __future__ import annotations

from typing import Any

from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.oauth import OAuthClient
from fluctara.devices.provider_endpoints import PROVIDER_ENDPOINTS
from fluctara.devices.wearables.base import WearableAdapter


class OuraAdapter(WearableAdapter):
    def __init__(self, device_info: DeviceInfo) -> None:
        super().__init__(device_info)

    def _on_notification(self, _sender: Any, data: bytes) -> None:
        """Deliver every R-R interval the packet carries."""
        self.deliver_hr_notification(data)


class OuraCloudClient(OAuthClient):
    AUTH_URL = PROVIDER_ENDPOINTS["oura"].authorize_url
    TOKEN_URL = PROVIDER_ENDPOINTS["oura"].token_url
    API_BASE = PROVIDER_ENDPOINTS["oura"].api_base
    ENV_PREFIX = "OURA"

    async def get_readiness(self, start_date: str, end_date: str) -> dict[str, Any]:
        return await self.api_get(f"daily_readiness?start_date={start_date}&end_date={end_date}")

    async def get_sleep(self, start_date: str, end_date: str) -> dict[str, Any]:
        return await self.api_get(f"daily_sleep?start_date={start_date}&end_date={end_date}")

    async def get_heart_rate(self, start_datetime: str, end_datetime: str) -> dict[str, Any]:
        return await self.api_get(
            f"heartrate?start_datetime={start_datetime}&end_datetime={end_datetime}"
        )
