# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WHOOP OAuth over loopback HTTP
"""Exercise WHOOP web grants and revocation with a real loopback server."""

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

from fluctara.health_data.connectors.whoop_oauth import WhoopOAuth, WhoopOAuthError

_CALLBACK = "https://tracker.example.org/callback"
_SCOPES = ("read:profile", "read:sleep")
_VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
_STATE = "bq9-76_m"
_GRANT: dict[str, object] = {
    "access_token": "access-example",
    "refresh_token": "refresh-example",
    "expires_in": 3600,
    "token_type": "Bearer",
}
type Wire = tuple[str, str, str | None, dict[str, list[str]]]


@contextmanager
def _loopback(body: object, status: int = 200) -> Iterator[tuple[WhoopOAuth, list[Wire]]]:
    """Route only the WHOOP API to an ephemeral local server."""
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
        do_DELETE = do_POST

        def log_message(self, format: str, *args: object) -> None:
            """Suppress server access logs for synthetic token URLs."""

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:

        def reroute(request: httpx.Request) -> None:
            """Inspect the public request before routing it to loopback."""
            assert request.url.scheme == "https"
            assert request.url.host == "api.prod.whoop.com"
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
                yield WhoopOAuth(client, "client", "secret", _CALLBACK, _SCOPES), seen
        finally:
            server.shutdown()
            thread.join()


def test_authorize_and_exchange() -> None:
    """Check explicit offline access and the confidential client exchange."""
    with _loopback(_GRANT) as (oauth, seen):
        url = urlsplit(oauth.authorization_url(_STATE, _VERIFIER))
        assert (url.scheme, url.netloc, url.path) == (
            "https",
            "api.prod.whoop.com",
            "/oauth/oauth2/auth",
        )
        assert parse_qs(url.query) == {
            "client_id": ["client"],
            "redirect_uri": [_CALLBACK],
            "response_type": ["code"],
            "scope": ["read:profile read:sleep offline"],
            "state": [_STATE],
        }
        tokens = oauth.exchange("code/+", _VERIFIER)
        assert tokens.access_token == "access-example"
        assert tokens.refresh_token == "refresh-example"
        assert tokens.expires_in == 3600
        assert tokens.scopes == (*_SCOPES, "offline")
        assert "example" not in repr(tokens)
        assert seen == [
            (
                "POST",
                "https://api.prod.whoop.com/oauth/oauth2/token",
                None,
                {
                    "grant_type": ["authorization_code"],
                    "client_id": ["client"],
                    "client_secret": ["secret"],
                    "code": ["code/+"],
                    "redirect_uri": [_CALLBACK],
                },
            )
        ]


def test_refresh_and_identity() -> None:
    """Require rotation and send only the bearer token to the identity endpoint."""
    with _loopback({**_GRANT, "scope": "offline read:sleep read:profile"}) as (oauth, seen):
        tokens = oauth.refresh("spent")
        assert tokens.refresh_token == "refresh-example"
        assert tokens.scopes == ("offline", "read:sleep", "read:profile")
        assert seen == [
            (
                "POST",
                "https://api.prod.whoop.com/oauth/oauth2/token",
                None,
                {
                    "grant_type": ["refresh_token"],
                    "refresh_token": ["spent"],
                    "scope": ["offline"],
                    "client_id": ["client"],
                    "client_secret": ["secret"],
                },
            )
        ]
    with _loopback({"user_id": 2**63 - 1, "first_name": "Example"}) as (oauth, seen):
        assert oauth.health_user_id(tokens.access_token) == "9223372036854775807"
        assert seen == [
            (
                "GET",
                "https://api.prod.whoop.com/developer/v2/user/profile/basic",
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
        {"expires_in": 86_401},
        {"token_type": "Basic"},
        {"scope": "offline"},
        {"scope": ["offline", "read:sleep", "read:profile"]},
    ],
)
def test_invalid_grant(changes: dict[str, object]) -> None:
    """Fail closed without retrying a spent refresh token."""
    with _loopback({**_GRANT, **changes}) as (oauth, seen):
        with pytest.raises(WhoopOAuthError):
            oauth.refresh("spent")
        assert len(seen) == 1


@pytest.mark.parametrize(
    ("body", "status"),
    [
        (b"private", 200),
        ([], 200),
        ({"user_id": "10129"}, 200),
        ({"user_id": True}, 200),
        ({"user_id": 0}, 200),
        ({"user_id": 2**63}, 200),
        ({"user_id": 42, "extra": "x" * 65536}, 200),
        (b"private", 302),
        (b"private", 0),
    ],
)
def test_invalid_identity(body: object, status: int) -> None:
    """Reject invalid, oversized and redirected personal data without disclosure."""
    with _loopback(body, status) as (oauth, seen):
        with pytest.raises(WhoopOAuthError) as error:
            oauth.health_user_id("access-example")
        assert error.value.__context__ is None
        assert "private" not in str(error.value)
        assert len(seen) == 1


@pytest.mark.parametrize("status", [200, 204, 302, 0])
def test_revoke(status: int, caplog: pytest.LogCaptureFixture) -> None:
    """Require 204 and keep credentials out of URLs, errors and logs."""
    caplog.set_level(logging.DEBUG)
    with _loopback(b"", status) as (oauth, seen):
        if status == 204:
            oauth.revoke("private/+")
        else:
            with pytest.raises(WhoopOAuthError) as error:
                oauth.revoke("private/+")
            assert error.value.__context__ is None
            assert "private" not in str(error.value)
        assert "private" not in caplog.text
        assert seen == [
            (
                "DELETE",
                "https://api.prod.whoop.com/developer/v2/user/access",
                "Bearer private/+",
                {},
            )
        ]


@pytest.mark.parametrize(
    "callback",
    ["http://host", "https://user@host", "https://host:0", "https://host:bad", "https:///path"],
)
def test_invalid_callback(callback: str) -> None:
    """Reject untrusted or malformed callback URLs."""
    with httpx.Client() as client, pytest.raises(WhoopOAuthError):
        WhoopOAuth(client, "client", "secret", callback, _SCOPES)


@pytest.mark.parametrize(
    "scopes", [(), ("offline",), ("read:sleep read:profile",), ("write:sleep",)]
)
def test_invalid_scopes(scopes: tuple[str, ...]) -> None:
    """Require specific read scopes and disallow scope injection."""
    with httpx.Client() as client, pytest.raises(WhoopOAuthError):
        WhoopOAuth(client, "client", "secret", _CALLBACK, scopes)


def test_invalid_inputs() -> None:
    """Refuse malformed state and header values before transmission."""
    with _loopback(_GRANT) as (oauth, seen):
        with pytest.raises(WhoopOAuthError):
            oauth.authorization_url("short", _VERIFIER)
        with pytest.raises(WhoopOAuthError):
            oauth.exchange("", _VERIFIER)
        with pytest.raises(WhoopOAuthError):
            oauth.health_user_id("token\r\nHeader")
        assert not seen
