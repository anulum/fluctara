# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Oura signed notifications and loopback subscriptions
"""Exercise Oura verification and operator commands with synthetic credentials."""

from __future__ import annotations

import hmac
import json
import runpy
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import time

import pytest

from fluctara.health_data.connectors import oura_notifications as oura

_ENV = {
    "FLUCTARA_OURA_CLIENT_ID": "local-app",
    "FLUCTARA_OURA_CLIENT_SECRET": "synthetic-signing-key",
    "FLUCTARA_OURA_VERIFICATION_TOKEN": "synthetic-verification",
}
_SECRET = _ENV["FLUCTARA_OURA_CLIENT_SECRET"]
_TOKEN = _ENV["FLUCTARA_OURA_VERIFICATION_TOKEN"]
_EVENT = {
    "user_id": "user123",
    "object_id": "12345abc",
    "data_type": "sleep",
    "event_type": "update",
    "event_time": "2026-01-01T08:00:00+01:00",
}
_BODY = json.dumps(_EVENT).encode()


def _sign(stamp: str, body: bytes) -> str:
    """Produce the provider's uppercase digest from the unmodified bytes."""
    return hmac.new(_SECRET.encode(), stamp.encode() + body, "sha256").hexdigest().upper()


def test_challenge() -> None:
    """Require a separate verification token and a bounded nonempty challenge."""
    receiver = oura.OuraWebhook(_SECRET, _TOKEN)
    assert receiver.challenge(_TOKEN, "x-123") == "x-123"
    for token, value in [(None, "x"), (_SECRET, "x"), (_TOKEN, ""), (_TOKEN, "a" * 1025)]:
        with pytest.raises(oura.OuraWebhookError):
            receiver.challenge(token, value)
    with pytest.raises(oura.OuraWebhookError):
        oura.OuraWebhook("", _TOKEN)


@pytest.mark.parametrize("operation", ["create", "update", "delete"])
@pytest.mark.parametrize("kind", ["sleep", "daily_activity"])
def test_event_identity(operation: str, kind: str) -> None:
    """Retries preserve identity across signing times and timezone spellings."""
    receiver = oura.OuraWebhook(_SECRET, _TOKEN)
    expected = oura.OuraEvent("user123", kind, operation, "12345abc", "2026-01-01T07:00:00+00:00")
    for unit, instant in [(1, _EVENT["event_time"]), (1000, "2026-01-01T07:00:00Z")]:
        event = dict(_EVENT, data_type=kind, event_type=operation, event_time=instant)
        body = json.dumps(event).encode()
        stamp = str(int(time() * unit))
        assert receiver.verify(stamp, _sign(stamp, body), body) == expected


def test_authentication_precedes_decoding() -> None:
    """Reject stale, future, malformed, altered and oversized deliveries."""
    receiver = oura.OuraWebhook(_SECRET, _TOKEN)
    now = int(time())
    stamp = str(now)
    signature = _sign(stamp, _BODY)
    for changed in (str(now - 600), str(now + 600), "1.0", "9" * 5000):
        with pytest.raises(oura.OuraWebhookError):
            receiver.verify(changed, _sign(changed, _BODY), _BODY)
    oversized = _BODY.ljust(16385)
    for header, body in [
        (None, _BODY),
        ("é" * 64, _BODY),
        (signature, _BODY + b" "),
        (_sign(str(now - 1), _BODY), _BODY),
        (_sign(stamp, oversized), oversized),
    ]:
        with pytest.raises(oura.OuraWebhookError):
            receiver.verify(stamp, header, body)


def test_signed_invalid_payloads() -> None:
    """An authentic envelope still needs unique fields and supported record types."""
    receiver = oura.OuraWebhook(_SECRET, _TOKEN)
    stamp = str(int(time()))
    invalid = [
        b"[]",
        b"\xff",
        b"[" * 3000,
        _BODY[:-1] + b',"user_id":"other"}',
        json.dumps(dict(_EVENT, event_type="other")).encode(),
        json.dumps(dict(_EVENT, data_type="heartrate")).encode(),
        json.dumps(dict(_EVENT, user_id="")).encode(),
        json.dumps(dict(_EVENT, object_id="../other")).encode(),
        json.dumps(dict(_EVENT, event_time="2026-01-01")).encode(),
    ]
    for body in invalid:
        with pytest.raises(oura.OuraWebhookError, match="Invalid Oura event"):
            receiver.verify(stamp, _sign(stamp, body), body)


