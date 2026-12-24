# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings OAuth over loopback HTTP
"""Exercise Withings web grants and rotation with a real loopback server."""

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

from fluctara.health_data.connectors.withings_oauth import WithingsOAuth, WithingsOAuthError

_CALLBACK = "https://tracker.example.org/callback"
_SCOPES = ("user.metrics", "user.activity")
_VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
_STATE = "state" * 10
_GRANT: dict[str, object] = {
    "access_token": "access-example",
    "refresh_token": "refresh-example",
    "expires_in": 10800,
    "token_type": "Bearer",
    "userid": 10129,
    "scope": "user.metrics,user.activity",
}
type Wire = tuple[str, str, str | None, dict[str, list[str]]]


@contextmanager
def _loopback(body: object, status: int = 200) -> Iterator[tuple[WithingsOAuth, list[Wire]]]:
    """Route only the Withings API to an ephemeral local server."""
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

        def log_message(self, format: str, *args: object) -> None:
            """Suppress server access logs for synthetic token URLs."""

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:

        def reroute(request: httpx.Request) -> None:
            """Inspect the public request before routing it to loopback."""
            assert request.url.scheme == "https"
            assert request.url.host == "wbsapi.withings.net"
            assert not request.url.query
            assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
            request.url = request.url.copy_with(
                scheme="http", host="127.0.0.1", port=server.server_port
            )

        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            with httpx.Client(
                event_hooks={"request": [reroute]}, trust_env=False, follow_redirects=True
            ) as client:
                yield WithingsOAuth(client, "client", "secret", _CALLBACK, _SCOPES), seen
        finally:
            server.shutdown()
            thread.join()


def test_authorise_and_exchange() -> None:
    """Check comma-separated read permissions and the public web exchange."""
    with _loopback({"status": 0, "body": _GRANT}) as (oauth, seen):
        url = urlsplit(oauth.authorization_url(_STATE, _VERIFIER))
        assert (url.scheme, url.netloc, url.path) == (
            "https",
            "account.withings.com",
            "/oauth2_user/authorize2",
        )
        assert parse_qs(url.query) == {
            "client_id": ["client"],
            "redirect_uri": [_CALLBACK],
            "response_type": ["code"],
            "scope": ["user.metrics,user.activity"],
            "state": [_STATE],
        }
        with pytest.raises(WithingsOAuthError):
            oauth.health_user_id("access-example")
        tokens = oauth.exchange("code/+", _VERIFIER)
        with pytest.raises(WithingsOAuthError):
            oauth.health_user_id("different-token")
        assert tokens.access_token == "access-example"
        assert tokens.refresh_token == "refresh-example"
        assert tokens.expires_in == 10800
        assert tokens.scopes == _SCOPES
        assert tokens.health_user_id == oauth.health_user_id(tokens.access_token) == "10129"
        assert "example" not in repr(tokens)
        assert seen == [
            (
                "POST",
                "https://wbsapi.withings.net/v2/oauth2",
                None,
                {
                    "action": ["requesttoken"],
                    "grant_type": ["authorization_code"],
                    "client_id": ["client"],
                    "client_secret": ["secret"],
                    "code": ["code/+"],
                    "redirect_uri": [_CALLBACK],
                },
            )
        ]


def test_refresh() -> None:
    """Keep the identity and replacement refresh token from a single request."""
    grant = {**_GRANT, "scope": "user.activity user.metrics"}
    with _loopback({"status": 0, "body": grant}) as (oauth, seen):
        tokens = oauth.refresh("previous")
        assert tokens.refresh_token == "refresh-example"
        assert tokens.health_user_id == oauth.health_user_id(tokens.access_token) == "10129"
        assert tokens.scopes == ("user.activity", "user.metrics")
        assert seen == [
            (
                "POST",
                "https://wbsapi.withings.net/v2/oauth2",
                None,
                {
                    "action": ["requesttoken"],
                    "grant_type": ["refresh_token"],
                    "refresh_token": ["previous"],
                    "client_id": ["client"],
                    "client_secret": ["secret"],
                },
            )
        ]


@pytest.mark.parametrize(
    "changes",
    [
        {"userid": True},
        {"userid": 0},
        {"userid": 2**63},
        {"refresh_token": "previous"},
        {"refresh_token": None},
        {"access_token": ""},
        {"expires_in": True},
        {"expires_in": 0},
        {"expires_in": 86_401},
        {"token_type": "Basic"},
        {"scope": "user.metrics"},
        {"scope": None},
    ],
)
def test_invalid_grant(changes: dict[str, object]) -> None:
    """Reject incomplete grants without retrying the rotation."""
    with _loopback({"status": 0, "body": {**_GRANT, **changes}}) as (oauth, seen):
        with pytest.raises(WithingsOAuthError):
            oauth.refresh("previous")
        assert len(seen) == 1


@pytest.mark.parametrize(
    ("body", "status"),
    [
        (b"private", 200),
        ([], 200),
        ({"status": False, "body": _GRANT}, 200),
        ({"status": 401, "body": _GRANT, "error": "private"}, 200),
        ({"status": 0, "body": []}, 200),
        ({"status": 0, "body": _GRANT, "extra": "x" * 65536}, 200),
        (b"private", 302),
        (b"private", 0),
    ],
)
def test_invalid_response(body: object, status: int, caplog: pytest.LogCaptureFixture) -> None:
    """Exclude form credentials and provider error details from logs and exceptions."""
    caplog.set_level(logging.DEBUG)
    with _loopback(body, status) as (oauth, seen):
        with pytest.raises(WithingsOAuthError) as error:
            oauth.refresh("private-token")
        assert error.value.__context__ is None
        assert "private" not in str(error.value)
        assert "private" not in caplog.text
        assert len(seen) == 1


@pytest.mark.parametrize(
    "callback",
    ["http://host", "https://user@host", "https://host:0", "https://host:bad", "https:///path"],
)
def test_invalid_callback(callback: str) -> None:
    """Reject untrusted or malformed callback URLs."""
    with httpx.Client() as client, pytest.raises(WithingsOAuthError):
        WithingsOAuth(client, "client", "secret", callback, _SCOPES)


@pytest.mark.parametrize("scopes", [(), ("user.metrics,user.activity",), ("user.info",)])
def test_invalid_scopes(scopes: tuple[str, ...]) -> None:
    """Require individual measurement or activity scopes."""
    with httpx.Client() as client, pytest.raises(WithingsOAuthError):
        WithingsOAuth(client, "client", "secret", _CALLBACK, scopes)


def test_invalid_inputs() -> None:
    """Refuse malformed state and credentials before transmission."""
    with _loopback({"status": 0, "body": _GRANT}) as (oauth, seen):
        with pytest.raises(WithingsOAuthError):
            oauth.authorization_url("short", _VERIFIER)
        with pytest.raises(WithingsOAuthError):
            oauth.exchange("", _VERIFIER)
        with pytest.raises(WithingsOAuthError):
            oauth.refresh("token\r\nHeader")
        assert not seen
