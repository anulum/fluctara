# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Shared OAuth2 client for cloud wearable APIs."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class OAuthCredentials:
    access_token: str = ""
    refresh_token: str = ""
    expires_at: float = 0.0
    scopes: list[str] = field(default_factory=list)

    @property
    def is_expired(self) -> bool:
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
        self._client_id = os.environ.get(f"{self.ENV_PREFIX}_CLIENT_ID", "")
        self._client_secret = os.environ.get(f"{self.ENV_PREFIX}_CLIENT_SECRET", "")
        self.credentials = OAuthCredentials()

    @property
    def is_authenticated(self) -> bool:
        return bool(self.credentials.access_token) and not self.credentials.is_expired

    def get_auth_url(self, redirect_uri: str, scopes: str, state: str = "") -> str:
        return (
            f"{self.AUTH_URL}?response_type=code"
            f"&client_id={self._client_id}"
            f"&redirect_uri={redirect_uri}"
            f"&scope={scopes}"
            f"&state={state}"
        )

    async def exchange_code(self, code: str, redirect_uri: str) -> OAuthCredentials:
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
