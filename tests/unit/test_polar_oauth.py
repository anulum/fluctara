# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar AccessLink v3 OAuth protocol tests
"""Exercise the Polar Flow browser URL and server requests over loopback HTTP."""

from __future__ import annotations

import json
import logging
import re
from base64 import b64encode
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from fluctara.health_data.connectors.polar_oauth import (
    PolarOAuth,
    PolarOAuthError,
    PolarTokens,
    deregister,
    register,
)

_CALLBACK = "https://tracker.example.org/static/polar.html"
_SCOPE = ("accesslink.read_all",)
_STATE = "Z" * 41 + "-_"
_TOKEN = "https://polarremote.com/v2/oauth2/token"
_USERS = "https://www.polaraccesslink.com/v3/users"
_SUBJECT = 2**63 - 1
_ACCESS = "access-example/+"
_SECRET = "secret-example"
_CODE = "code-example/+"
_BASIC = b64encode(f"client:{_SECRET}".encode()).decode("ascii")
_GRANT: dict[str, object] = {
    "token_type": "bearer",
    "x_user_id": _SUBJECT,
    "expires_in": 31535999,
    "access_token": _ACCESS,
}
_TOKENS = PolarTokens(_ACCESS, str(_SUBJECT), 31535999)
type Request = tuple[str, str, str, str, bytes]
type Wire = tuple[httpx.Client, list[tuple[int, object]], list[Request]]


@pytest.fixture
def wire() -> Iterator[Wire]:
    """Serve Polar Remote and AccessLink on one local HTTP server."""
    replies: list[tuple[int, object]] = []
    seen: list[Request] = []

    class Handler(BaseHTTPRequestHandler):
        """Inspect the full request and optionally echo the assigned member ID."""

        def do_POST(self) -> None:
            """Accept token forms, JSON registrations and empty deregistrations."""
            data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            url = f"https://{self.headers['Host']}{self.path}"
            auth = self.headers.get("Authorization", "")
            accept = self.headers.get("Accept", "")
            seen.append((self.command, url, auth, accept, data))
            status, body = replies.pop(0)
            if status == 0:
                self.close_connection = True
                return
            if url == _USERS and isinstance(body, dict):
                body = {"member-id": json.loads(data)["member-id"], **body}
            payload = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Location", "/unexpected")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_DELETE = do_POST
        do_GET = do_POST

        def log_message(self, format: str, *args: object) -> None:
            """Keep loopback access logs out of the test output."""

    with HTTPServer(("127.0.0.1", 0), Handler) as server:

        def route(request: httpx.Request) -> None:
            """Check the provider destination before routing to loopback."""
            assert request.url.scheme == "https"
            assert request.url.host in {"polarremote.com", "www.polaraccesslink.com"}
            assert not request.url.query
            assert request.headers["Accept-Encoding"] == "identity"
            if request.method == "POST":
                expected = "application/json"
                if request.url.host == "polarremote.com":
                    expected = "application/x-www-form-urlencoded"
                assert request.headers["Content-Type"] == expected
            request.url = request.url.copy_with(
                scheme="http", host="127.0.0.1", port=server.server_port
            )

        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            with httpx.Client(
                event_hooks={"request": [route]}, trust_env=False, follow_redirects=True
            ) as client:
                yield client, replies, seen
        finally:
            server.shutdown()
            thread.join()


def test_polar_web_grant_and_membership(wire: Wire, caplog: pytest.LogCaptureFixture) -> None:
    """Exchange once and use an independent pseudonym for each registration."""
    caplog.set_level(logging.DEBUG)
    client, replies, seen = wire
    oauth = PolarOAuth(client, "client", _SECRET, _CALLBACK, _SCOPE)
    url = urlsplit(oauth.authorization_url(_STATE))
    assert (url.scheme, url.netloc, url.path) == (
        "https",
        "flow.polar.com",
        "/oauth2/authorization",
    )
    assert parse_qs(url.query) == {
        "response_type": ["code"],
        "client_id": ["client"],
        "redirect_uri": [_CALLBACK],
        "scope": ["accesslink.read_all"],
        "state": [_STATE],
    }
    replies.append((200, json.dumps(_GRANT).encode().ljust(65536)))
    tokens = oauth.exchange(_CODE)
    assert tokens == _TOKENS
    assert tokens.refresh_token == ""
    assert _ACCESS not in repr(tokens)
    method, endpoint, auth, accept, encoded = seen[0]
    assert (method, endpoint, auth) == ("POST", _TOKEN, f"Basic {_BASIC}")
    assert accept == "application/json;charset=UTF-8"
    assert parse_qs(encoded.decode()) == {
        "grant_type": ["authorization_code"],
        "code": [_CODE],
        "redirect_uri": [_CALLBACK],
    }
    members: set[str] = set()
    bearer = f"Bearer {_ACCESS}"
    for _ in range(2):
        replies.extend([(200, {"polar-user-id": _SUBJECT}), (204, b"")])
        register(client, tokens)
        assert seen[-1][:4] == ("POST", _USERS, bearer, "application/json")
        member = json.loads(seen[-1][-1])
        assert set(member) == {"member-id"}
        assert re.fullmatch("[0-9a-f]{32}", member["member-id"])
        members.add(member["member-id"])
        deregister(client, tokens.access_token, tokens.health_user_id)
        assert seen[-1] == ("DELETE", f"{_USERS}/{_SUBJECT}", bearer, "application/json", b"")
    assert len(members) == 2
    assert len(seen) == 5
    for private in (_SECRET, _CODE, _ACCESS, _BASIC, *members):
        assert private not in caplog.text


