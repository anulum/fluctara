# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Emotibit
"""EmotiBit multimodal biosensor — normalises EDA, PPG, temperature and accelerometer payloads.

The EmotiBit publishes its data over LSL or WiFi OSC, and this server speaks neither: the catalogue
records it as ``not_integrated``. What this class does is normalise a payload somebody else has
already received into the field names the pipeline uses. Opening a session here therefore says
only that the normaliser is ready; it opens no link to a band. The compatibility surface uses it
for its explicitly simulated EmotiBit.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from fluctara.devices.catalog import DeviceInfo


class EmotiBitAdapter:
    """Normalises received EmotiBit payloads; this server speaks neither LSL nor OSC to the band."""

    def __init__(self, device_info: DeviceInfo):
        """Prepare a closed normaliser for ``device_info`` with no callback."""
        self._info = device_info
        self._session_open = False
        self._stop_event = threading.Event()
        self._callback: Callable[[dict[str, Any]], None] | None = None

    @property
    def session_open(self) -> bool:
        """Report whether a normalising session is open. No device link is implied."""
        return self._session_open

    def open_session(self) -> None:
        """Mark the normaliser ready for payloads. This opens no link to a device."""
        self._session_open = True

    def close_session(self) -> None:
        """Stop normalising and forget the callback."""
        self._stop_event.set()
        self._session_open = False

    def start_stream(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Send every normalised payload to ``callback``."""
        self._callback = callback

    def stop_stream(self) -> None:
        """Stop sending payloads and forget the callback."""
        self._stop_event.set()
        self._callback = None

    def ingest(self, payload: dict[str, Any]) -> None:
        """Process incoming EmotiBit OSC data into normalised format."""
        if self._callback is None:
            return
        out: dict[str, Any] = {}
        if "eda" in payload:
            out["eda_us"] = payload["eda"]
        if "ppg_ir" in payload:
            out["ppg_ir"] = payload["ppg_ir"]
        if "temp_c" in payload:
            out["skin_temp_c"] = payload["temp_c"]
        if "accel" in payload:
            out["accel_g"] = payload["accel"]
        if out:
            self._callback(out)
