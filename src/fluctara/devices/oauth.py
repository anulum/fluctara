# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Oauth
"""Shared OAuth2 client for cloud wearable APIs.

The authorization URL is built with proper percent-encoding. Interpolating a redirect URI, a
scope list or a state value straight into the query string produces a malformed request for
any value containing a reserved character, and a value carrying ``&`` would add parameters of
its own to the authorization request — including a second ``redirect_uri``, which some
authorization servers read as the last one given.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlencode


@dataclass
class OAuthCredentials:
    """One vendor's tokens and when the access token stops being valid."""

    access_token: str = ""
    refresh_token: str = ""
    expires_at: float = 0.0
    scopes: list[str] = field(default_factory=list)

    @property
    def is_expired(self) -> bool:
        """Report whether the access token has reached its expiry."""
        return time.time() >= self.expires_at


class OAuthClient:
    """Generic OAuth2 client for vendor APIs.

    Subclasses set AUTH_URL, TOKEN_URL, and env var prefix.
    Actual HTTP calls require aiohttp (optional dependency).
    """

    AUTH_URL: str = ""
    TOKEN_URL: str = ""
    API_BASE: str = ""
    ENV_PREFIX: str = ""

    def __init__(self) -> None:
        """Read this vendor's credentials from the environment; hold no tokens yet."""
        self._client_id = os.environ.get(f"{self.ENV_PREFIX}_CLIENT_ID", "")
        self._client_secret = os.environ.get(f"{self.ENV_PREFIX}_CLIENT_SECRET", "")
        self.credentials = OAuthCredentials()

    @property
    def is_authenticated(self) -> bool:
        """Report whether an unexpired access token is held."""
        return bool(self.credentials.access_token) and not self.credentials.is_expired

    def get_auth_url(self, redirect_uri: str, scopes: str, state: str = "") -> str:
        """Return the authorization URL for this vendor, with every value encoded.

        Parameters
        ----------
        redirect_uri : str
            Where the authorization server sends the caller back.
        scopes : str
            The vendor's scope string, space-separated as the specification writes it.
        state : str
            Opaque value echoed back to the redirect URI; omitted from the URL when empty.

        Returns
        -------
        str
            URL at which the user authorises the integration.
        """
        query: dict[str, str] = {
            "response_type": "code",
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "scope": scopes,
        }
        if state:
            query["state"] = state
        return f"{self.AUTH_URL}?{urlencode(query, quote_via=quote)}"

    async def exchange_code(self, code: str, redirect_uri: str) -> OAuthCredentials:
        """Exchange an authorization code for credentials and keep them.

        Parameters
        ----------
        code : str
            Authorisation code returned by the provider.
        redirect_uri : str
            Callback address used for the authorisation request.

        Returns
        -------
        OAuthCredentials
            Provider credentials obtained from the authorisation code.

        Raises
        ------
        RuntimeError
            If ``aiohttp`` is not installed.
        """
        try:
            import aiohttp
        except ImportError as exc:
            raise RuntimeError("aiohttp required for OAuth. pip install aiohttp") from exc

        async with (
            aiohttp.ClientSession() as session,
            session.post(
                self.TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                },
            ) as resp,
        ):
            resp.raise_for_status()
            data = await resp.json()
            self.credentials = OAuthCredentials(
                access_token=data["access_token"],
                refresh_token=data.get("refresh_token", ""),
                expires_at=time.time() + data.get("expires_in", 3600),
            )
            return self.credentials

    async def api_get(self, endpoint: str) -> dict[str, Any]:
        """Read ``endpoint`` under the vendor's API base, refreshing the token when it expired.

        Parameters
        ----------
        endpoint : str
            Provider resource path to retrieve.

        Returns
        -------
        dict[str, Any]
            Decoded provider response for the requested resource.

        Raises
        ------
        RuntimeError
            If ``aiohttp`` is not installed, or the token expired with no refresh token.
        """
        try:
            import aiohttp
        except ImportError as exc:
            raise RuntimeError("aiohttp required") from exc

        if self.credentials.is_expired:
            await self._refresh()

        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{self.API_BASE}{endpoint}",
                headers={"Authorization": f"Bearer {self.credentials.access_token}"},
            ) as resp,
        ):
            resp.raise_for_status()
            result: dict[str, Any] = await resp.json()
            return result

    async def _refresh(self) -> None:
        """Exchange the refresh token for a new access token.

        Raises
        ------
        RuntimeError
            If no refresh token is held, or ``aiohttp`` is not installed.
        """
        if not self.credentials.refresh_token:
            raise RuntimeError("No refresh token")

        try:
            import aiohttp
        except ImportError as exc:
            raise RuntimeError("aiohttp required") from exc

        async with (
            aiohttp.ClientSession() as session,
            session.post(
                self.TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": self.credentials.refresh_token,
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                },
            ) as resp,
        ):
            resp.raise_for_status()
            data = await resp.json()
            self.credentials.access_token = data["access_token"]
            self.credentials.refresh_token = data.get(
                "refresh_token", self.credentials.refresh_token
            )
            self.credentials.expires_at = time.time() + data.get("expires_in", 3600)
