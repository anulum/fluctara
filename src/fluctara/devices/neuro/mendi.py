# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Mendi fNIRS headband adapter — BLE HbO/HbR streaming."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from fluctara.devices.catalog import DeviceInfo


class MendiAdapter:
    """Streams fNIRS (oxygenated/deoxygenated haemoglobin) via BLE."""

    FNIRS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"

    def __init__(self, device_info: DeviceInfo):
        self._info = device_info
        self._connected = False
        self._stop_event = threading.Event()
        self._callback: Callable[[dict[str, Any]], None] | None = None

    @property
    def is_connected(self) -> bool:
        return self._connected

    def connect(self, mac_address: str | None = None) -> None:
        self._connected = True

    def disconnect(self) -> None:
        self._stop_event.set()
        self._connected = False

    def start_stream(self, callback: Callable[[dict[str, Any]], None]) -> None:
        self._callback = callback

    def stop_stream(self) -> None:
        self._stop_event.set()
        self._callback = None
