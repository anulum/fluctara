# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar
"""Polar H10 / Verity Sense — BLE HR, PMD codec parity, and AccessLink cloud API."""

from __future__ import annotations

from typing import Any

from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.oauth import OAuthClient
from fluctara.devices.provider_endpoints import PROVIDER_ENDPOINTS
from fluctara.devices.wearables.base import WearableAdapter
from fluctara.devices.wearables.polar_pmd import (
    POLAR_ECG_SAMPLE_RATE_HZ,
    POLAR_EDR_SAMPLE_RATE_HZ,
    POLAR_PMD_CONTROL_POINT_UUID,
    POLAR_PMD_DATA_UUID,
    POLAR_PMD_SERVICE_UUID,
    POLAR_PMD_TYPE_ACC,
    POLAR_PMD_TYPE_ECG,
    POLAR_PMD_TYPE_PPG,
    POLAR_PMD_TYPE_PPI,
    POLAR_PPI_MAX_PLAUSIBLE_MS,
    POLAR_PPI_MIN_PLAUSIBLE_MS,
    POLAR_VERITY_ACC_SAMPLE_RATE_HZ,
    POLAR_VERITY_PPG_SAMPLE_RATE_HZ,
    ParsedPolarAccFrame,
    ParsedPolarEcgFrame,
    ParsedPolarPmdFrame,
    ParsedPolarPpgFrame,
    ParsedPolarPpiFrame,
    PolarPmdControlResponse,
    PolarPpiSample,
    build_polar_start_acc_command,
    build_polar_start_ecg_command,
    build_polar_start_ppg_command,
    build_polar_start_ppi_command,
    build_polar_stop_command,
    decode_signed_int24_le,
    parse_polar_pmd_control_response,
    parse_polar_pmd_frame,
)
from fluctara.devices.wearables.polar_pmd_frames import (
    PolarEdrExtractor,
    polar_acc_to_signal_frame,
    polar_ecg_to_signal_frame,
    polar_edr_to_signal_frame,
    polar_frame_to_signal_frame,
    polar_ppg_to_signal_frame,
    polar_ppi_to_signal_frame,
)

__all__ = [
    "POLAR_ECG_SAMPLE_RATE_HZ",
    "POLAR_EDR_SAMPLE_RATE_HZ",
    "POLAR_PMD_CONTROL_POINT_UUID",
    "POLAR_PMD_DATA_UUID",
    "POLAR_PMD_SERVICE_UUID",
    "POLAR_PMD_TYPE_ACC",
    "POLAR_PMD_TYPE_ECG",
    "POLAR_PMD_TYPE_PPG",
    "POLAR_PMD_TYPE_PPI",
    "POLAR_PPI_MAX_PLAUSIBLE_MS",
    "POLAR_PPI_MIN_PLAUSIBLE_MS",
    "POLAR_VERITY_ACC_SAMPLE_RATE_HZ",
    "POLAR_VERITY_PPG_SAMPLE_RATE_HZ",
    "ParsedPolarAccFrame",
    "ParsedPolarEcgFrame",
    "ParsedPolarPmdFrame",
    "ParsedPolarPpgFrame",
    "ParsedPolarPpiFrame",
    "PolarAdapter",
    "PolarCloudClient",
    "PolarEdrExtractor",
    "PolarPmdControlResponse",
    "PolarPpiSample",
    "build_polar_start_acc_command",
    "build_polar_start_ecg_command",
    "build_polar_start_ppg_command",
    "build_polar_start_ppi_command",
    "build_polar_stop_command",
    "decode_signed_int24_le",
    "parse_polar_pmd_control_response",
    "parse_polar_pmd_frame",
    "polar_acc_to_signal_frame",
    "polar_ecg_to_signal_frame",
    "polar_edr_to_signal_frame",
    "polar_frame_to_signal_frame",
    "polar_ppg_to_signal_frame",
    "polar_ppi_to_signal_frame",
]


class PolarAdapter(WearableAdapter):
    """BLE heart rate from Polar H10/Verity via standard HR Service."""

    def __init__(self, device_info: DeviceInfo) -> None:
        """Prepare the adapter for ``device_info``."""
        super().__init__(device_info)

    def _on_notification(self, _sender: Any, data: bytes) -> None:
        """Deliver every R-R interval the packet carries."""
        self.deliver_hr_notification(data)


class PolarCloudClient(OAuthClient):
    """Polar AccessLink API for historical HR/HRV/sleep/activity data."""

    AUTH_URL = PROVIDER_ENDPOINTS["polar"].authorize_url
    TOKEN_URL = PROVIDER_ENDPOINTS["polar"].token_url
    API_BASE = PROVIDER_ENDPOINTS["polar"].api_base
    ENV_PREFIX = "POLAR"

    async def get_daily_activity(self, date_str: str) -> dict[str, Any]:
        """Read the daily activity of the date ``date_str``."""
        return await self.api_get(f"/users/daily-activity/{date_str}")

    async def get_sleep(self, date_str: str) -> dict[str, Any]:
        """Read the night's sleep of the date ``date_str``."""
        return await self.api_get(f"/users/sleep/{date_str}")

    async def get_heart_rate(self, date_str: str) -> dict[str, Any]:
        """Read the continuous heart rate of the date ``date_str``."""
        return await self.api_get(f"/users/continuous-heart-rate/{date_str}")
