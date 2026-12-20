# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Apollo Neuro
"""Apollo Neuro haptic wearable — the mode catalogue, and a refusal in place of delivery.

The Apollo Neuro takes vibration patterns over Bluetooth and publishes no protocol for them,
so the catalogue records it as ``not_integrated`` and nothing in this server can make the band
vibrate. The adapter keeps the modes the band offers, because the product refers to them by
name, and refuses every operation that would claim a connection or a delivered pattern. The
``/api/v1/apollo`` routes refuse in the same words.
"""

from __future__ import annotations

from typing import Any

from fluctara.devices.catalog import DeviceInfo, DeviceType
from fluctara.devices.provider_integration import device_unavailable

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
    """The Apollo Neuro mode catalogue; every operation on the band itself is refused."""

    def __init__(self, device_info: DeviceInfo):
        """Hold the catalogue entry an implementation would use once a protocol exists."""
        self._info = device_info

    @property
    def is_connected(self) -> bool:
        """Report no connection; nothing here can open one."""
        return False

    def connect(self) -> None:
        """Refuse a connection and name what one would need.

        Raises
        ------
        device_unavailable
            The device factory reports an unavailable Apollo connection.

        Notes
        -----
        ``ProviderIntegrationUnavailable`` — Always: the band publishes no protocol this
        server can speak.
        """
        raise device_unavailable(DeviceType.APOLLO_NEURO, "Connecting an Apollo Neuro wearable")

    def disconnect(self) -> None:
        """Do nothing; no connection can exist to close."""

    def modes(self) -> dict[str, str]:
        """Return the modes the band offers, by identifier and label."""
        return dict(APOLLO_MODES)

    def start_mode(self, mode: str, intensity: int = 50) -> dict[str, Any]:
        """Refuse to deliver a vibration mode; an unknown mode is refused as unknown first.

        Parameters
        ----------
        mode : str
            Operating mode that selects the signal pattern.
        intensity : int
            Requested strength for the selected device mode.

        Returns
        -------
        dict[str, Any]
            Device response to the requested mode and intensity.

        Raises
        ------
        ValueError
            If ``mode`` is not one the band offers.
        device_unavailable
            The device factory reports that the requested mode cannot be delivered.

        Notes
        -----
        ``ProviderIntegrationUnavailable`` — Otherwise: nothing here can make the band
        vibrate.
        """
        if mode not in APOLLO_MODES:
            raise ValueError(f"Unknown mode: {mode}. Valid: {list(APOLLO_MODES)}")
        del intensity
        raise device_unavailable(DeviceType.APOLLO_NEURO, "Delivering an Apollo Neuro vibe")

    def stop_mode(self) -> None:
        """Do nothing; no mode can be running."""
