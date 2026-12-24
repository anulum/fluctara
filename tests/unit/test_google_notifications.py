# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Google Health notification protocol tests
"""Verify real ECDSA signatures and rotation over local HTTP without provider access."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from threading import Thread

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from fluctara.health_data.connectors.google_notifications import (
    GoogleHealthEvent,
    GoogleHealthWebhook,
)
from tests.google_health_support import public_entry, sign_notice

_AUTH = "Bearer synthetic"
_DATA = {
    "version": "1",
    "clientProvidedSubscriptionName": "test-sub",
    "healthUserId": "local-id",
    "operation": "UPSERT",
    "dataType": "steps",
    "intervals": [
        {
            "physicalTimeInterval": {
                "startTime": "2026-03-08T12:00:00Z",
                "endTime": "2026-03-08T13:00:00Z",
            }
        }
    ],
}
_BODY = json.dumps([{"data": _DATA}]).encode()


def test_handshake_requires_exact_authorization() -> None:
    """Only the authorized challenge succeeds without a signature."""
    webhook = GoogleHealthWebhook(_AUTH)
    body = b'{"type": "verification"}'
    assert webhook.receive(body, _AUTH, None) == ()
    for header in (None, "", "synthetic", _AUTH + " "):
        with pytest.raises(PermissionError):
            webhook.receive(body, header, None)
    with pytest.raises(PermissionError):
        webhook.receive(b'{"type":"verification","data":[]}', _AUTH, None)
    for malformed in (b"", b"[", b" " * 1_048_577):
        with pytest.raises(ValueError):
            webhook.receive(malformed, _AUTH, None)


def test_signed_batch_and_tampering() -> None:
    """Preserve civil-only windows and record deletes, reject any byte change."""
    private = ec.generate_private_key(ec.SECP256R1())
    webhook = GoogleHealthWebhook(_AUTH, keyset={"key": [public_entry(private, 500)]})
    deletion = dict(
        _DATA,
        operation="DELETE",
        recordId="rec",
        intervals=[
            {
                "civilIso8601TimeInterval": {
                    "startTime": "2026-03-08T00:00:00",
                    "endTime": "2026-03-09T00:00:00",
                }
            }
        ],
    )
    body = json.dumps([{"data": _DATA}, {"data": deletion}]).encode()
    signature = sign_notice(private, body)
    assert webhook.receive(body, _AUTH, signature) == (
        GoogleHealthEvent(
            "local-id",
            "test-sub",
            "UPSERT",
            "steps",
            None,
            ((datetime(2026, 3, 8, 12, tzinfo=UTC), datetime(2026, 3, 8, 13, tzinfo=UTC)),),
        ),
        GoogleHealthEvent(
            "local-id",
            "test-sub",
            "DELETE",
            "steps",
            "rec",
            ((datetime(2026, 3, 8), datetime(2026, 3, 9)),),
        ),
    )
    with pytest.raises(PermissionError):
        webhook.receive(body + b" ", _AUTH, signature)
    for invalid in (None, "!", "AAAA", "AAAAAAAA", sign_notice(private, body, 501)):
        with pytest.raises(PermissionError):
            webhook.receive(body, _AUTH, invalid)


def test_malformed_signed_batch_is_rejected_atomically() -> None:
    """Never return a valid prefix of a malformed batch."""
    private = ec.generate_private_key(ec.SECP256R1())
    webhook = GoogleHealthWebhook(_AUTH, keyset={"key": [public_entry(private, 500)]})
    for payload in (
        [],
        {},
        [None],
        [{"data": None}],
        [{}],
        *(
            [{"data": _DATA}, {"data": dict(_DATA, **change)}]
            for change in (
                {"operation": "READ"},
                {"version": "2"},
                {"healthUserId": " "},
                {"intervals": list[dict[str, object]]()},
                {"intervals": [{"physicalTimeInterval": None}]},
                {
                    "intervals": [
                        {
                            "physicalTimeInterval": {
                                "startTime": "2026-03-09T00:00:00Z",
                                "endTime": "2026-03-08T00:00:00Z",
                            }
                        }
                    ]
                },
            )
        ),
    ):
        body = json.dumps(payload).encode()
        with pytest.raises(ValueError):
            webhook.receive(body, _AUTH, sign_notice(private, body))


def test_invalid_trust_material() -> None:
    """Do not use disabled, duplicated, unknown or malformed keys."""
    entry = public_entry(ec.generate_private_key(ec.SECP256R1()), 500)
    data = entry["keyData"]
    assert isinstance(data, dict)
    for keys in (
        None,
        [{"status": "DISABLED"}],
        [entry, entry],
        [dict(entry, outputPrefixType="RAW")],
        [dict(entry, keyData=dict(data, value="AAAA"))],
    ):
        with pytest.raises(ValueError):
            GoogleHealthWebhook(_AUTH, keyset={"key": keys})


def test_key_rotation(tmp_path: Path) -> None:
    """Serve real keysets, exercise the cache, retire old keys and fail closed on 404."""
    first = ec.generate_private_key(ec.SECP256R1())
    second = ec.generate_private_key(ec.SECP256R1())
    path = tmp_path / "keys.json"
    path.write_text(json.dumps({"key": [public_entry(first, 500)]}))
    handler = partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    with HTTPServer(("127.0.0.1", 0), handler) as server:

        def route(request: httpx.Request) -> None:
            """Send only the expected key request to the local fixture directory."""
            assert str(request.url) == (
                "https://www.gstatic.com/googlehealthapi/webhooks/webhooks_public_keyset.json"
            )
            request.url = httpx.URL(f"http://127.0.0.1:{server.server_port}/keys.json")

        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            with httpx.Client(event_hooks={"request": [route]}, trust_env=False) as client:
                webhook = GoogleHealthWebhook(_AUTH, client=client)
                old = sign_notice(first, _BODY)
                new = sign_notice(second, _BODY, 501)
                events = webhook.receive(_BODY, _AUTH, old)
                assert events[0].health_user_id == "local-id"
                path.write_text(json.dumps({"key": [public_entry(second, 501)]}))
                assert webhook.receive(_BODY, _AUTH, old) == events
                assert webhook.receive(_BODY, _AUTH, new) == events
                with pytest.raises(PermissionError):
                    webhook.receive(_BODY, _AUTH, old)
                path.unlink()
                with pytest.raises(RuntimeError):
                    webhook.receive(_BODY, _AUTH, old)
        finally:
            server.shutdown()
            thread.join()
