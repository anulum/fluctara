# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar AccessLink notification protocol tests
"""Exercise signed AccessLink messages and registration over local HTTP."""

from __future__ import annotations

import base64
import hmac
import json
import runpy
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from fluctara.health_data.connectors import polar_notifications as polar

_KEY = "synthetic-signing-key"
_STAMP = "2026-03-01T14:02:01+01:00"
_UTC = "2026-03-01T13:02:01+00:00"
_SLEEP = {"event": "SLEEP", "timestamp": _STAMP, "date": "2026-03-01", "user_id": 475}
_BODY = json.dumps(_SLEEP).encode()
_PING = b'{"timestamp":"2019-01-11T08:25:10.02Z","event":"PING"}'


def _headers(kind: str, body: bytes) -> dict[str, str]:
    """Sign exactly the bytes sent on the wire."""
    return {
        "Polar-Webhook-Event": kind,
        "Polar-Webhook-Signature": hmac.new(_KEY.encode(), body, "sha256").hexdigest(),
    }


def test_registration_ping() -> None:
    """Acknowledge only an inert PING before the key exists, then authenticate it."""
    headers = _headers("PING", _PING)
    assert polar.verify_polar_event(_PING, headers, "") is None
    assert polar.verify_polar_event(_PING, headers, _KEY) is None
    with pytest.raises(polar.PolarWebhookError):
        polar.verify_polar_event(_PING, headers, "different-key")
    with pytest.raises(polar.PolarWebhookError):
        polar.verify_polar_event(_BODY, _headers("SLEEP", _BODY), "")
    for body in (_BODY, _PING[:-1] + b',"user_id":475}', b'{"event":"PING"}'):
        with pytest.raises(polar.PolarWebhookError):
            polar.verify_polar_event(body, _headers("PING", body), "")


def test_signed_tracker_events() -> None:
    """Keep the date or exercise identifier without using URLs in the message."""
    body = _BODY.ljust(16384)
    headers = {k.lower(): v for k, v in _headers("SLEEP", body).items()}
    assert polar.verify_polar_event(body, headers, _KEY) == polar.PolarEvent(
        "475", "SLEEP", "2026-03-01", _UTC, None
    )
    exercise = {
        "event": "EXERCISE",
        "user_id": 475,
        "entity_id": "aQlC83",
        "timestamp": _STAMP,
        "url": "https://untrusted.invalid/ignored",
    }
    body = json.dumps(exercise, indent=2).encode()
    event = polar.verify_polar_event(body, _headers("EXERCISE", body), _KEY)
    assert event == polar.PolarEvent("475", "EXERCISE", None, _UTC, "aQlC83")


def test_signature_boundary() -> None:
    """Reject absent, repeated and inconsistent headers or altered request bytes."""
    headers = _headers("SLEEP", _BODY)
    for supplied in (
        {},
        {"Polar-Webhook-Event": "SLEEP"},
        {**headers, "polar-webhook-signature": "a" * 64},
        {**headers, "Polar-Webhook-Signature": "not-hex"},
        {**headers, "Polar-Webhook-Event": "EXERCISE"},
    ):
        with pytest.raises(polar.PolarWebhookError):
            polar.verify_polar_event(_BODY, supplied, _KEY)
    with pytest.raises(polar.PolarWebhookError):
        polar.verify_polar_event(_BODY + b" ", headers, _KEY)
    large = _BODY.ljust(16385)
    with pytest.raises(polar.PolarWebhookError):
        polar.verify_polar_event(large, _headers("SLEEP", large), _KEY)


def test_signed_invalid_events() -> None:
    """Reject unsupported, ambiguous or malformed data even with a valid signature."""
    for body in (
        b"[]",
        b"\xff",
        b"[" * 3000,
        _BODY[:-1] + b',"user_id":476}',
        json.dumps(dict(_SLEEP, date="2026-02-29")).encode(),
        json.dumps(dict(_SLEEP, timestamp="2026-03-01")).encode(),
        json.dumps(dict(_SLEEP, user_id=True)).encode(),
        json.dumps(dict(_SLEEP, user_id=2**63)).encode(),
    ):
        with pytest.raises(polar.PolarWebhookError):
            polar.verify_polar_event(body, _headers("SLEEP", body), _KEY)
    for kind in ("EXERCISE", "CONTINUOUS_HEART_RATE", "ACTIVITY_SUMMARY"):
        body = json.dumps(dict(_SLEEP, event=kind)).encode()
        with pytest.raises(polar.PolarWebhookError):
            polar.verify_polar_event(body, _headers(kind, body), _KEY)


_ENV = {
    "FLUCTARA_POLAR_CLIENT_ID": "app-id",
    "FLUCTARA_POLAR_CLIENT_SECRET": "synthetic-client-secret",
}
_AUTH = "Basic " + base64.b64encode(b"app-id:synthetic-client-secret").decode()
_URL = "https://example.org/receive"
_PATH = "/v3/webhooks"
_INFO = {"id": "abdf33", "active": True, "events": ["SLEEP", "EXERCISE"]}
_ROW = dict(_INFO, url=_URL, signature_secret_key=_KEY)
type Wire = tuple[str, str, str, bytes]


