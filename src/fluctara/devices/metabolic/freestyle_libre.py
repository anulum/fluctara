# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Abbott FreeStyle Libre
"""Glucose from a Libre sensor needs a route Abbott offers, and Abbott offers none.

This client used to sign in to ``api.libreview.io/llu/*``, the endpoints of Abbott's
LibreLinkUp application. Abbott publishes no developer API for them, and the LibreLinkUp
licence forbids reverse engineering the application — which is the only way those addresses,
and the login they expect, became public knowledge. Calling them would also mean holding a
person's LibreView email and password, which this service should never ask for.

Every operation refuses and names what a real integration would need. The refusal is the
honest state until Abbott offers an interface or the data arrives another way, such as a
caller submitting readings they exported themselves.
"""

from __future__ import annotations

from typing import Any, NoReturn

from fluctara.devices.provider_endpoints import PROVIDER_ENDPOINTS
from fluctara.devices.provider_integration import ProviderIntegrationUnavailable

#: What we recorded about Abbott's (absent) published interface.
ENDPOINTS = PROVIDER_ENDPOINTS["freestyle_libre"]


class LibreLinkClient:
    """Refuses every LibreLinkUp operation; no published interface exists to call."""

    @property
    def is_authenticated(self) -> bool:
        """Report no authentication; this client holds no credential and asks for none."""
        return False

    def _refuse(self, operation: str) -> NoReturn:
        """Raise the refusal that names this operation and why it cannot be served."""
        raise ProviderIntegrationUnavailable("freestyle_libre", operation, ENDPOINTS.requirement)

    async def login(self) -> bool:
        """Refuse to sign in; this service asks for no LibreView credentials."""
        self._refuse("Signing in to LibreLinkUp")

    async def get_connections(self) -> dict[str, Any]:
        """Refuse to list connections."""
        self._refuse("Listing LibreLinkUp connections")

    async def get_glucose_graph(self, patient_id: str = "") -> dict[str, Any]:
        """Refuse a glucose reading."""
        del patient_id
        self._refuse("Reading FreeStyle Libre glucose")
