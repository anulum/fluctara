# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fitbit
"""Compatibility entry points for the Fitbit Web API closed on 2026-11-02.

See https://developers.google.com/health/about. The replacement requires
fresh Google OAuth consent. No Fitbit credential is read or forwarded.
"""

from __future__ import annotations

from typing import Never

from fluctara.devices.oauth import OAuthClient, OAuthCredentials
from fluctara.devices.provider_endpoints import requirement
from fluctara.devices.provider_integration import ProviderIntegrationUnavailable

#: Fitbit no longer offers scopes for new or existing grants.
SCOPES = ""


def _refuse(operation: str) -> Never:
    """Raise the refusal that names this operation and why it cannot be served."""
    raise ProviderIntegrationUnavailable("fitbit", operation, requirement("fitbit"))


class FitbitClient(OAuthClient):
    """Explain the shutdown to callers of the former Fitbit cloud client."""

    AUTH_URL = ""
    TOKEN_URL = ""
    API_BASE = ""
    ENV_PREFIX = "FITBIT"

    def __init__(self) -> None:
        """Keep the legacy credential container without reading environment secrets."""
        self.credentials = OAuthCredentials()

    async def _refresh(self) -> Never:
        """Reject a legacy refresh token even when a caller supplied one."""
        _refuse("Token refresh")

    @property
    def is_authenticated(self) -> bool:
        """Report that Fitbit OAuth grants can no longer authenticate."""
        return False

    def auth_url(self, redirect_uri: str, state: str = "") -> Never:
        """Refuse the old sign-in flow before constructing a redirect."""
        _refuse("Authorisation")

    def get_auth_url(self, redirect_uri: str, scopes: str, state: str = "") -> Never:
        """Refuse the former generic authorisation helper."""
        _refuse("Authorisation")

    async def exchange_code(self, code: str, redirect_uri: str) -> Never:
        """Reject a legacy callback without transmitting its code."""
        _refuse("Code exchange")

    async def api_get(self, endpoint: str) -> Never:
        """Reject any path on the retired service before resolving a host."""
        _refuse("Data access")

    async def get_activity(self, date_str: str) -> Never:
        """Refuse the retired activity summary request."""
        _refuse("Activity import")

    async def get_sleep(self, start: str, end: str) -> Never:
        """Refuse the retired sleep log request."""
        _refuse("Sleep import")

    async def get_heart_rate(self, date_str: str) -> Never:
        """Refuse the retired intraday heart rate request."""
        _refuse("Heart rate import")

    async def get_hrv(self, date_str: str) -> Never:
        """Refuse the retired heart rate variability request."""
        _refuse("Heart rate variability import")

    async def get_spo2(self, date_str: str) -> Never:
        """Refuse the retired oxygen saturation request."""
        _refuse("Oxygen saturation import")
