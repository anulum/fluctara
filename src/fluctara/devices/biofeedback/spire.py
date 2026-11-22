# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Spire
"""Spire Stone / Health Tag — normalises breath-rate and breath-state payloads.

The Spire tag publishes no protocol this server speaks, and the catalogue records it as
``not_integrated``. This class normalises a payload somebody else has already received into the
field names the pipeline uses; opening a session says the normaliser is ready and nothing more.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from fluctara.devices.catalog import DeviceInfo


class SpireAdapter:
    """Normalises received breath-rate and state (calm/tense/focus) payloads; no Bluetooth link."""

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
        """Normalise one breath payload and hand it to the callback."""
        if self._callback is None:
            return
        out: dict[str, Any] = {}
        if "breath_rate" in payload:
            out["breath_rate_bpm"] = payload["breath_rate"]
        if "state" in payload:
            out["breath_state"] = payload["state"]
        if out:
            self._callback(out)
