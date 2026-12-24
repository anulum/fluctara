# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings notification protocol tests
"""Exercise form deliveries and the Notify API over real loopback HTTP."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qsl

import httpx
import pytest

from fluctara.health_data.connectors.withings_notifications import (
    WithingsEvent,
    WithingsWebhook,
    WithingsWebhookError,
    parse_event,
    subscribe,
    unsubscribe,
    validate_callback,
)

_SECRET = "a" * 64
_URL = f"https://tracker.example.org/withings/webhook?token={_SECRET}"
_DAY = b"userid=12345&appli=16&date=2018-07-02"
_OK = {"status": 0}
_NONE = {"status": 0, "body": {"profiles": []}}


@pytest.mark.parametrize("group", ["1", "4", "44"])
def test_interval_notifications(group: str) -> None:
    """Preserve provider epoch bounds, including instantaneous measurements."""
    body = f"userid=12345&appli={group}&startdate=1530576000&enddate=1530576000".encode()
    expected = WithingsEvent("12345", group, "1530576000", "1530576000")
    assert parse_event(body) == expected
    assert WithingsWebhook(_SECRET).verify(_SECRET, body) == expected


def test_activity_token() -> None:
    """Parsing identifies a candidate account without authenticating its callback."""
    receiver = WithingsWebhook(_SECRET)
    expected = WithingsEvent("12345", "16", "2018-07-02", "2018-07-02")
    assert parse_event(_DAY) == expected
    assert receiver.verify(_SECRET, _DAY.replace(b"-", b"%2D")) == expected
    for token in (None, "", "b" * 64, "é"):
        with pytest.raises(WithingsWebhookError):
            receiver.verify(token, _DAY)
    with pytest.raises(WithingsWebhookError):
        WithingsWebhook("")


@pytest.mark.parametrize(
    "body",
    [
        b"x" * 16385,
        b"\xff",
        _DAY + b"&userid=12345",
        _DAY + b"&%61ppli=44",
        _DAY.replace(b"2018-07-02", b"2018-02-30"),
        _DAY.replace(b"16", b"46"),
        _DAY.replace(b"12345", b"-1"),
        _DAY.replace(b"12345", b"9223372036854775808"),
        b"userid=12345&appli=4&startdate=2&enddate=1",
        b"userid=12345&appli=44&startdate=1530576000",
    ],
)
def test_invalid_forms(body: bytes) -> None:
    """Reject ambiguous, unsupported or malformed claims even with the right token."""
    with pytest.raises(WithingsWebhookError):
        WithingsWebhook(_SECRET).verify(_SECRET, body)


def test_callback_constraints() -> None:
    """Require a production domain and protect the binding token in transit."""
    assert validate_callback(_URL) == _URL
    for host in ("localhost", "127.0.0.1", "user@example.org", "example.org:9090", "a" * 256):
        with pytest.raises(WithingsWebhookError):
            validate_callback(_URL.replace("tracker.example.org", host))
    for url in (_URL.replace("https:", "http:"), _URL + "&token=second", _URL.split("?")[0]):
        with pytest.raises(WithingsWebhookError):
            validate_callback(url)


type Wire = tuple[str, str, str, dict[str, str]]


@contextmanager
def _loopback(*replies: object) -> Iterator[tuple[httpx.Client, list[Wire]]]:
    """Route the fixed provider URL to an isolated HTTP listener with scripted replies."""
    seen: list[Wire] = []

    class Handler(BaseHTTPRequestHandler):
        """Capture request forms and return successive Notify responses."""

        def do_POST(self) -> None:
            """Read a complete form and optionally return an HTTP redirect."""
            body = self.rfile.read(int(self.headers["Content-Length"]))
            response = replies[len(seen)]
            seen.append(
                (
                    self.path,
                    self.headers["Authorization"],
                    self.headers["Content-Type"],
                    dict(parse_qsl(body.decode(), strict_parsing=True)),
                )
            )
            self.send_response(307 if response is None else 200)
            self.send_header("Location", "/unexpected")
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())

        def log_message(self, format: str, *args: object) -> None:
            """Suppress request logging for the local listener."""

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:

        def reroute(request: httpx.Request) -> None:
            """Check the production destination before using loopback for transport."""
            assert str(request.url) == "https://wbsapi.withings.net/notify"
            request.url = request.url.copy_with(
                scheme="http", host="127.0.0.1", port=server.server_port
            )

        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            with httpx.Client(
                event_hooks={"request": [reroute]}, trust_env=False, follow_redirects=True
            ) as client:
                yield client, seen
        finally:
            server.shutdown()
            thread.join()


def _profiles(*groups: int) -> dict[str, object]:
    """Include an unrelated callback with the same category as a requested change."""
    rows = [{"callbackurl": _URL, "appli": group} for group in groups]
    rows.append({"callbackurl": _URL + "b", "appli": 16})
    return {"status": 0, "body": {"profiles": rows}}


def test_repeated_registration_and_removal() -> None:
    """Apply the exact callback difference and avoid duplicate or collateral operations."""
    groups = ("4", "16", "16")
    replies = (_profiles(4), _OK, _profiles(4, 16), _profiles(16), _OK, _NONE)
    with _loopback(*replies) as (client, seen):
        subscribe(client, "example", _URL, groups)
        subscribe(client, "example", _URL, groups)
        unsubscribe(client, "example", _URL, groups)
        unsubscribe(client, "example", _URL, groups)
    for path, auth, content_type, _ in seen:
        assert (path, auth, content_type) == (
            "/notify",
            "Bearer example",
            "application/x-www-form-urlencoded",
        )
    assert [item[-1] for item in seen] == [
        {"action": "list"},
        {"action": "subscribe", "appli": "16", "callbackurl": _URL, "comment": "Fluctara"},
        {"action": "list"},
        {"action": "list"},
        {"action": "revoke", "appli": "16", "callbackurl": _URL},
        {"action": "list"},
    ]


def test_rollback_preserves_existing_groups() -> None:
    """Revoke only newly added groups when a later subscription fails."""
    with (
        _loopback(_profiles(4), _OK, {"status": 400}, _OK) as (client, seen),
        pytest.raises(WithingsWebhookError),
    ):
        subscribe(client, "example", _URL, ("1", "4", "44"))
    assert [(form["action"], form.get("appli")) for *_, form in seen] == [
        ("list", None),
        ("subscribe", "1"),
        ("subscribe", "44"),
        ("revoke", "1"),
    ]


def test_partial_revoke_attempts_remaining_groups() -> None:
    """Continue cleanup after a failure and report incomplete removal."""
    with (
        _loopback(_profiles(1, 16), {"status": 500}, _OK) as (client, seen),
        pytest.raises(WithingsWebhookError, match="Incomplete"),
    ):
        unsubscribe(client, "example", _URL, ("1", "16"))
    assert [item[-1]["appli"] for item in seen[1:]] == ["1", "16"]


def test_invalid_categories() -> None:
    """Reject an invalid category before sending credentials."""
    with _loopback() as (client, seen):
        for groups in ((), ("44", "2")):
            with pytest.raises(WithingsWebhookError):
                subscribe(client, "example", _URL, groups)
        assert not seen


def test_invalid_provider_replies() -> None:
    """Do not register against an unknown subscription state or follow redirects."""
    for reply in (
        None,
        "x" * 65536,
        {"status": False},
        {"status": 0},
        {"status": 0, "body": {"profiles": [None]}},
    ):
        with _loopback(reply) as (client, seen):
            with pytest.raises(WithingsWebhookError):
                subscribe(client, "example", _URL, ("1",))
            assert len(seen) == 1
