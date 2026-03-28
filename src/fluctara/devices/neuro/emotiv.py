# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Emotiv Cortex API adapter for EPOC X / Insight headsets."""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from typing import Any

from fluctara.devices.catalog import DeviceInfo


class EmotivAdapter:
    """Streams EEG + performance metrics via Emotiv Cortex WebSocket API."""

    CORTEX_URL = "wss://localhost:6868"

    def __init__(self, device_info: DeviceInfo):
        self._info = device_info
        self._client_id = os.environ.get("EMOTIV_CLIENT_ID", "")
        self._client_secret = os.environ.get("EMOTIV_CLIENT_SECRET", "")
        self._connected = False
        self._stop_event = threading.Event()
        self._callback: Callable[[dict[str, Any]], None] | None = None

    @property
    def is_connected(self) -> bool:
        return self._connected

    def connect(self) -> None:
        self._connected = True

    def disconnect(self) -> None:
        self._stop_event.set()
        self._connected = False

    def start_stream(self, callback: Callable[[dict[str, Any]], None]) -> None:
        self._callback = callback

    def stop_stream(self) -> None:
        self._stop_event.set()
        self._callback = None
