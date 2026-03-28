# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""HeartMath Inner Balance / emWave adapter — coherence + HRV."""

from __future__ import annotations

from typing import Any

from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.wearables.base import WearableAdapter


class HeartMathAdapter(WearableAdapter):
    """BLE heart-rate + coherence score via HeartMath protocol."""

    COHERENCE_CHAR = "2d2f0001-0000-1000-8000-00805f9b34fb"

    def __init__(self, device_info: DeviceInfo) -> None:
        super().__init__(device_info)
        self._coherence: float = 0.0

    @property
    def coherence(self) -> float:
        return self._coherence

    def _on_notification(self, _sender: Any, data: bytes) -> None:
        if self._callback is None:
            return
        parsed = self.parse_hr_notification(data)
        payload = {"hr_bpm": parsed["hr_bpm"], "coherence": self._coherence}
        for rr in parsed["rr_intervals_ms"]:
            payload["hr_rr_ms"] = rr
        self._callback(payload)
