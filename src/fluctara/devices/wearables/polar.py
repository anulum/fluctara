# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Polar H10 / Verity Sense — BLE HR + AccessLink cloud API."""

from __future__ import annotations

from typing import Any

from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.oauth import OAuthClient
from fluctara.devices.wearables.base import WearableAdapter


class PolarAdapter(WearableAdapter):
    """BLE heart rate from Polar H10/Verity via standard HR Service."""

    def __init__(self, device_info: DeviceInfo) -> None:
        super().__init__(device_info)

    def _on_notification(self, _sender: Any, data: bytes) -> None:
        if self._callback is None:
            return
        parsed = self.parse_hr_notification(data)
        payload = {"hr_bpm": parsed["hr_bpm"]}
        for rr in parsed["rr_intervals_ms"]:
            payload["hr_rr_ms"] = rr
        self._callback(payload)


class PolarCloudClient(OAuthClient):
    """Polar AccessLink API for historical HR/HRV/sleep/activity data."""

    AUTH_URL = "https://flow.polar.com/oauth2/authorization"
    TOKEN_URL = "https://polarremote.com/v2/oauth2/token"
    API_BASE = "https://www.polaraccesslink.com/v3"
    ENV_PREFIX = "POLAR"

    async def get_daily_activity(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/users/daily-activity/{date_str}")

    async def get_sleep(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/users/sleep/{date_str}")

    async def get_heart_rate(self, date_str: str) -> dict[str, Any]:
        return await self.api_get(f"/users/continuous-heart-rate/{date_str}")
