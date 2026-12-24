# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WHOOP v2 webhook protocol tests
"""Sign synthetic deliveries and exercise the public WHOOP receiver."""

from __future__ import annotations

import base64
import hmac
import json
from time import time

import pytest

from fluctara.health_data.connectors.whoop_notifications import (
    WhoopEvent,
    WhoopWebhook,
    WhoopWebhookError,
)

_SECRET = "local-signing-example"
_ID = "550e8400-e29b-41d4-a716-446655440000"
_TRACE = "e369c784-5100-49e8-8098-75d35c47b31b"
_EVENT: dict[str, object] = {
    "user_id": 456,
    "id": _ID,
    "type": "sleep.updated",
    "trace_id": _TRACE,
}
_BODY = json.dumps(_EVENT).encode()


def _sign(stamp: str, body: bytes) -> str:
    """Generate the Base64 signature from the timestamp and exact request bytes."""
    mac = hmac.new(_SECRET.encode(), digestmod="sha256")
    mac.update(stamp.encode())
    mac.update(body)
    return base64.b64encode(mac.digest()).decode()


@pytest.mark.parametrize("kind", ["sleep", "workout", "recovery"])
@pytest.mark.parametrize("action", ["updated", "deleted"])
def test_v2_events(kind: str, action: str) -> None:
    """Preserve the trace and resource on retries, including recovery sleep UUIDs."""
    receiver = WhoopWebhook(_SECRET)
    event_type = f"{kind}.{action}"
    body = json.dumps(dict(_EVENT, type=event_type, id=_ID.upper()), indent=2).encode()
    expected = WhoopEvent("456", kind, event_type, _ID, _TRACE)
    now = int(time() * 1000)
    for stamp in (str(now), str(now - 5000)):
        assert receiver.verify(stamp, _sign(stamp, body), body) == expected


def test_delivery_limits() -> None:
    """Require a fresh millisecond timestamp, bounded payload and usable secret."""
    with pytest.raises(WhoopWebhookError):
        WhoopWebhook("")
    receiver = WhoopWebhook(_SECRET)
    now = int(time() * 1000)
    stamp = str(now)
    for value in (str(now // 1000), str(now + 600_000), str(now - 600_000), "0" * 1000):
        with pytest.raises(WhoopWebhookError):
            receiver.verify(value, _sign(value, _BODY), _BODY)
    with pytest.raises(WhoopWebhookError):
        receiver.verify(None, _sign(stamp, _BODY), _BODY)
    limit = _BODY.ljust(16384)
    assert receiver.verify(stamp, _sign(stamp, limit), limit).trace_id == _TRACE
    oversized = limit + b" "
    with pytest.raises(WhoopWebhookError):
        receiver.verify(stamp, _sign(stamp, oversized), oversized)


def test_signature_binds_timestamp_and_body() -> None:
    """Reject altered bytes, changed timestamps and invalid Base64 encodings."""
    receiver = WhoopWebhook(_SECRET)
    now = int(time() * 1000)
    stamp = str(now)
    signature = _sign(stamp, _BODY)
    for supplied in (None, "é" * 44, signature[:-1], _sign(str(now - 1), _BODY)):
        with pytest.raises(WhoopWebhookError):
            receiver.verify(stamp, supplied, _BODY)
    with pytest.raises(WhoopWebhookError):
        receiver.verify(stamp, signature, _BODY + b" ")


def test_signed_invalid_events() -> None:
    """Reject ambiguous JSON, legacy IDs and malformed v2 fields after authentication."""
    receiver = WhoopWebhook(_SECRET)
    stamp = str(int(time() * 1000))
    invalid = [
        b"[]",
        b"\xff",
        b"[" * 3000,
        _BODY[:-1] + b',"user_id":789}',
        json.dumps(dict(_EVENT, id=10235)).encode(),
        json.dumps(dict(_EVENT, id="a" * 36)).encode(),
        json.dumps(dict(_EVENT, id="-" + _ID.replace("-", "", 1))).encode(),
        json.dumps(dict(_EVENT, user_id=True)).encode(),
        json.dumps(dict(_EVENT, user_id="456")).encode(),
        json.dumps(dict(_EVENT, user_id=0)).encode(),
        json.dumps(dict(_EVENT, user_id=2**63)).encode(),
        json.dumps(dict(_EVENT, type="recovery.created")).encode(),
        json.dumps(dict(_EVENT, type="cycle.updated")).encode(),
        json.dumps(dict(_EVENT, trace_id="")).encode(),
        json.dumps(dict(_EVENT, trace_id="x" * 257)).encode(),
    ]
    for body in invalid:
        with pytest.raises(WhoopWebhookError, match="Invalid WHOOP event"):
            receiver.verify(stamp, _sign(stamp, body), body)
