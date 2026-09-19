# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Lief
"""Lief Smart Patch adapter — HRV biofeedback with haptic vibration."""

from __future__ import annotations

from typing import Any

from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.wearables.base import WearableAdapter


class LiefAdapter(WearableAdapter):
    """BLE HR + RR from Lief patch; can trigger haptic downregulation."""

    def __init__(self, device_info: DeviceInfo) -> None:
        super().__init__(device_info)

    def _on_notification(self, _sender: Any, data: bytes) -> None:
        """Deliver every R-R interval the packet carries."""
        self.deliver_hr_notification(data)
