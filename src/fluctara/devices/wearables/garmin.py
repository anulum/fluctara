# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Garmin Connect
"""Garmin Connect: what the Health API requires, and a refusal until we have it.

This client used to call ``connect.garmin.com/modern/proxy`` — the endpoints the Garmin
Connect website uses for itself, which Garmin does not publish and does not owe anyone
stability on. Garmin's published route is the Health API of the Connect Developer Program,
which admits organisations rather than individuals, authenticates with OAuth 2.0 and PKCE, and
**pushes**: Garmin posts to callback URLs an approved partner registers, rather than answering
polls. Neither the credentials nor the callbacks exist here, so every operation refuses and
names what it would need.

The documented base URL is kept in :mod:`fluctara.devices.provider_endpoints` so the
application the owner approved has somewhere to start.
"""

from __future__ import annotations

from typing import Any, NoReturn

from fluctara.devices.catalog import DeviceType
from fluctara.devices.provider_endpoints import PROVIDER_ENDPOINTS
from fluctara.devices.provider_integration import ProviderIntegrationUnavailable

#: What Garmin publishes, and what an approved partner would address.
ENDPOINTS = PROVIDER_ENDPOINTS["garmin"]


class GarminClient:
    """Refuses every Garmin operation and names the programme that would allow it."""

    API_BASE = ENDPOINTS.api_base
    ENV_PREFIX = "GARMIN"

    @property
    def is_authenticated(self) -> bool:
        """Report no authentication; no credential for this programme exists here."""
        return False

    def _refuse(self, operation: str) -> NoReturn:
        """Raise the refusal that names this operation and what Garmin requires."""
        raise ProviderIntegrationUnavailable("garmin", operation, ENDPOINTS.requirement)

    def get_auth_url(self, redirect_uri: str, scopes: str, state: str = "") -> NoReturn:
        """Refuse to build an authorization URL; the programme issues no credential to us."""
        del redirect_uri, scopes, state
        self._refuse("Starting Garmin sign-in")

    async def exchange_code(self, code: str, redirect_uri: str) -> NoReturn:
        """Refuse to exchange a code; there is no registered application to exchange it for."""
        del code, redirect_uri
        self._refuse("Exchanging a Garmin authorization code")

    async def get_stress(self, date_str: str) -> dict[str, Any]:
        """Refuse a stress reading."""
        del date_str
        self._refuse("Reading Garmin stress")

    async def get_body_battery(self, date_str: str) -> dict[str, Any]:
        """Refuse a Body Battery reading."""
        del date_str
        self._refuse("Reading Garmin Body Battery")

    async def get_sleep(self, date_str: str) -> dict[str, Any]:
        """Refuse a sleep reading."""
        del date_str
        self._refuse("Reading Garmin sleep")

    async def get_activity(self, date_str: str) -> dict[str, Any]:
        """Refuse an activity summary."""
        del date_str
        self._refuse("Reading Garmin activity")

    async def get_heart_rate(self, date_str: str) -> dict[str, Any]:
        """Refuse a heart-rate reading."""
        del date_str
        self._refuse("Reading Garmin heart rate")


def device_type() -> DeviceType:
    """Return the catalogue device type this client would serve."""
    return DeviceType.GARMIN
