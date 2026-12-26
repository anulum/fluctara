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

LOCAL_HARDWARE_RUNTIME_REQUIRED = (
    "Local hardware device adapters are disabled on the hosted production service. "
    "Run Fluctara on a user-local runtime to attach physical sensors."
)
"""Caller text when a local hardware transport is requested on the hosted production service."""

BIOMETRIC_CHOICE_REQUIRED_MESSAGE = (
    "Biometric sensor ingestion requires an explicit biometric privacy choice (PUR-BIOMETRIC)."
)
"""Caller text when biometric device channels arrive without an active ``PUR-BIOMETRIC`` grant."""

STREAM_LOST_TRANSPORT_ERROR = "transport_error"
"""Loss reason: the device transport raised while streaming (unplug, radio drop, released board)."""

STREAM_LOST_STALLED = "stalled"
"""Loss reason: a regular-rate stream delivered no sample within its stall bound."""


class LocalHardwareRuntimeRequiredError(RuntimeError):
    """A user-local hardware transport was requested under the hosted production profile."""

    def __init__(self) -> None:
        """Initialise with the caller-safe production-profile refusal message."""
        super().__init__(LOCAL_HARDWARE_RUNTIME_REQUIRED)


class BiometricChoiceRequiredError(PermissionError):
    """Biometric device channels were submitted without an active ``PUR-BIOMETRIC`` grant."""

    def __init__(self) -> None:
        """Initialise with the caller-safe biometric privacy-choice refusal message."""
        super().__init__(BIOMETRIC_CHOICE_REQUIRED_MESSAGE)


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


class DeviceHasNoStreamError(DeviceNotIntegratedError):
    """The board declares no row the adapter can stream, so it is never opened.

    Opening it would only deliver an empty stream. It is a :class:`DeviceNotIntegratedError`,
    so every surface that refuses an unreachable device refuses this one the same way.
    """

    def __init__(self, info: DeviceInfo) -> None:
        """Name the device and say why it stays closed."""
        RuntimeError.__init__(
            self,
            f"{info.display_name} declares no row this adapter can stream, so it was not opened.",
        )
        self.info = info


class BrainFlowVersionUnauditedError(DeviceHasNoStreamError):
    """The installed BrainFlow release could not be matched to this board's unit audit.

    A driver can change its scaling between releases, so units proved for one release say
    nothing about another: no row of the board streams and it is never opened.
    """

    #: Machine-readable reason, the same for every board this refuses.
    reason = "brainflow_version_unaudited"

    def __init__(self, info: DeviceInfo, installed: str | None, audited: str) -> None:
        """Name the device, the audited release and the installed version when known."""
        found = (
            f"BrainFlow {installed} is installed"
            if installed
            else "the installed BrainFlow version is unknown"
        )
        RuntimeError.__init__(
            self,
            f"{info.display_name} was not opened: its units were audited against BrainFlow "
            f"{audited}, and {found}.",
        )
        self.info = info
        self.installed = installed
        self.audited = audited
