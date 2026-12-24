# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings web-server OAuth
"""Withings authorisation, rotating credentials and account identity."""

from __future__ import annotations

import json
import re
from contextlib import closing
from dataclasses import dataclass
from secrets import compare_digest
from urllib.parse import urlencode, urlsplit

import httpx

from fluctara.health_data.connectors.core import ConnectorRefused

_TOKEN = "https://wbsapi.withings.net/v2/oauth2"
_STATE = r"[A-Za-z0-9._~-]{43,128}"
_SCOPE = r"user\.(?:metrics|activity)"


class WithingsOAuthError(ConnectorRefused):
    """Report a refusal without disclosing credentials or personal information."""


@dataclass(frozen=True, slots=True, repr=False)
class WithingsTokens:
    """Keep rotating credentials sealed with the stable Withings user identifier."""

    access_token: str
    refresh_token: str
    expires_in: int
    health_user_id: str
    scopes: tuple[str, ...]


def _field(value: object, pattern: str = r"[!-~]{1,8192}") -> str:
    """Reject absent, malformed or oversized provider fields."""
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise WithingsOAuthError("Invalid Withings OAuth field")
    return value


def _callback(uri: str) -> str:
    """Accept only an operator-registered HTTPS callback without user information."""
    try:
        parsed = urlsplit(_field(uri, r"https://[^?#\\\s]+"))
        if parsed.hostname and parsed.username is None and parsed.port != 0:
            return uri
    except ValueError:
        pass
    raise WithingsOAuthError("Invalid Withings redirect URI")


def _token_body(data: object) -> dict[str, object]:
    """Reject provider errors even when the HTTP request succeeded."""
    if isinstance(data, dict):
        status = data.get("status")
        body = data.get("body")
        if type(status) is int and status == 0 and isinstance(body, dict):
            return body
    raise WithingsOAuthError("Withings token request rejected")


def _request(client: httpx.Client, form: dict[str, str]) -> dict[str, object]:
    """Read at most 64 KiB of uncompressed JSON without following redirects."""
    try:
        request = client.build_request(
            "POST", _TOKEN, data=form, headers={"Accept-Encoding": "identity"}, timeout=15.0
        )
        with closing(client.send(request, stream=True, follow_redirects=False)) as response:
            if response.status_code != 200:
                raise WithingsOAuthError("Withings request rejected")
            payload = bytearray()
            for chunk in response.iter_raw():
                if len(payload) + len(chunk) > 65536:
                    raise WithingsOAuthError("Withings response too large")
                payload.extend(chunk)
            return _token_body(json.loads(payload))
    except WithingsOAuthError:
        raise
    except httpx.HTTPError, ValueError, RecursionError:
        pass
    raise WithingsOAuthError("Invalid Withings response")


class WithingsOAuth:
    """Use a dedicated HTTP client with one-use state storage at the caller."""

    def __init__(
        self,
        client: httpx.Client,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        scopes: tuple[str, ...],
    ) -> None:
        """Bind the registered application and the requested tracker permissions."""
        self._identity: tuple[str, str] | None = None
        self._client = client
        self._client_id = _field(client_id)
        self._secret = _field(client_secret)
        self._redirect = _callback(redirect_uri)
        if not scopes:
            raise WithingsOAuthError("Missing Withings scopes")
        self._scopes = tuple(dict.fromkeys(_field(scope, _SCOPE) for scope in scopes))

    def authorization_url(self, state: str, verifier: str) -> str:
        """Send one-use state and comma-separated scopes. The shared verifier stays local."""
        params = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": self._redirect,
                "response_type": "code",
                "scope": ",".join(self._scopes),
                "state": _field(state, _STATE),
            }
        )
        return f"https://account.withings.com/oauth2_user/authorize2?{params}"

    def _tokens(self, grant: dict[str, str]) -> WithingsTokens:
        """Require both credentials on every exchange, including refresh."""
        body = _request(
            self._client,
            {
                "action": "requesttoken",
                "client_id": self._client_id,
                "client_secret": self._secret,
                **grant,
            },
        )
        identity = body.get("userid")
        if type(identity) is not int or not 1 <= identity < 2**63:
            raise WithingsOAuthError("Invalid Withings user identifier")
        expiry = body.get("expires_in")
        if type(expiry) is not int or not 1 <= expiry <= 86_400:
            raise WithingsOAuthError("Invalid Withings token lifetime")
        if _field(body.get("token_type")).lower() != "bearer":
            raise WithingsOAuthError("Unexpected Withings token type")
        scopes = body.get("scope")
        if not isinstance(scopes, str):
            raise WithingsOAuthError("Missing Withings permissions")
        granted = tuple(scopes.replace(",", " ").split())
        if not set(self._scopes).issubset(granted):
            raise WithingsOAuthError("Insufficient Withings permissions")
        refresh = _field(body.get("refresh_token"))
        if refresh == grant.get("refresh_token"):
            raise WithingsOAuthError("Withings refresh token was not rotated")
        tokens = WithingsTokens(
            _field(body.get("access_token")), refresh, expiry, str(identity), granted
        )
        self._identity = (tokens.access_token, tokens.health_user_id)
        return tokens

    def health_user_id(self, access_token: str) -> str:
        """Return the identity bound to the latest token issued through this client."""
        identity = self._identity
        if identity is None or not compare_digest(identity[0], _field(access_token)):
            raise WithingsOAuthError("Unrecognised Withings token")
        return identity[1]

    def exchange(self, code: str, verifier: str) -> WithingsTokens:
        """Exchange a code after the caller consumes its matching one-use state."""
        return self._tokens(
            {
                "grant_type": "authorization_code",
                "redirect_uri": self._redirect,
                "code": _field(code),
            }
        )

    def refresh(self, refresh_token: str) -> WithingsTokens:
        """Return the replacement pair for the caller to persist before using it."""
        return self._tokens({"grant_type": "refresh_token", "refresh_token": _field(refresh_token)})
