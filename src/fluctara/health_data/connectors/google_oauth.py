# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Google Health web-server OAuth
"""Google Health offline grants. The caller owns one-use state and verifier storage."""

from __future__ import annotations

import re
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import urlencode, urlsplit

import httpx

_TOKEN = "https://oauth2.googleapis.com/token"
_REVOKE = "https://oauth2.googleapis.com/revoke"
_IDENTITY = "https://health.googleapis.com/v4/users/me/identity"
_NONCE = r"[A-Za-z0-9._~-]{43,128}"


class GoogleOAuthError(ValueError):
    """Safe to surface without leaking provider response bodies or credentials."""


@dataclass(frozen=True, repr=False)
class GoogleTokens:
    """Keep both credentials sealed. Refresh responses can rotate the refresh token."""

    access_token: str
    refresh_token: str
    expires_in: int
    scopes: tuple[str, ...]


def _validated(value: object, pattern: str = r"[!-~]{1,8192}") -> str:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise GoogleOAuthError("Invalid Google OAuth field")
    return value


def _callback(uri: str) -> str:
    try:
        parsed = urlsplit(_validated(uri, r"https://[^?#\\\s]+"))
        if parsed.hostname and parsed.username is None and parsed.port != 0:
            return uri
    except ValueError:
        pass
    raise GoogleOAuthError("Invalid Google OAuth redirect URI")


def _json(response: httpx.Response) -> dict[str, object]:
    try:
        data = response.json()
        if isinstance(data, dict):
            return data
    except ValueError, RecursionError:
        pass
    raise GoogleOAuthError("Invalid Google OAuth response")


def _request(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    form: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    try:
        response = client.request(
            method, url, data=form, headers=headers, follow_redirects=False, timeout=15.0
        )
        if response.status_code == 200:
            return response
    except httpx.HTTPError:
        pass
    raise GoogleOAuthError("Google OAuth request failed")


def revoke_google_token(client: httpx.Client, token: str) -> None:
    """Revoke even after local consent withdrawal, without requesting any scopes."""
    _request(client, "POST", _REVOKE, form={"token": _validated(token)})


class GoogleHealthOAuth:
    """Use a dedicated caller-owned HTTP client and an operator-registered callback."""

    def __init__(
        self,
        client: httpx.Client,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        scopes: tuple[str, ...],
    ) -> None:
        """Bind the registered web client and the selected read permissions."""
        self._client = client
        self._client_id = _validated(client_id)
        self._secret = _validated(client_secret)
        self._redirect = _callback(redirect_uri)
        if not scopes:
            raise GoogleOAuthError("Missing Google Health scopes")
        self._scopes = tuple(
            _validated(scope, r"https://www\.googleapis\.com/auth/googlehealth\.[a-z_]+\.readonly")
            for scope in scopes
        )

    def authorization_url(self, state: str, verifier: str) -> str:
        """Use independent random state and PKCE verifier for every authorization."""
        digest = sha256(_validated(verifier, _NONCE).encode("ascii")).digest()
        params = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": self._redirect,
                "response_type": "code",
                "access_type": "offline",
                "prompt": "consent",
                "scope": " ".join(self._scopes),
                "state": _validated(state, _NONCE),
                "code_challenge": urlsafe_b64encode(digest).decode("ascii").rstrip("="),
                "code_challenge_method": "S256",
            }
        )
        return f"https://accounts.google.com/o/oauth2/v2/auth?{params}"

    def _tokens(self, grant: dict[str, str]) -> GoogleTokens:
        body = _json(
            _request(
                self._client,
                "POST",
                _TOKEN,
                form={
                    **grant,
                    "client_id": self._client_id,
                    "client_secret": self._secret,
                },
            )
        )
        expiry = body.get("expires_in")
        if type(expiry) is not int or not 1 <= expiry <= 86400:
            raise GoogleOAuthError("Invalid Google OAuth lifetime")
        if _validated(body.get("token_type")).lower() != "bearer":
            raise GoogleOAuthError("Unexpected Google OAuth token type")
        scopes = body.get("scope")
        if not isinstance(scopes, str) or not set(self._scopes).issubset(scopes.split()):
            raise GoogleOAuthError("Insufficient Google Health permissions")
        return GoogleTokens(
            _validated(body.get("access_token")),
            _validated(body.get("refresh_token", grant.get("refresh_token"))),
            expiry,
            tuple(scopes.split()),
        )

    def exchange(self, code: str, verifier: str) -> GoogleTokens:
        """Exchange a code only after consuming its matching owner-bound state."""
        return self._tokens(
            {
                "grant_type": "authorization_code",
                "redirect_uri": self._redirect,
                "code": _validated(code),
                "code_verifier": _validated(verifier, _NONCE),
            }
        )

    def refresh(self, refresh_token: str) -> GoogleTokens:
        """Retain the existing refresh token when Google omits its replacement."""
        return self._tokens(
            {
                "grant_type": "refresh_token",
                "refresh_token": _validated(refresh_token),
            }
        )

    def revoke(self, token: str) -> None:
        """Submit the token in the form body to avoid leaking it to URL logs."""
        revoke_google_token(self._client, token)

    def health_user_id(self, access_token: str) -> str:
        """Return the Health identity, independent of any legacy Fitbit identifier."""
        headers = {"Authorization": f"Bearer {_validated(access_token)}"}
        body = _json(_request(self._client, "GET", _IDENTITY, headers=headers))
        return _validated(body.get("healthUserId"), r"[A-Za-z0-9-]{1,63}")