@pytest.mark.parametrize(
    "callback",
    [
        "http://tracker.example.org",
        "https:///path",
        "https://user@host",
        "https://host:0",
        "https://host:bad",
        "https://host?query",
        "https://host#fragment",
        "https://host\\path",
    ],
)
def test_invalid_callback(wire: Wire, callback: str) -> None:
    """Reject malformed or ambiguous redirects before building the Flow URL."""
    client, _, seen = wire
    with pytest.raises(PolarOAuthError):
        PolarOAuth(client, "client", _SECRET, callback, _SCOPE)
    assert not seen


def test_local_checks_before_transmission(wire: Wire) -> None:
    """Require v3 settings, valid one-use state and clean header and path fields."""
    client, _, seen = wire
    for scopes in ((), ("read:sleep",), (*_SCOPE, "offline")):
        with pytest.raises(PolarOAuthError):
            PolarOAuth(client, "client", _SECRET, _CALLBACK, scopes)
    for identifier, secret in (("", _SECRET), ("user:name", _SECRET), ("client", "")):
        with pytest.raises(PolarOAuthError):
            PolarOAuth(client, identifier, secret, _CALLBACK, _SCOPE)
    oauth = PolarOAuth(client, "client", _SECRET, _CALLBACK, _SCOPE)
    for state in ("bad", _STATE + "A", _STATE[:-1] + "&"):
        with pytest.raises(PolarOAuthError):
            oauth.authorization_url(state)
    for code in ("", "a" * 8193, "bad\ncode"):
        with pytest.raises(PolarOAuthError):
            oauth.exchange(code)
    for identity in ("0", "-1", "1/2", "01", str(2**63), "9" * 20):
        with pytest.raises(PolarOAuthError):
            deregister(client, _ACCESS, identity)
    with pytest.raises(PolarOAuthError):
        deregister(client, "bad\r\nheader", "1")
    assert not seen


@pytest.mark.parametrize(
    "changes",
    [
        {"x_user_id": True},
        {"x_user_id": 0},
        {"x_user_id": 2**63},
        {"x_user_id": "42"},
        {"expires_in": True},
        {"expires_in": -1},
        {"expires_in": 0},
        {"expires_in": 2**32},
        {"token_type": "Basic"},
        {"access_token": None},
        {"access_token": "bad token"},
    ],
)
def test_invalid_polar_grant(wire: Wire, changes: dict[str, object]) -> None:
    """Do not reuse a spent code or pass malformed credentials to registration."""
    client, replies, seen = wire
    replies.append((200, {**_GRANT, **changes}))
    oauth = PolarOAuth(client, "client", _SECRET, _CALLBACK, _SCOPE)
    with pytest.raises(PolarOAuthError) as error:
        oauth.exchange(_CODE)
    assert len(seen) == 1
    assert seen[0][1] == _TOKEN
    assert _ACCESS not in str(error.value)


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (0, b""),
        (307, _GRANT),
        (400, {"error": _SECRET}),
        (200, []),
        (200, b"private"),
        (200, b'{"x_user_id":1,"x_user_id":2}'),
        (200, json.dumps(_GRANT).encode().ljust(65537)),
    ],
)
def test_bad_response_is_private(
    wire: Wire, status: int, body: object, caplog: pytest.LogCaptureFixture
) -> None:
    """Keep credentials and provider bodies out of failures, logs and redirects."""
    caplog.set_level(logging.DEBUG)
    client, replies, seen = wire
    replies.append((status, body))
    oauth = PolarOAuth(client, "client", _SECRET, _CALLBACK, _SCOPE)
    with pytest.raises(PolarOAuthError) as error:
        oauth.exchange(_CODE)
    assert error.value.__context__ is None
    for private in ("private", _CODE, _SECRET, _BASIC, _ACCESS):
        assert private not in str(error.value)
        assert private not in caplog.text
    assert len(seen) == 1


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (409, {"polar-user-id": _SUBJECT}),
        (307, {"polar-user-id": _SUBJECT}),
        (200, {"polar-user-id": 1}),
        (200, {"polar-user-id": False}),
        (200, {"polar-user-id": _SUBJECT, "member-id": "foreign"}),
        (200, b'{"polar-user-id":9223372036854775807}'),
    ],
)
def test_no_adoption_of_foreign_registration(wire: Wire, status: int, body: object) -> None:
    """Require fresh matching registration and never delete a conflicting membership."""
    client, replies, seen = wire
    replies.append((status, body))
    with pytest.raises(PolarOAuthError) as error:
        register(client, _TOKENS)
    assert _ACCESS not in str(error.value)
    assert "foreign" not in str(error.value)
    assert len(seen) == 1
    assert seen[0][:2] == ("POST", _USERS)


@pytest.mark.parametrize("status", [200, 302, 404, 500])
def test_delete_requires_no_content(wire: Wire, status: int) -> None:
    """Treat only 204 as successful deregistration without following a redirect."""
    client, replies, seen = wire
    replies.append((status, _ACCESS))
    with pytest.raises(PolarOAuthError) as error:
        deregister(client, _ACCESS, "1")
    assert _ACCESS not in str(error.value)
    assert seen == [("DELETE", f"{_USERS}/1", f"Bearer {_ACCESS}", "application/json", b"")]
