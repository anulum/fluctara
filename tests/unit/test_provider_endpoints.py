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
    """Legacy Fitbit and the live catalogue must agree on the successor and closure."""
    from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType, IntegrationStatus

    entry = PROVIDER_ENDPOINTS["fitbit"]
    assert not (entry.authorize_url or entry.token_url or entry.api_base)
    assert entry.source == "https://developers.google.com/health/about"
    (path,) = DEVICE_CATALOG[DeviceType.FITBIT].paths
    assert path.status == IntegrationStatus.NOT_INTEGRATED
    assert path.requirement == entry.requirement
    assert "2026-11-02" in path.requirement
    assert "Google Health API" in path.requirement
