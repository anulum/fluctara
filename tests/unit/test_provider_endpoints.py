# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Provider Endpoints Registry Tests
"""Lookup and requirement-message tests for documented device-provider endpoints."""

from __future__ import annotations

from fluctara.devices.provider_endpoints import (
    PROVIDER_ENDPOINTS,
    UNPUBLISHED,
    ProviderAccess,
    endpoints,
    requirement,
)


def test_provider_endpoints_lookup_and_requirements() -> None:
    """Known providers return recorded metadata and requirements; unknown names fail cleanly."""
    assert PROVIDER_ENDPOINTS
    assert "freestyle_libre" in UNPUBLISHED
    libre = endpoints("freestyle_libre")
    assert libre is not None
    assert libre.api_base == ""
    assert requirement("freestyle_libre") == libre.requirement
    assert endpoints("unlisted_vendor") is None
    assert requirement("unlisted_vendor") == "No endpoints are recorded for unlisted_vendor."


def test_retired_fitbit_has_no_callable_addresses() -> None:
    """The retired Fitbit API stays disabled even with a successor connector."""
    entry = PROVIDER_ENDPOINTS["fitbit"]
    assert entry.access == ProviderAccess.RETIRED
    assert not (entry.authorize_url or entry.token_url or entry.api_base)
    assert entry.source == "https://developers.google.com/health/about"
    assert "2026-11-02" in entry.requirement
    assert "Google Health API" in entry.requirement


def test_cloud_imports_require_provider_setup() -> None:
    """Imports expose the operator requirements for their actual OAuth provider."""
    from fluctara.devices.catalog import (
        DEVICE_CATALOG,
        DeviceTransport,
        DeviceType,
        IntegrationStatus,
    )

    for kind, provider in (
        (DeviceType.FITBIT, "google_health"),
        (DeviceType.OURA_RING, "oura"),
        (DeviceType.WHOOP_BAND, "whoop"),
        (DeviceType.WITHINGS, "withings"),
    ):
        assert provider in PROVIDER_ENDPOINTS
        device = DEVICE_CATALOG[kind]
        (path,) = device.paths
        assert path.transport == DeviceTransport.CLOUD_OAUTH
        assert path.status == IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
        assert requirement(provider) in path.requirement
        assert not device.server_connectable


def test_polar_saved_records_are_independent_of_the_live_sensor_path() -> None:
    """Retain browser measurements while directing cloud imports to Polar Flow."""
    from fluctara.devices.catalog import (
        DEVICE_CATALOG,
        DeviceTransport,
        DeviceType,
        IntegrationStatus,
    )

    for kind in (DeviceType.POLAR_H10, DeviceType.POLAR_VERITY):
        device = DEVICE_CATALOG[kind]
        live, saved = device.paths
        assert live.transport == DeviceTransport.WEB_BLUETOOTH
        assert saved.transport == DeviceTransport.CLOUD_OAUTH
        assert saved.status == live.status == IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
        assert requirement("polar") in saved.requirement
        assert "cannot drive live feedback" in saved.requirement
        assert not device.server_connectable
