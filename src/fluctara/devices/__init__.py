# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Init
"""Device catalogue, capability discovery and the connection orchestrator."""

from fluctara.devices.capability import (
    CapabilityConflictError,
    CapabilityDiscoveryService,
    CapabilityNotFoundError,
    CapabilityUnavailableError,
)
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
from fluctara.devices.orchestrator import DeviceOrchestrator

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
