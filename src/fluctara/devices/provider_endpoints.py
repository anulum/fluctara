# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Provider API endpoints, as their publishers document them
"""What each wearable provider publishes, checked at the publisher's own documentation.

A cloud client is only as honest as its address. Three of ours pointed at endpoints the
provider never published — the private URLs their mobile or web applications use — which is
the same mistake as the Samsung cloud calls already removed: it works until the vendor changes
it, it is outside any agreement we could point to, and for one of them the vendor's licence
forbids the means by which such an address becomes known.

This module records, for every provider we address or intend to: the documented endpoints,
what the provider requires before an application may use them, and where that was read. It is
the reference the connector work builds on, and the reason a client refuses rather than
guessing.

Checked 2026-09-16 at the sources named in each entry. Fitbit updated 2026-12-24.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ProviderAccess(StrEnum):
    """What stands between an application and a provider's data."""

    DEVELOPER_CREDENTIALS = "developer_credentials"
    """A public developer programme: register an application and receive credentials."""

    PARTNER_APPROVAL = "partner_approval"
    """A reviewed partnership, granted to an organisation rather than a person."""

    RETIRED = "retired"
    """The provider has shut down this interface, including previously granted access."""

    NO_PUBLIC_API = "no_public_api"
    """The provider publishes no API; only its own applications reach the data."""


@dataclass(frozen=True)
class ProviderEndpoints:
    """One provider's documented endpoints and what using them requires.

    Attributes
    ----------
    provider : str
        Identifier used in our own routes and catalogue.
    display_name : str
        The provider's own name for the product.
    access : ProviderAccess
        What stands between an application and the data.
    authorize_url : str
        Documented authorization endpoint, empty when the provider publishes none.
    token_url : str
        Documented token endpoint, empty when the provider publishes none.
    api_base : str
        Documented base URL of the data API, empty when the provider publishes none.
    requirement : str
        What an operator would have to obtain or do before this provider can be used.
    source : str
        Where the entry was read.
    """

    provider: str
    display_name: str
    access: ProviderAccess
    authorize_url: str
    token_url: str
    api_base: str
    requirement: str
    source: str


