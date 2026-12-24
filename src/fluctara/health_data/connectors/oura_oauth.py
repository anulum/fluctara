# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Oura web-server OAuth
"""Oura authorization, rotating credentials and account identity."""

from __future__ import annotations

import json
import re
from base64 import urlsafe_b64encode
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import urlencode, urlsplit

import httpx

from fluctara.health_data.connectors.core import ConnectorRefused

_API = "https://api.ouraring.com"
_NONCE = r"[A-Za-z0-9._~-]{43,128}"
_SCOPE = r"personal|daily|heartrate|workout|tag|session|spo2"


class OuraOAuthError(ConnectorRefused):
    """Report a refusal without disclosing credentials or personal information."""


@dataclass(frozen=True, slots=True, repr=False)
class OuraTokens:
    """Keep the pair sealed together. Scopes default to those requested if omitted."""

    access_token: str
    refresh_token: str
    expires_in: int
    scopes: tuple[str, ...] = ()


def _field(value: object, pattern: str = r"[!-~]{1,8192}") -> str:
    """Reject absent, malformed or oversized provider fields."""
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise OuraOAuthError("Invalid Oura OAuth field")
    return value


def _callback(uri: str) -> str:
    """Accept only an operator-registered HTTPS callback without user information."""
    try:
        parsed = urlsplit(_field(uri, r"https://[^?#\\\s]+"))
        if parsed.hostname and parsed.username is None and parsed.port != 0:
            return uri
    except ValueError:
        pass
    raise OuraOAuthError("Invalid Oura redirect URI")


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
            if response.status_code != 200:
                raise OuraOAuthError("Oura request rejected")
            payload = bytearray()
            for chunk in response.iter_raw():
                if len(payload) + len(chunk) > 65536:
                    raise OuraOAuthError("Oura response too large")
                payload.extend(chunk)
            data = json.loads(payload)
            if isinstance(data, dict):
                return data
    except OuraOAuthError:
        raise
    except httpx.HTTPError, ValueError, RecursionError:
        pass
    raise OuraOAuthError("Invalid Oura response")


def revoke_oura_token(client: httpx.Client, access_token: str) -> None:
    """Assume GET for Oura's documented revoke URL, which specifies no verb.

    Give routing hooks only the bare endpoint. Add the secret at the connection
    boundary to keep the query out of HTTPX request logs and redirect handling.
    """
    query = urlencode({"access_token": _field(access_token)})
    request = httpx.Request("GET", f"{_API}/oauth/revoke")
    try:
        for hook in client.event_hooks["request"]:
            hook(request)
        url = request.url
        allowed: dict[tuple[str, str, int | None], type[HTTPConnection]] = {
            ("https", "api.ouraring.com", None): HTTPSConnection,
            ("http", "127.0.0.1", url.port): HTTPConnection,
        }
        connection = allowed.get((url.scheme, url.host, url.port))
        if connection is None:
            raise OuraOAuthError("Invalid Oura revoke destination")
        channel = connection(url.host, url.port, timeout=15.0)
        try:
            channel.set_debuglevel(0)
            channel.request(
                "GET",
                f"/oauth/revoke?{query}",
                headers={"Host": "api.ouraring.com", "User-Agent": "Fluctara/1"},
            )
            with channel.getresponse() as response:
                if response.status in (200, 204):
                    return
        finally:
            channel.close()
    except HTTPException, OSError, httpx.HTTPError:
        pass
    raise OuraOAuthError("Oura revocation failed")


class OuraOAuth:
    """Use a dedicated HTTP client with one-use state and verifier storage at the caller."""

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
        if not scopes:
            raise OuraOAuthError("Missing Oura scopes")
        self._scopes = tuple(_field(scope, _SCOPE) for scope in scopes)

    def authorization_url(self, state: str, verifier: str) -> str:
        """Request explicit permissions with a fresh state and S256 challenge."""
        digest = sha256(_field(verifier, _NONCE).encode("ascii")).digest()
        params = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": self._redirect,
                "response_type": "code",
                "scope": " ".join(self._scopes),
                "state": _field(state, _NONCE),
                "code_challenge": urlsafe_b64encode(digest).decode("ascii").rstrip("="),
                "code_challenge_method": "S256",
            }
        )
        return f"https://cloud.ouraring.com/oauth/authorize?{params}"

    def _tokens(self, grant: dict[str, str]) -> OuraTokens:
        """Require both credentials on every exchange, including refresh."""
        body = _request(
            self._client,
            "POST",
            "/oauth/token",
            form={**grant, "client_id": self._client_id, "client_secret": self._secret},
        )
        expiry = body.get("expires_in")
        if type(expiry) is not int or not 1 <= expiry <= 31_536_000:
            raise OuraOAuthError("Invalid Oura token lifetime")
        if _field(body.get("token_type")).lower() != "bearer":
            raise OuraOAuthError("Unexpected Oura token type")
        scopes = body.get("scope", " ".join(self._scopes))
        if not isinstance(scopes, str) or not set(self._scopes).issubset(scopes.split()):
            raise OuraOAuthError("Insufficient Oura permissions")
        refresh = _field(body.get("refresh_token"))
        if refresh == grant.get("refresh_token"):
            raise OuraOAuthError("Oura refresh token was not rotated")
        return OuraTokens(_field(body.get("access_token")), refresh, expiry, tuple(scopes.split()))

    def exchange(self, code: str, verifier: str) -> OuraTokens:
        """Exchange a code after the caller consumes its matching one-use state."""
        return self._tokens(
            {
                "grant_type": "authorization_code",
                "redirect_uri": self._redirect,
                "code": _field(code),
                "code_verifier": _field(verifier, _NONCE),
            }
        )

    def refresh(self, refresh_token: str) -> OuraTokens:
        """Spend a single-use refresh token once and return its replacement."""
        return self._tokens({"grant_type": "refresh_token", "refresh_token": _field(refresh_token)})

    def health_user_id(self, access_token: str) -> str:
        """Extract only the stable account identifier from personal information."""
        body = _request(
            self._client,
            "GET",
            "/v2/usercollection/personal_info",
            headers={"Authorization": f"Bearer {_field(access_token)}"},
        )
        return _field(body.get("id"), r"[A-Za-z0-9_-]{1,128}")

    def revoke(self, access_token: str) -> None:
        """Withdraw access without requesting further permissions."""
        revoke_oura_token(self._client, access_token)
