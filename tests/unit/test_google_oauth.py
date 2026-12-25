# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Google Health OAuth over loopback HTTP
"""Exercise real HTTP with synthetic grants and the RFC 7636 Appendix B vector."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from fluctara.health_data.connectors.google_oauth import GoogleHealthOAuth, GoogleOAuthError

_CALLBACK = "https://tracker.example.org/callback"
_SCOPES = (
    "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
    "https://www.googleapis.com/auth/googlehealth.sleep.readonly",
)
_VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
_STATE = "state" * 10
_GRANT: dict[str, object] = {
    "access_token": "access-example",
    "refresh_token": "refresh-example",
    "expires_in": 3600,
    "token_type": "Bearer",
    "scope": " ".join(_SCOPES),
}
type Wire = tuple[str, str, str | None, dict[str, list[str]]]


@contextmanager
def _loopback(body: object, status: int = 200) -> Iterator[tuple[GoogleHealthOAuth, list[Wire]]]:
    seen: list[Wire] = []
    payload = body if isinstance(body, bytes) else json.dumps(body).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            form = parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode())
            url = f"https://{self.headers['Host']}{self.path}"
            seen.append((self.command, url, self.headers.get("Authorization"), form))
            if status == 0:
                self.close_connection = True
                return
            self.send_response(status)
            self.send_header("Location", "/redirect")
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:

        def reroute(request: httpx.Request) -> None:
            assert request.url.scheme == "https"
            request.url = request.url.copy_with(
                scheme="http", host="127.0.0.1", port=server.server_port
            )

        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            with httpx.Client(
                event_hooks={"request": [reroute]}, trust_env=False, follow_redirects=True
            ) as client:
                yield GoogleHealthOAuth(client, "client", "secret", _CALLBACK, _SCOPES), seen
        finally:
            server.shutdown()
            thread.join()


def test_offline_consent_and_exchange() -> None:
    """The address asks for offline access; the code is exchanged with its verifier."""
    with _loopback(_GRANT) as (oauth, seen):
        url = urlsplit(oauth.authorization_url(_STATE, _VERIFIER))
        assert (url.scheme, url.netloc, url.path) == (
            "https",
            "accounts.google.com",
            "/o/oauth2/v2/auth",
        )
        assert parse_qs(url.query) == {
            "client_id": ["client"],
            "redirect_uri": [_CALLBACK],
            "response_type": ["code"],
            "access_type": ["offline"],
            "prompt": ["consent"],
            "scope": [" ".join(_SCOPES)],
            "state": [_STATE],
            "code_challenge_method": ["S256"],
            "code_challenge": ["E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"],
        }
        grant = oauth.exchange("code/+", _VERIFIER)
        assert grant.access_token == "access-example"
        assert grant.refresh_token == "refresh-example"
        assert grant.scopes == _SCOPES
        assert grant.expires_in == 3600
        assert "example" not in repr(grant)
        assert seen == [
            (
                "POST",
                "https://oauth2.googleapis.com/token",
                None,
                {
                    "grant_type": ["authorization_code"],
                    "client_id": ["client"],
                    "client_secret": ["secret"],
                    "code": ["code/+"],
                    "code_verifier": [_VERIFIER],
                    "redirect_uri": [_CALLBACK],
                },
            )
        ]


@pytest.mark.parametrize("rotate", [True, False])
def test_refresh_rotation(rotate: bool) -> None:
    """A new refresh token replaces the old one; without one the old one stays."""
    grant = dict(_GRANT)
    if not rotate:
        del grant["refresh_token"]
    with _loopback(grant) as (oauth, seen):
        tokens = oauth.refresh("original")
        assert tokens.refresh_token == ("refresh-example" if rotate else "original")
        assert seen == [
            (
                "POST",
                "https://oauth2.googleapis.com/token",
                None,
                {
                    "client_id": ["client"],
                    "client_secret": ["secret"],
                    "grant_type": ["refresh_token"],
                    "refresh_token": ["original"],
                },
            )
        ]


def test_identity_and_revocation() -> None:
    """Identity uses the bearer header; revocation sends the token in the form."""
    with _loopback({"legacyUserId": "old", "healthUserId": "Health-12"}) as (oauth, seen):
        assert oauth.health_user_id("access") == "Health-12"
        assert seen == [
            ("GET", "https://health.googleapis.com/v4/users/me/identity", "Bearer access", {})
        ]
    with _loopback(b"") as (oauth, seen):
        oauth.revoke("refresh")
        assert seen == [
            ("POST", "https://oauth2.googleapis.com/revoke", None, {"token": ["refresh"]})
        ]


@pytest.mark.parametrize("status", [0, 307, 400, 500])
def test_fail_closed_without_credentials_or_redirects(status: int) -> None:
    """A failure keeps the provider's answer out and follows no redirect."""
    with (
        _loopback(b"provider-private", status) as (oauth, seen),
        pytest.raises(GoogleOAuthError) as error,
    ):
        oauth.revoke("refresh-example")
    assert len(seen) == 1
    assert str(error.value) == "Google OAuth request failed"
    assert error.value.__context__ is None


@pytest.mark.parametrize(
    "body",
    [
        b"invalid-json",
        [],
        {},
        _GRANT | {"expires_in": True},
        _GRANT | {"expires_in": 0},
        _GRANT | {"token_type": "Basic"},
        _GRANT | {"scope": _SCOPES[0]},
        _GRANT | {"scope": None},
        _GRANT | {"access_token": "bad\nvalue"},
        {key: value for key, value in _GRANT.items() if key != "refresh_token"},
    ],
)
def test_invalid_grants(body: object) -> None:
    """An incomplete or malformed grant is refused."""
    with _loopback(body) as (oauth, _), pytest.raises(GoogleOAuthError):
        oauth.exchange("code", _VERIFIER)


@pytest.mark.parametrize(
    "uri",
    [
        "http://localhost",
        "https://user@host",
        "https://host:0",
        "https://host:bad",
        "https://host/#fragment",
        "https://host/?query",
        "https:///path",
    ],
)
def test_reject_unregistered_callback_shapes(uri: str) -> None:
    """Only an exact secure callback address is accepted."""
    with httpx.Client() as client, pytest.raises(GoogleOAuthError):
        GoogleHealthOAuth(client, "client", "secret", uri, _SCOPES)


def test_validate_before_sending() -> None:
    """Malformed arguments are refused before a request leaves."""
    with httpx.Client() as client, pytest.raises(GoogleOAuthError):
        GoogleHealthOAuth(client, "client", "secret", _CALLBACK, ())
    with _loopback({"legacyUserId": "legacy"}) as (oauth, seen):
        with pytest.raises(GoogleOAuthError):
            oauth.authorization_url("", _VERIFIER)
        with pytest.raises(GoogleOAuthError):
            oauth.exchange("code", "short")
        with pytest.raises(GoogleOAuthError):
            oauth.health_user_id("bad\r\nheader")
        assert not seen
        with pytest.raises(GoogleOAuthError):
            oauth.health_user_id("access")