_CALLBACK = "https://receiver.example.org/webhook"
_ID = "7a64bfa9-627b-472b-877d-913fb57bd151"
_PATH = "/v2/webhook/subscription"
_METADATA = {
    "id": _ID,
    "data_type": "sleep",
    "event_type": "update",
    "expiration_time": "2026-12-01T01:00:00+00:00",
}
_ROW = dict(_METADATA, callback_url=_CALLBACK, verification_token=_TOKEN)
type Wire = tuple[str, str, str, str, str, bytes]


@contextmanager
def _loopback(status: int, payload: object) -> Iterator[tuple[str, list[Wire]]]:
    """Capture actual app-authenticated HTTP requests on a temporary local port."""
    seen: list[Wire] = []

    class Handler(BaseHTTPRequestHandler):
        """Serve one response shape for each test case."""

        def do_GET(self) -> None:
            """Record headers and payload before returning the configured response."""
            seen.append(
                (
                    self.command,
                    self.path,
                    self.headers["User-Agent"],
                    self.headers["x-client-id"],
                    self.headers["x-client-secret"],
                    self.rfile.read(int(self.headers.get("Content-Length", 0))),
                )
            )
            self.send_response(status)
            self.send_header("Location", "/elsewhere")
            self.end_headers()
            if status != 204:
                self.wfile.write(json.dumps(payload).encode())

        do_PUT = do_POST = do_DELETE = do_GET

        def log_message(self, format: str, *args: object) -> None:
            """Suppress local request logs."""

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", seen
        finally:
            server.shutdown()
            thread.join()


def test_subscription_lifecycle(capsys: pytest.CaptureFixture[str]) -> None:
    """Check every method, URL, credential header and redacted response."""
    cases = [
        (["list"], "GET", _PATH, 200, [_ROW]),
        (["create", _CALLBACK, "sleep", "update"], "POST", _PATH, 201, _ROW),
        (["renew", _ID], "PUT", f"{_PATH}/renew/{_ID}", 200, _ROW),
        (["delete", _ID], "DELETE", f"{_PATH}/{_ID}", 204, None),
    ]
    for args, method, path, status, response in cases:
        with _loopback(status, response) as (origin, seen):
            oura.main(args, env=_ENV, origin=origin)
        assert json.loads(capsys.readouterr().out) == ([] if status == 204 else [_METADATA])
        (request,) = seen
        assert request[:-1] == (method, path, "Fluctara/Oura", "local-app", _SECRET)
        if method == "POST":
            assert json.loads(request[-1]) == {
                "callback_url": _CALLBACK,
                "verification_token": _TOKEN,
                "data_type": "sleep",
                "event_type": "update",
            }
        else:
            assert request[-1] == b""


def test_subscription_errors(capsys: pytest.CaptureFixture[str]) -> None:
    """Reject redirects, malformed responses and unsafe arguments without echoing secrets."""
    payload: object
    for status, payload in [(307, _ENV), (403, _ENV), (200, _ROW), (200, [None]), (200, [{}])]:
        with _loopback(status, payload) as (origin, seen), pytest.raises(SystemExit):
            oura.main(["list"], env=_ENV, origin=origin)
        assert len(seen) == 1
    with _loopback(200, []) as (origin, seen):
        for callback in ("http://example.org", "https://user@example.org", "https://host:0"):
            with pytest.raises(SystemExit):
                oura.main(["create", callback, "sleep", "update"], env=_ENV, origin=origin)
        with pytest.raises(SystemExit):
            oura.main(["list"], env={}, origin=origin)
        assert not seen
    output = capsys.readouterr()
    assert not output.out
    assert _SECRET not in output.err and _TOKEN not in output.err


def test_module_help(capsys: pytest.CaptureFixture[str]) -> None:
    """Run the module entry point with a local help request."""
    previous = sys.argv
    try:
        sys.argv = [oura.__file__, "--help"]
        with pytest.raises(SystemExit) as exit_info:
            runpy.run_path(oura.__file__, run_name="__main__")
        assert exit_info.value.code == 0
        assert "renew" in capsys.readouterr().out
    finally:
        sys.argv = previous
