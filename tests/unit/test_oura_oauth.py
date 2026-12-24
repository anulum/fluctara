# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Oura OAuth over loopback HTTP
"""Exercise Oura web grants and revocation with a real loopback server."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from fluctara.health_data.connectors.oura_oauth import OuraOAuth, OuraOAuthError, revoke_oura_token

_CALLBACK = "https://tracker.example.org/callback"
_SCOPES = ("personal", "daily")
_VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
_STATE = "state" * 10
_GRANT: dict[str, object] = {
    "access_token": "access-example",
    "refresh_token": "refresh-example",
    "expires_in": 2592000,
    "token_type": "Bearer",
}
type Wire = tuple[str, str, str | None, dict[str, list[str]]]


@contextmanager
def _loopback(body: object, status: int = 200) -> Iterator[tuple[OuraOAuth, list[Wire]]]:
    """Route only the Oura API to an ephemeral local server."""
    seen: list[Wire] = []
    payload = body if isinstance(body, bytes) else json.dumps(body).encode()

    class Handler(BaseHTTPRequestHandler):
        """Record synthetic credentials and serve the selected response."""

        def do_POST(self) -> None:
            """Read the form before responding or dropping the connection."""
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
            """Suppress server access logs for synthetic token URLs."""

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:

        def reroute(request: httpx.Request) -> None:
            """Inspect the public request before routing it to loopback."""
            assert request.url.scheme == "https"
            assert request.url.host == "api.ouraring.com"
            assert not request.url.query
            request.url = request.url.copy_with(
                scheme="http", host="127.0.0.1", port=server.server_port
            )

        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            with httpx.Client(
                event_hooks={"request": [reroute]}, trust_env=False, follow_redirects=True
            ) as client:
                yield OuraOAuth(client, "client", "secret", _CALLBACK, _SCOPES), seen
        finally:
            server.shutdown()
            thread.join()


def test_authorize_and_exchange() -> None:
    """Check RFC 7636 Appendix B and the Oura server-side exchange without scopes."""
    with _loopback(_GRANT) as (oauth, seen):
        url = urlsplit(oauth.authorization_url(_STATE, _VERIFIER))
        assert (url.scheme, url.netloc, url.path) == (
            "https",
            "cloud.ouraring.com",
            "/oauth/authorize",
        )
        assert parse_qs(url.query) == {
            "client_id": ["client"],
            "redirect_uri": [_CALLBACK],
            "response_type": ["code"],
            "scope": ["personal daily"],
            "state": [_STATE],
            "code_challenge_method": ["S256"],
            "code_challenge": ["E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"],
        }
        tokens = oauth.exchange("code/+", _VERIFIER)
        assert tokens.access_token == "access-example"
        assert tokens.refresh_token == "refresh-example"
        assert tokens.expires_in == 2592000
        assert tokens.scopes == _SCOPES
        assert "example" not in repr(tokens)
        assert seen == [
            (
                "POST",
                "https://api.ouraring.com/oauth/token",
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


def test_refresh_and_identity() -> None:
    """Require rotation and send only the bearer token to the identity endpoint."""
    with _loopback({**_GRANT, "scope": "daily personal"}) as (oauth, seen):
        tokens = oauth.refresh("spent")
        assert tokens.refresh_token == "refresh-example"
        assert tokens.scopes == ("daily", "personal")
        assert seen == [
            (
                "POST",
                "https://api.ouraring.com/oauth/token",
                None,
                {
                    "grant_type": ["refresh_token"],
                    "refresh_token": ["spent"],
                    "client_id": ["client"],
                    "client_secret": ["secret"],
                },
            )
        ]
    with _loopback({"id": "user_1-2", "age": 50}) as (oauth, seen):
        assert oauth.health_user_id(tokens.access_token) == "user_1-2"
        assert seen == [
            (
                "GET",
                "https://api.ouraring.com/v2/usercollection/personal_info",
                "Bearer access-example",
                {},
            )
        ]


@pytest.mark.parametrize(
    "changes",
    [
        {"refresh_token": "spent"},
        {"refresh_token": None},
        {"access_token": ""},
        {"expires_in": True},
        {"expires_in": 0},
        {"expires_in": 31_536_001},
        {"token_type": "Basic"},
        {"scope": "daily"},
        {"scope": ["daily", "personal"]},
    ],
)
def test_invalid_grant(changes: dict[str, object]) -> None:
    """Fail closed without retrying a spent refresh token."""
    with _loopback({**_GRANT, **changes}) as (oauth, seen):
        with pytest.raises(OuraOAuthError):
            oauth.refresh("spent")
        assert len(seen) == 1


@pytest.mark.parametrize(
    ("body", "status"),
    [
        (b"private", 200),
        ([], 200),
        ({"id": "invalid/id"}, 200),
        ({"id": "ok", "extra": "x" * 65536}, 200),
        (b"private", 302),
        (b"private", 0),
    ],
)
def test_invalid_identity(body: object, status: int) -> None:
    """Reject invalid, oversized and redirected personal data without disclosure."""
    with _loopback(body, status) as (oauth, seen):
        with pytest.raises(OuraOAuthError) as error:
            oauth.health_user_id("access-example")
        assert error.value.__context__ is None
        assert "private" not in str(error.value)
        assert len(seen) == 1


@pytest.mark.parametrize("status", [200, 204, 302, 0])
def test_revoke(status: int, caplog: pytest.LogCaptureFixture) -> None:
    """Exclude query credentials from hooks, errors and client logs."""
    caplog.set_level(logging.DEBUG)
    with _loopback(b"", status) as (oauth, seen):
        if status in (200, 204):
            oauth.revoke("private/+")
        else:
            with pytest.raises(OuraOAuthError) as error:
                oauth.revoke("private/+")
            assert error.value.__context__ is None
            assert "private" not in str(error.value)
        assert "private" not in caplog.text
        assert seen == [
            ("GET", "https://api.ouraring.com/oauth/revoke?access_token=private%2F%2B", None, {})
        ]


def test_revoke_destination() -> None:
    """Refuse a routing hook that substitutes an unrelated host."""

    def reroute(request: httpx.Request) -> None:
        """Change the destination before the token is attached."""
        request.url = request.url.copy_with(host="unrelated.invalid")

    with (
        httpx.Client(event_hooks={"request": [reroute]}) as client,
        pytest.raises(OuraOAuthError, match="destination"),
    ):
        revoke_oura_token(client, "access-example")


@pytest.mark.parametrize(
    "callback",
    ["http://host", "https://user@host", "https://host:0", "https://host:bad", "https:///path"],
)
def test_invalid_callback(callback: str) -> None:
    """Reject untrusted or malformed callback URLs."""
    with httpx.Client() as client, pytest.raises(OuraOAuthError):
        OuraOAuth(client, "client", "secret", callback, _SCOPES)


@pytest.mark.parametrize("scopes", [(), ("daily personal",), ("email",)])
def test_invalid_scopes(scopes: tuple[str, ...]) -> None:
    """Disallow implicit broad access, scope injection and email collection."""
    with httpx.Client() as client, pytest.raises(OuraOAuthError):
        OuraOAuth(client, "client", "secret", _CALLBACK, scopes)


def test_invalid_inputs() -> None:
    """Refuse malformed PKCE and header values before transmission."""
    with _loopback(_GRANT) as (oauth, seen):
        with pytest.raises(OuraOAuthError):
            oauth.authorization_url("short", _VERIFIER)
        with pytest.raises(OuraOAuthError):
            oauth.exchange("code", "short")
        with pytest.raises(OuraOAuthError):
            oauth.health_user_id("token\r\nHeader")
        assert not seen
