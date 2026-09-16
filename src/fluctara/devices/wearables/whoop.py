# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Whoop
"""WHOOP Band BLE adapter — reads HR via standard Heart Rate Service."""

from __future__ import annotations

from typing import Any

from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.oauth import OAuthClient
from fluctara.devices.wearables.base import WearableAdapter


class WHOOPAdapter(WearableAdapter):
    def __init__(self, device_info: DeviceInfo) -> None:
        super().__init__(device_info)

    def _on_notification(self, _sender: Any, data: bytes) -> None:
        """Deliver every R-R interval the packet carries."""
        self.deliver_hr_notification(data)


class WhoopCloudClient(OAuthClient):
    AUTH_URL = "https://api.prod.whoop.com/oauth/oauth2/auth"
    TOKEN_URL = "https://api.prod.whoop.com/oauth/oauth2/token"
    API_BASE = "https://api.prod.whoop.com/developer/v1/"
    ENV_PREFIX = "WHOOP"

    async def get_recovery(self) -> dict[str, Any]:
        return await self.api_get("recovery")

    async def get_cycle(self) -> dict[str, Any]:
        return await self.api_get("cycle")

    async def get_sleep(self) -> dict[str, Any]:
        return await self.api_get("activity/sleep")

    async def get_workout(self) -> dict[str, Any]:
        return await self.api_get("activity/workout")
