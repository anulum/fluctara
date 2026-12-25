# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Init
"""Device catalogue, capability discovery and the connection orchestrator."""

from typing import TYPE_CHECKING, Any

from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceCategory,
    DeviceInfo,
    DevicePath,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.errors import DeviceNotIntegratedError

if TYPE_CHECKING:
    from fluctara.devices.capability import (
        CapabilityConflictError,
        CapabilityDiscoveryService,
        CapabilityNotFoundError,
        CapabilityUnavailableError,
    )
    from fluctara.devices.orchestrator import DeviceOrchestrator


def __getattr__(name: str) -> Any:
    """Load SQL-backed discovery and hardware adapters only when requested."""
    if name == "DeviceOrchestrator":
        from fluctara.devices.orchestrator import DeviceOrchestrator

        value = DeviceOrchestrator
    elif name in __all__ and name.startswith("Capability"):
        from fluctara.devices import capability

        value = getattr(capability, name)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """Include the public discovery and orchestrator names before first use."""
    return sorted(set(globals()).union(__all__))


__all__ = [
    "DEVICE_CATALOG",
    "CapabilityConflictError",
    "CapabilityDiscoveryService",
    "CapabilityNotFoundError",
    "CapabilityUnavailableError",
    "DeviceCategory",
    "DeviceInfo",
    "DeviceNotIntegratedError",
    "DevicePath",
    "DeviceTransport",
    "IntegrationStatus",
    "DeviceOrchestrator",
    "DeviceType",
]
