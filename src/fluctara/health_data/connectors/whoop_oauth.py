# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WHOOP web-server OAuth
"""WHOOP authorization, rotating credentials and account identity."""

from __future__ import annotations

import json
import re
from contextlib import closing
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

import httpx

from fluctara.health_data.connectors.core import ConnectorRefused

_API = "https://api.prod.whoop.com"
_STATE = r"[A-Za-z0-9._~-]{8}"
_SCOPE = r"offline|read:(?:recovery|cycles|workout|sleep|profile|body_measurement)"


class WhoopOAuthError(ConnectorRefused):
    """Report a refusal without disclosing credentials or personal information."""


@dataclass(frozen=True, slots=True, repr=False)
class WhoopTokens:
    """Keep the pair sealed together. Scopes default to those requested if omitted."""

    access_token: str
    refresh_token: str
    expires_in: int
    scopes: tuple[str, ...] = ()


def _field(value: object, pattern: str = r"[!-~]{1,8192}") -> str:
    """Reject absent, malformed or oversized provider fields."""
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise WhoopOAuthError("Invalid WHOOP OAuth field")
    return value


def _callback(uri: str) -> str:
    """Accept only an operator-registered HTTPS callback without user information."""
    try:
        parsed = urlsplit(_field(uri, r"https://[^?#\\\s]+"))
        if parsed.hostname and parsed.username is None and parsed.port != 0:
            return uri
    except ValueError:
        pass
    raise WhoopOAuthError("Invalid WHOOP redirect URI")


def _request(
    client: httpx.Client,
    method: str,
    path: str,
    *,
    form: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> dict[str, object]:
    """Read at most 64 KiB of uncompressed JSON without following redirects."""
    try:
        request = client.build_request(
            method,
            _API + path,
            data=form,
            headers={"Accept-Encoding": "identity", **(headers or {})},
            timeout=15.0,
        )
        with closing(client.send(request, stream=True, follow_redirects=False)) as response:
            if method == "DELETE":
                if response.status_code == 204:
                    return {}
                raise WhoopOAuthError("WHOOP revocation failed")
            if response.status_code != 200:
                raise WhoopOAuthError("WHOOP request rejected")
            payload = bytearray()
            for chunk in response.iter_raw():
                if len(payload) + len(chunk) > 65536:
                    raise WhoopOAuthError("WHOOP response too large")
                payload.extend(chunk)
            data = json.loads(payload)
            if isinstance(data, dict):
                return data
    except WhoopOAuthError:
        raise
    except httpx.HTTPError, ValueError, RecursionError:
        pass
    raise WhoopOAuthError("Invalid WHOOP response")


def revoke_whoop_token(client: httpx.Client, access_token: str) -> None:
    """Withdraw access using only the current bearer credential."""
    _request(
        client,
        "DELETE",
        "/developer/v2/user/access",
        headers={"Authorization": f"Bearer {_field(access_token)}"},
    )


class WhoopOAuth:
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
        self._client = client
        self._client_id = _field(client_id)
        self._secret = _field(client_secret)
        self._redirect = _callback(redirect_uri)
        if not set(scopes).difference({"offline"}):
            raise WhoopOAuthError("Missing WHOOP scopes")
        requested = dict.fromkeys(_field(scope, _SCOPE) for scope in scopes)
        requested["offline"] = None
        self._scopes = tuple(requested)

    def authorization_url(self, state: str, verifier: str) -> str:
        """Use WHOOP's eight-character state. The shared verifier stays local."""
        params = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": self._redirect,
                "response_type": "code",
                "scope": " ".join(self._scopes),
                "state": _field(state, _STATE),
            }
        )
        return f"{_API}/oauth/oauth2/auth?{params}"

    def _tokens(self, grant: dict[str, str]) -> WhoopTokens:
        """Require both credentials on every exchange, including refresh."""
        body = _request(
            self._client,
            "POST",
            "/oauth/oauth2/token",
            form={**grant, "client_id": self._client_id, "client_secret": self._secret},
        )
        expiry = body.get("expires_in")
        if type(expiry) is not int or not 1 <= expiry <= 86_400:
            raise WhoopOAuthError("Invalid WHOOP token lifetime")
        if _field(body.get("token_type")).lower() != "bearer":
            raise WhoopOAuthError("Unexpected WHOOP token type")
        scopes = body.get("scope", " ".join(self._scopes))
        if not isinstance(scopes, str) or not set(self._scopes).issubset(scopes.split()):
            raise WhoopOAuthError("Insufficient WHOOP permissions")
        refresh = _field(body.get("refresh_token"))
        if refresh == grant.get("refresh_token"):
            raise WhoopOAuthError("WHOOP refresh token was not rotated")
        return WhoopTokens(_field(body.get("access_token")), refresh, expiry, tuple(scopes.split()))

    def exchange(self, code: str, verifier: str) -> WhoopTokens:
        """Exchange a code after the caller consumes its matching one-use state."""
        return self._tokens(
            {
                "grant_type": "authorization_code",
                "redirect_uri": self._redirect,
                "code": _field(code),
            }
        )

    def refresh(self, refresh_token: str) -> WhoopTokens:
        """Spend a single-use refresh token once and return its replacement."""
        return self._tokens(
            {
                "grant_type": "refresh_token",
                "refresh_token": _field(refresh_token),
                "scope": "offline",
            }
        )

    def health_user_id(self, access_token: str) -> str:
        """Extract only the stable account identifier from personal information."""
        body = _request(
            self._client,
            "GET",
            "/developer/v2/user/profile/basic",
            headers={"Authorization": f"Bearer {_field(access_token)}"},
        )
        identity = body.get("user_id")
        if type(identity) is not int or not 1 <= identity < 2**63:
            raise WhoopOAuthError("Invalid WHOOP profile identifier")
        return str(identity)

    def revoke(self, access_token: str) -> None:
        """Withdraw access without requesting further permissions."""
        revoke_whoop_token(self._client, access_token)
