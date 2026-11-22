# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Apple Watch
"""Apple Watch adapter — HealthKit data via companion app relay.

Apple HealthKit has no direct cloud API; data arrives through a companion
iOS app that relays readings over the local network or a cloud bridge.
This adapter receives that relayed data.
"""

from __future__ import annotations

from typing import Any

from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.wearables.base import WearableAdapter


class AppleWatchAdapter(WearableAdapter):
    """Receives HR / HRV / activity data relayed from HealthKit."""

    def __init__(self, device_info: DeviceInfo):
        """Prepare the adapter for ``device_info``."""
        super().__init__(device_info)

    def ingest(self, payload: dict[str, Any]) -> None:
        """Called by the companion-app relay with HealthKit samples."""
        if self._callback is None:
            return
        hr = payload.get("hr_bpm")
        rr = payload.get("hr_rr_ms")
        out: dict[str, Any] = {}
        if hr is not None:
            out["hr_bpm"] = hr
        if rr is not None:
            out["hr_rr_ms"] = rr
        if out:
            self._callback(out)
