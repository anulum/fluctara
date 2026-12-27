# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local normaliser sessions
"""Keep callback ownership independent of the vendor's payload format."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fluctara.devices.catalog import DeviceInfo


class NormaliserSession:
    """Manage the lifetime of a local session and its single stream subscription."""

    def __init__(self, device_info: DeviceInfo) -> None:
        """Prepare a closed normaliser for ``device_info`` with no subscriber."""
        self._info = device_info
        self._session_open = False
        self._callback: Callable[[dict[str, Any]], None] | None = None

    @property
    def session_open(self) -> bool:
        """Report local readiness, independently of any physical device link."""
        return self._session_open

    def open_session(self) -> None:
        """Mark the normaliser ready without restoring a previous subscriber."""
        self._session_open = True

    def close_session(self) -> None:
        """End the session and release its subscription, even on a repeated close."""
        self.stop_stream()
        self._session_open = False

    def start_stream(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Register the receiver for subsequent payloads, replacing any previous one."""
        self._callback = callback

    def stop_stream(self) -> None:
        """Release the subscriber without ending the session."""
        self._callback = None
