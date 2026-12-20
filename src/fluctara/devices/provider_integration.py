# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Provider integration refusal
"""Refuse provider operations that have no real integration instead of inventing results.

A compatibility route may keep an explicitly simulated connection for client testing, but
it must never exchange an OAuth code it cannot exchange, accept credentials it cannot use,
or return generated values as a provider's data. Such operations raise
:class:`ProviderIntegrationUnavailable`, which the application answers with HTTP 501.
"""

from __future__ import annotations

from typing import Any

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType

PROVIDER_INTEGRATION_STATUS = "not_integrated"


def catalogue_requirement(device_type: DeviceType) -> str:
    """Return every path requirement the device catalogue records for ``device_type``."""
    return " ".join(path.requirement for path in DEVICE_CATALOG[device_type].paths)


class ProviderIntegrationUnavailable(RuntimeError):
    """A provider operation needs an integration that does not exist."""

    def __init__(self, provider: str, operation: str, requirement: str) -> None:
        """Record the provider, the refused operation and what it needs.

        Parameters
        ----------
        provider : str
            Provider or device family, for example ``garmin`` or ``dexcom``.
        operation : str
            What the caller asked for, in plain words.
        requirement : str
            What the operator would need before the operation can be real.
        """
        super().__init__(f"{operation} is not integrated for {provider}. {requirement}")
        self.provider = provider
        self.operation = operation
        self.requirement = requirement

    def payload(self) -> dict[str, Any]:
        """Return the public response body; it names no credential or user value."""
        return {
            "detail": str(self),
            "provider": self.provider,
            "integration": PROVIDER_INTEGRATION_STATUS,
            "requirement": self.requirement,
        }


def device_unavailable(device_type: DeviceType, operation: str) -> ProviderIntegrationUnavailable:
    """Build the refusal for an operation on a catalogued device that nothing can reach."""
    return ProviderIntegrationUnavailable(
        device_type.value, operation, catalogue_requirement(device_type)
    )
