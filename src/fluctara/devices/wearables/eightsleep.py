# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Eight Sleep Pod
"""Eight Sleep publishes no API, so this client refuses rather than calling a private one.

The addresses this client used — ``auth-api.8slp.net`` and ``client-api.8slp.net`` — are the
ones the Eight Sleep mobile application calls. They are not documented, not offered to anyone,
and known only because people inspected the application. Every operation refuses and says so;
if Eight Sleep opens an interface, this is where it goes.
"""

from __future__ import annotations

from typing import Any, NoReturn

from fluctara.devices.provider_endpoints import PROVIDER_ENDPOINTS
from fluctara.devices.provider_integration import ProviderIntegrationUnavailable

#: What we recorded about Eight Sleep's (absent) published interface.
ENDPOINTS = PROVIDER_ENDPOINTS["eightsleep"]


class EightSleepClient:
    """Refuses every Eight Sleep operation; no published interface exists to call."""

    ENV_PREFIX = "EIGHTSLEEP"

    @property
    def is_authenticated(self) -> bool:
        """Report no authentication; there is nothing to authenticate against."""
        return False

    def _refuse(self, operation: str) -> NoReturn:
        """Raise the refusal that names this operation and why it cannot be served."""
        raise ProviderIntegrationUnavailable("eightsleep", operation, ENDPOINTS.requirement)

    async def get_user_device(self) -> dict[str, Any]:
        """Refuse to list the account's Pod."""
        self._refuse("Listing an Eight Sleep Pod")

    async def get_sleep_fitness(self, date_str: str) -> dict[str, Any]:
        """Refuse a sleep-fitness reading."""
        del date_str
        self._refuse("Reading Eight Sleep sleep fitness")

    async def get_intervals(self, date_str: str) -> dict[str, Any]:
        """Refuse an interval reading."""
        del date_str
        self._refuse("Reading Eight Sleep intervals")
