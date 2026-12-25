# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar AccessLink v3 registration and deregistration
"""Exchange one code with Polar Remote and register a pseudonymous member.

AccessLink v3 exposes a single read scope. The tracker applies the narrower
local grant when selecting collections and projecting observations. Do not
mix these credentials with the Dynamic API v4 refresh protocol.
"""

from __future__ import annotations

import json
import re
from base64 import b64encode
from contextlib import closing
from dataclasses import dataclass
from secrets import token_hex
from urllib.parse import urlencode, urlsplit

import httpx

from fluctara.devices.provider_endpoints import PROVIDER_ENDPOINTS
from fluctara.health_data.connectors.core import ConnectorRefused

_POLAR = PROVIDER_ENDPOINTS["polar"]


class PolarOAuthError(ConnectorRefused):
    """Describe a failed operation without including provider data."""


@dataclass(frozen=True, slots=True, repr=False)
class PolarTokens:
    """Keep the identity returned in the exchange with its bearer grant."""

    access_token: str
    health_user_id: str
    expires_in: int
    refresh_token: str = ""


def _field(value: object, pattern: str = r"[!-~]{1,8192}") -> str:
    """Validate a required string before sending it to Polar."""
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise PolarOAuthError("Invalid Polar field")
    return value


def _identity(value: object) -> str:
    """Use the decimal spelling of Polar's positive long identifier."""
    if type(value) is not int or not 0 < value < 2**63:
        raise PolarOAuthError("Invalid Polar identity")
    return str(value)


def _callback(uri: str) -> str:
    """Permit a registered HTTPS endpoint without credentials or query fields."""
    try:
        parsed = urlsplit(_field(uri, r"https://[^?#\\\s]+"))
        if parsed.hostname and parsed.username is None and parsed.port != 0:
            return uri
    except ValueError:
        pass
    raise PolarOAuthError("Invalid Polar redirect URI")


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Do not resolve duplicate identity or credential fields by order."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise PolarOAuthError("Duplicate Polar field")
    return result


def _send(client: httpx.Client, request: httpx.Request) -> dict[str, object]:
    """Bound the uncompressed response and never forward a credential on redirect."""
    try:
        with closing(client.send(request, stream=True, follow_redirects=False)) as response:
            if request.method == "DELETE":
                if response.status_code == 204:
                    return {}
                raise PolarOAuthError("Polar deregistration failed")
            if response.status_code != 200:
                raise PolarOAuthError("Polar grant refused")
            payload = bytearray()
            for chunk in response.iter_raw():
                if len(payload) + len(chunk) > 65536:
                    raise PolarOAuthError("Polar response too large")
                payload.extend(chunk)
            body = json.loads(payload, object_pairs_hook=_unique)
            if isinstance(body, dict):
                return body
    except PolarOAuthError:
        raise
    except httpx.HTTPError, ValueError, RecursionError:
        pass
    raise PolarOAuthError("Invalid Polar response")


def _headers(access: str) -> dict[str, str]:
    """Request only a JSON representation of the AccessLink registration."""
    return {
        "Authorization": f"Bearer {_field(access)}",
        "Accept": "application/json",
        "Accept-Encoding": "identity",
    }


def deregister(client: httpx.Client, access: str, identity: str) -> None:
    """Remove the registered user and invalidate the v3 access token."""
    user = _field(identity, r"[1-9][0-9]{0,18}")
    user = _identity(int(user))
    _send(
        client,
        client.build_request(
            "DELETE", f"{_POLAR.api_base}/users/{user}", headers=_headers(access), timeout=15
        ),
    )


def register(client: httpx.Client, tokens: PolarTokens) -> None:
    """Accept only a fresh registration echoing both the subject and our random member ID."""
    member = token_hex(16)
    body = _send(
        client,
        client.build_request(
            "POST",
            f"{_POLAR.api_base}/users",
            json={"member-id": member},
            headers=_headers(tokens.access_token),
            timeout=15,
        ),
    )
    if (
        _identity(body.get("polar-user-id")) != tokens.health_user_id
        or body.get("member-id") != member
    ):
        raise PolarOAuthError("Polar registration mismatch")


class PolarOAuth:
    """Authorize the operator's v3 client for one consenting account."""

    def __init__(
        self,
        client: httpx.Client,
        client_id: str,
        secret: str,
        redirect: str,
        scopes: tuple[str, ...],
    ) -> None:
        """Check the local selection and operator configuration before redirection."""
        self._client = client
        self._id = _field(client_id, r"[!-9;-~]{1,256}")
        self._secret = _field(secret)
        self._redirect = _callback(redirect)
        if scopes != ("accesslink.read_all",):
            raise PolarOAuthError("Invalid Polar scope")

    def authorization_url(self, state: str) -> str:
        """Return the public Polar Flow authorization URL with one-use state."""
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self._id,
                "redirect_uri": self._redirect,
                "scope": "accesslink.read_all",
                "state": _field(state, r"[A-Za-z0-9_-]{43}"),
            }
        )
        return f"{_POLAR.authorize_url}?{query}"

    def exchange(self, code: str) -> PolarTokens:
        """Submit the code once. Polar v3 issues no refresh credential."""
        basic = b64encode(f"{self._id}:{self._secret}".encode()).decode("ascii")
        body = _send(
            self._client,
            self._client.build_request(
                "POST",
                _POLAR.token_url,
                data={
                    "grant_type": "authorization_code",
                    "code": _field(code),
                    "redirect_uri": self._redirect,
                },
                headers={
                    "Authorization": f"Basic {basic}",
                    "Accept": "application/json;charset=UTF-8",
                    "Accept-Encoding": "identity",
                },
                timeout=15,
            ),
        )
        expiry = body.get("expires_in")
        if type(expiry) is not int or not 0 < expiry < 2**32:
            raise PolarOAuthError("Invalid Polar credential lifetime")
        if _field(body.get("token_type")).lower() != "bearer":
            raise PolarOAuthError("Unexpected Polar credential type")
        return PolarTokens(
            _field(body.get("access_token")), _identity(body.get("x_user_id")), expiry
        )
