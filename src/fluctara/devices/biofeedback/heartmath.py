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
    """Heart rate over the standard Bluetooth service, tagged with a coherence value.

    ``COHERENCE_CHAR`` is never subscribed and nothing sets the coherence, so every payload
    carries 0.0 for it; the catalogue records the device as not integrated.
    """

    COHERENCE_CHAR = "2d2f0001-0000-1000-8000-00805f9b34fb"

    def __init__(self, device_info: DeviceInfo) -> None:
        """Prepare the adapter for ``device_info`` with a coherence of 0.0."""
        super().__init__(device_info)
        self._coherence: float = 0.0

    @property
    def coherence(self) -> float:
        """The coherence value added to each payload (0.0: never measured, see the class)."""
        return self._coherence

    def _on_notification(self, _sender: Any, data: bytes) -> None:
        """Deliver every R-R interval the packet carries."""
        self.deliver_hr_notification(data, coherence=self._coherence)
