# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Apollo Neuro haptic wearable adapter — vibration pattern delivery."""

from __future__ import annotations

import threading
from typing import Any

from fluctara.devices.catalog import DeviceInfo

APOLLO_MODES = {
    "energy": "Energy & Wake Up",
    "social": "Social & Open",
    "focus": "Clear & Focused",
    "recover": "Recover & Unwind",
    "relax": "Relax & Unwind",
    "sleep": "Fall Asleep",
    "meditation": "Meditation & Mindfulness",
}


class ApolloNeuroAdapter:
    """BLE haptic output device — sends vibration patterns, no sensor input."""

    def __init__(self, device_info: DeviceInfo):
        self._info = device_info
        self._connected = False
        self._stop_event = threading.Event()
        self._active_mode: str | None = None

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def active_mode(self) -> str | None:
        return self._active_mode

    def connect(self) -> None:
        self._connected = True

    def disconnect(self) -> None:
        self._stop_event.set()
        self._connected = False
        self._active_mode = None

    def start_mode(self, mode: str, intensity: int = 50) -> dict[str, Any]:
        if mode not in APOLLO_MODES:
            raise ValueError(f"Unknown mode: {mode}. Valid: {list(APOLLO_MODES)}")
        self._active_mode = mode
        return {"mode": mode, "intensity": intensity, "label": APOLLO_MODES[mode]}

    def stop_mode(self) -> None:
        self._active_mode = None