_ENTRIES: tuple[ProviderEndpoints, ...] = (
    ProviderEndpoints(
        provider="oura",
        display_name="Oura",
        access=ProviderAccess.DEVELOPER_CREDENTIALS,
        authorize_url="https://cloud.ouraring.com/oauth/authorize",
        token_url="https://api.ouraring.com/oauth/token",
        api_base="https://api.ouraring.com/v2/usercollection/",
        requirement=(
            "Register an application in the Oura developer portal for a client id and secret. "
            "Personal access tokens were retired in December 2025, so OAuth 2.0 is the only route."
        ),
        source=(
            "developer.ouraring.com — OAuth2 authorization code grant; cloud.ouraring.com/v2/docs"
        ),
    ),
    ProviderEndpoints(
        provider="whoop",
        display_name="WHOOP",
        access=ProviderAccess.DEVELOPER_CREDENTIALS,
        authorize_url="https://api.prod.whoop.com/oauth/oauth2/auth",
        token_url="https://api.prod.whoop.com/oauth/oauth2/token",
        api_base="https://api.prod.whoop.com/developer/v2/",
        requirement=(
            "Register an application in the WHOOP developer portal. Version 1 of the data API is "
            "retired and its webhooks removed; version 2 is the documented one."
        ),
        source="developer.whoop.com — OAuth 2.0 page and the v2 API reference",
    ),
    ProviderEndpoints(
        provider="google_health",
        display_name="Google Health",
        access=ProviderAccess.DEVELOPER_CREDENTIALS,
        authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        api_base="https://health.googleapis.com/v4/",
        requirement="Register an OAuth web client, verify restricted scopes and obtain consent.",
        source="https://developers.google.com/health/migration",
    ),
    ProviderEndpoints(
        provider="fitbit",
        display_name="Fitbit Web API",
        access=ProviderAccess.RETIRED,
        authorize_url="",
        token_url="",
        api_base="",
        requirement=(
            "Google closed the Fitbit Web API and Fitbit OAuth on 2026-11-02. "
            "The Google Health API requires a new sign-in with Google OAuth. "
            "Use the separate Google Health tracker connector."
        ),
        source="https://developers.google.com/health/about",
    ),
    ProviderEndpoints(
        provider="polar",
        display_name="Polar AccessLink",
        access=ProviderAccess.DEVELOPER_CREDENTIALS,
        authorize_url="https://flow.polar.com/oauth2/authorization",
        token_url="https://polarremote.com/v2/oauth2/token",
        api_base="https://www.polaraccesslink.com/v3",
        requirement="Register an application in Polar Flow for AccessLink credentials.",
        source="polar.com/accesslink-api — authentication",
    ),
    ProviderEndpoints(
        provider="withings",
        display_name="Withings",
        access=ProviderAccess.DEVELOPER_CREDENTIALS,
        authorize_url="https://account.withings.com/oauth2_user/authorize2",
        token_url="https://wbsapi.withings.net/v2/oauth2",
        api_base="https://wbsapi.withings.net",
        requirement=(
            "Register an application with Withings. Two documented departures from plain "
            "OAuth 2.0: "
            "the scope parameter is comma-separated, and the token request carries an action field "
            "(requesttoken or requestrefreshtoken) beside the grant type."
        ),
        source="developer.withings.com — OAuth authorization URL and the oauth2 web service",
    ),
    ProviderEndpoints(
        provider="dexcom",
        display_name="Dexcom",
        access=ProviderAccess.DEVELOPER_CREDENTIALS,
        authorize_url="https://api.dexcom.com/v2/oauth2/login",
        token_url="https://api.dexcom.com/v2/oauth2/token",
        api_base="https://api.dexcom.com/v3",
        requirement="Register an application in the Dexcom developer portal; sandbox first.",
        source="developer.dexcom.com — authentication and the v3 endpoints",
    ),
    ProviderEndpoints(
        provider="garmin",
        display_name="Garmin Connect",
        access=ProviderAccess.PARTNER_APPROVAL,
        authorize_url="",
        token_url="",
        api_base="https://healthapi.garmin.com/wellness-api/rest",
        requirement=(
            "The Garmin Connect Developer Program admits organisations, not individuals, and the "
            "Health API is push-based: Garmin posts to registered callback URLs when a device "
            "syncs. Until that programme admits us there is no address we may call, and the "
            "private connect.garmin.com web endpoints this client used are not published."
        ),
        source="developer.garmin.com/gc-developer-program/health-api",
    ),
    ProviderEndpoints(
        provider="eightsleep",
        display_name="Eight Sleep Pod",
        access=ProviderAccess.NO_PUBLIC_API,
        authorize_url="",
        token_url="",
        api_base="",
        requirement=(
            "Eight Sleep publishes no API. Every integration that exists reaches the private "
            "endpoints of the mobile application, learned by inspecting it. We do not."
        ),
        source="Eight Sleep publishes no developer documentation (checked 2026-09-16)",
    ),
    ProviderEndpoints(
        provider="freestyle_libre",
        display_name="Abbott FreeStyle Libre (LibreLinkUp)",
        access=ProviderAccess.NO_PUBLIC_API,
        authorize_url="",
        token_url="",
        api_base="",
        requirement=(
            "Abbott publishes no developer API for LibreView, and the LibreLinkUp licence forbids "
            "reverse engineering the application, which is how the community endpoints became "
            "known. Glucose from a Libre sensor reaches us only by a route Abbott offers."
        ),
        source="LibreLinkUp end-user licence agreement; no Abbott developer documentation",
    ),
)

#: Every provider entry, by identifier.
PROVIDER_ENDPOINTS: dict[str, ProviderEndpoints] = {e.provider: e for e in _ENTRIES}

#: Providers whose data no published API reaches.
UNPUBLISHED = frozenset(
    entry.provider for entry in _ENTRIES if entry.access is ProviderAccess.NO_PUBLIC_API
)


def endpoints(provider: str) -> ProviderEndpoints | None:
    """Return what we recorded for ``provider``, or ``None`` when we recorded nothing."""
    return PROVIDER_ENDPOINTS.get(provider)


def requirement(provider: str) -> str:
    """Return what this provider requires before it can be used, or a plain unknown."""
    entry = PROVIDER_ENDPOINTS.get(provider)
    if entry is None:
        return f"No endpoints are recorded for {provider}."
    return entry.requirement