@contextmanager
def _loopback(status: int, payload: object) -> Iterator[tuple[str, list[Wire]]]:
    """Record the Basic-authenticated API exchange without contacting Polar."""
    seen: list[Wire] = []

    class Handler(BaseHTTPRequestHandler):
        """Serve a single response shape from a local listener."""

        def do_GET(self) -> None:
            """Capture request data and provide a redirect target to detect retries."""
            seen.append(
                (
                    self.command,
                    self.path,
                    self.headers["Authorization"],
                    self.rfile.read(int(self.headers.get("Content-Length", 0))),
                )
            )
            self.send_response(status)
            self.send_header("Location", "/unexpected")
            self.end_headers()
            if payload is not None:
                self.wfile.write(json.dumps(payload).encode())

        do_DELETE = do_POST = do_GET

        def log_message(self, format: str, *args: object) -> None:
            """Suppress local request logging."""

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", seen
        finally:
            server.shutdown()
            thread.join()


def test_registration_key_custody(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Write the key once in a private file, never to stdout or an existing path."""
    key = tmp_path / "polar.key"
    args = ["create", _URL, str(key)]
    with _loopback(201, {"data": _ROW}) as (origin, seen):
        polar.main(args, env=_ENV, origin=origin)
        with pytest.raises(SystemExit):
            polar.main(args, env=_ENV, origin=origin)
    (request,) = seen
    assert request[:3] == ("POST", _PATH, _AUTH)
    assert json.loads(request[-1]) == {"url": _URL, "events": _INFO["events"]}
    assert key.read_text() == _KEY
    assert key.stat().st_mode & 0o777 == 0o600
    output = capsys.readouterr()
    assert json.loads(output.out) == {"id": _INFO["id"]}
    assert _KEY not in output.err and _ENV["FLUCTARA_POLAR_CLIENT_SECRET"] not in output.err


def test_other_operations(capsys: pytest.CaptureFixture[str]) -> None:
    """Check the documented status, method and target for each remaining operation."""
    with _loopback(200, {"data": [_ROW]}) as (origin, seen):
        polar.main(["list"], env=_ENV, origin=origin)
    assert seen == [("GET", _PATH, _AUTH, b"")]
    assert json.loads(capsys.readouterr().out) == [_INFO]
    for action in ("activate", "deactivate"):
        with _loopback(200, None) as (origin, seen):
            polar.main([action], env=_ENV, origin=origin)
        assert seen == [("POST", f"{_PATH}/{action}", _AUTH, b"")]
        assert json.loads(capsys.readouterr().out) == {"action": action}
    with _loopback(204, None) as (origin, seen):
        polar.main(["delete", "abdf33"], env=_ENV, origin=origin)
    assert seen == [("DELETE", _PATH + "/abdf33", _AUTH, b"")]
    assert json.loads(capsys.readouterr().out) == {"action": "delete"}


def test_registration_failure(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Reject invalid input before registration and remove unused key reservations."""
    key = tmp_path / "unused"
    with _loopback(201, {"data": _ROW}) as (origin, seen):
        for args in (
            ["create", "http://example.org/", str(key)],
            ["create", "https://user@example.org/", str(key)],
            ["create", _URL, str(key), "PING"],
            ["delete", "../other"],
        ):
            with pytest.raises(SystemExit):
                polar.main(args, env=_ENV, origin=origin)
        assert not seen
    reply: object
    for status, reply in [(409, _ENV), (201, {"data": []}), (201, {"data": {}})]:
        with _loopback(status, reply) as (origin, seen), pytest.raises(SystemExit):
            polar.main(["create", _URL, str(key), "SLEEP"], env=_ENV, origin=origin)
        assert len(seen) == 1 and not key.exists()
    assert _ENV["FLUCTARA_POLAR_CLIENT_SECRET"] not in capsys.readouterr().err


def test_malformed_list() -> None:
    """Never follow a redirect or echo unexpected response fields."""
    payload: object
    for status, payload in [
        (307, _ENV),
        (200, "x" * 65536),
        (200, []),
        (200, {}),
        (200, {"data": [None]}),
        (200, {"data": [{"active": False}]}),
    ]:
        with _loopback(status, payload) as (origin, seen), pytest.raises(SystemExit):
            polar.main(["list"], env=_ENV, origin=origin)
        assert len(seen) == 1


def test_module_help(capsys: pytest.CaptureFixture[str]) -> None:
    """Exercise the installed module entry point without needing credentials."""
    previous = sys.argv
    try:
        sys.argv = [polar.__file__, "--help"]
        with pytest.raises(SystemExit) as exit_info:
            runpy.run_path(polar.__file__, run_name="__main__")
        assert exit_info.value.code == 0
        assert "activate" in capsys.readouterr().out
    finally:
        sys.argv = previous
