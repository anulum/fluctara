# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device refusal
"""The refusal every device path raises when it cannot reach the device.

It lives here, away from the orchestrator, so an adapter can refuse without importing the
orchestrator that imports the adapter.
"""

from __future__ import annotations

from fluctara.devices.catalog import DeviceInfo

DEVICE_CONNECT_UNAVAILABLE = "The device could not be connected right now. Please try again later."
"""Caller text when a connection fails for a reason only the operator can fix (logged)."""

STREAM_LOST_TRANSPORT_ERROR = "transport_error"
"""Loss reason: the device transport raised while streaming (unplug, radio drop, released board)."""

STREAM_LOST_STALLED = "stalled"
"""Loss reason: a regular-rate stream delivered no sample within its stall bound."""


class DeviceNotIntegratedError(RuntimeError):
    """The device has no adapter this server process can use to reach it."""

    def __init__(self, info: DeviceInfo) -> None:
        """Name the device and every path's requirement without claiming a connection."""
        requirements = " ".join(path.requirement for path in info.paths)
        super().__init__(
            f"{info.display_name} cannot be connected by this server "
            f"({info.integration.value}). {requirements}".strip()
        )
        self.info = info
