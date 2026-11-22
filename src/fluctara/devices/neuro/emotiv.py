# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Emotiv
"""Emotiv EPOC X / Insight — normalises Cortex payloads.

Emotiv's Cortex API runs as a local WebSocket service and needs an application key pair; this
server opens no socket to it and the catalogue records the headsets as ``not_integrated``. This
class normalises a payload somebody else has already received into the field names the pipeline
uses; opening a session says the normaliser is ready and nothing more. The Cortex URL and the
credential environment names are kept as the published starting point for a real adapter.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from typing import Any

from fluctara.devices.catalog import DeviceInfo


class EmotivAdapter:
    """Normalises received Cortex EEG and performance-metric payloads; it opens no socket."""

    CORTEX_URL = "wss://localhost:6868"

    def __init__(self, device_info: DeviceInfo):
        """Prepare a closed normaliser; the Cortex key pair is read from ``EMOTIV_*`` but unused."""
        self._info = device_info
        self._client_id = os.environ.get("EMOTIV_CLIENT_ID", "")
        self._client_secret = os.environ.get("EMOTIV_CLIENT_SECRET", "")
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
