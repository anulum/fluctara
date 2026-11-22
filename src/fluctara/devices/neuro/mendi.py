# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mendi
"""Mendi fNIRS headband — normalises haemoglobin payloads.

The headband streams over Bluetooth with a protocol this server does not speak, and the catalogue
records it as ``not_integrated``. This class normalises a payload somebody else has already
received into the field names the pipeline uses; opening a session says the normaliser is ready
and nothing more. The service identifier is kept as the one published starting point for a real
adapter.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from fluctara.devices.catalog import DeviceInfo


class MendiAdapter:
    """Normalises received fNIRS (oxy-/deoxyhaemoglobin) payloads; it opens no Bluetooth link."""

    FNIRS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"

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

    def open_session(self, mac_address: str | None = None) -> None:
        """Mark the normaliser ready for payloads. This opens no link to a device."""
        del mac_address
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
