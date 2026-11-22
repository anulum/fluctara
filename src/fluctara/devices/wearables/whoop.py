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
from fluctara.devices.provider_endpoints import PROVIDER_ENDPOINTS
from fluctara.devices.wearables.base import WearableAdapter


class WHOOPAdapter(WearableAdapter):
    """WHOOP band over the standard Bluetooth Heart Rate Service."""

    def __init__(self, device_info: DeviceInfo) -> None:
        """Prepare the adapter for ``device_info``."""
        super().__init__(device_info)

    def _on_notification(self, _sender: Any, data: bytes) -> None:
        """Deliver every R-R interval the packet carries."""
        self.deliver_hr_notification(data)


class WhoopCloudClient(OAuthClient):
    """WHOOP data API, version 2; version 1 is retired and its webhooks removed."""

    AUTH_URL = PROVIDER_ENDPOINTS["whoop"].authorize_url
    TOKEN_URL = PROVIDER_ENDPOINTS["whoop"].token_url
    API_BASE = PROVIDER_ENDPOINTS["whoop"].api_base
    ENV_PREFIX = "WHOOP"

    async def get_recovery(self) -> dict[str, Any]:
        """Read the user's recovery records."""
        return await self.api_get("recovery")

    async def get_cycle(self) -> dict[str, Any]:
        """Read the user's physiological cycles."""
        return await self.api_get("cycle")

    async def get_sleep(self) -> dict[str, Any]:
        """Read the user's sleep activities."""
        return await self.api_get("activity/sleep")

    async def get_workout(self) -> dict[str, Any]:
        """Read the user's workouts."""
        return await self.api_get("activity/workout")
