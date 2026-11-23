# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Heartmath
"""HeartMath Inner Balance / emWave adapter — heart rate and R-R intervals; coherence unmeasured."""

from __future__ import annotations

from typing import Any

from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.wearables.base import WearableAdapter


class HeartMathAdapter(WearableAdapter):
    """Heart rate and R-R intervals over the standard Bluetooth service.

    ``COHERENCE_CHAR`` is not subscribed by this server because HeartMath's proprietary GATT
    profile has not been verified (the catalogue records the device as not integrated).
    Coherence is therefore ``None`` and omitted from heart-rate payloads rather than
    fabricating ``0.0``.
    """

    COHERENCE_CHAR = "2d2f0001-0000-1000-8000-00805f9b34fb"

    def __init__(self, device_info: DeviceInfo) -> None:
        """Prepare the adapter for ``device_info`` with unmeasured coherence (``None``)."""
        super().__init__(device_info)
        self._coherence: float | None = None

    @property
    def coherence(self) -> float | None:
        """Always ``None`` until ``COHERENCE_CHAR`` is subscribed and verified."""
        return self._coherence

    def _on_notification(self, _sender: Any, data: bytes) -> None:
        """Deliver every R-R interval the packet carries without unmeasured coherence."""
        self.deliver_hr_notification(data)
