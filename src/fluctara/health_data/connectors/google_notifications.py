# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Google Health webhook verification
"""Authenticate Google Health pushes and decode change windows without importing data.

See https://developers.google.com/health/notifications and /health/webhooks.
Consumers must bind the health user ID and subscription to current consent and
handle redelivery idempotently. No freshness or replay guarantee is implied.
"""

from __future__ import annotations

import base64
import hmac
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from time import monotonic

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

_KEYSET_URL = "https://www.gstatic.com/googlehealthapi/webhooks/webhooks_public_keyset.json"
# Tink EcdsaPublicKey v0 in Google's canonical protobuf encoding. Field 2
# specifies SHA256, NIST_P256 and DER. Fields 3 and 4 are unsigned coordinates,
# optionally padded with a sign byte by Java's BigInteger.toByteArray().
_KEY = re.compile(
    rb"\x12\x06\x08\x03\x10\x02\x18\x02"
    rb"\x1a(?:\x20|\x21\x00)(.{32})\x22(?:\x20|\x21\x00)(.{32})",
    re.DOTALL,
)


@dataclass(frozen=True)
class GoogleHealthEvent:
    """Physical windows are UTC aware. Civil-only windows have no timezone."""

    health_user_id: str
    subscription_name: str
    operation: str
    data_type: str
    record_id: str | None
    intervals: tuple[tuple[datetime, datetime], ...]


def _text(value: object) -> str:
    """Require a nonblank string without normalising identifiers."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected a nonempty Google Health field")
    return value


def _window(item: dict[str, object]) -> tuple[datetime, datetime]:
    """Prefer physical time when available and retain local civil bounds otherwise."""
    physical = "physicalTimeInterval" in item
    times = item["physicalTimeInterval" if physical else "civilIso8601TimeInterval"]
    if not isinstance(times, dict):
        raise ValueError("Invalid Google Health time interval")
    start = datetime.fromisoformat(_text(times["startTime"]))
    end = datetime.fromisoformat(_text(times["endTime"]))
    zone = UTC if physical else None
    if start.tzinfo != zone or end.tzinfo != zone or end < start:
        raise ValueError("Invalid Google Health time bounds")
    return start, end


def _event(envelope: object) -> GoogleHealthEvent:
    """Decode a single version-one notification."""
    if not isinstance(envelope, dict) or not isinstance(data := envelope["data"], dict):
        raise ValueError("Invalid Google Health envelope")
    if data["version"] != "1" or data["operation"] not in ("UPSERT", "DELETE"):
        raise ValueError("Unsupported Google Health notification")
    windows = data["intervals"]
    if not isinstance(windows, list) or not windows:
        raise ValueError("Missing Google Health windows")
    return GoogleHealthEvent(
        _text(data["healthUserId"]),
        _text(data["clientProvidedSubscriptionName"]),
        data["operation"],
        _text(data["dataType"]),
        _text(data["recordId"]) if "recordId" in data else None,
        tuple(_window(item) for item in windows),
    )


def _keys(keyset: object) -> dict[int, ec.EllipticCurvePublicKey]:
    """Accept only enabled Tink public keys with the documented curve and encoding."""
    if not isinstance(keyset, dict) or not isinstance(keyset["key"], list):
        raise ValueError("Invalid Google Health keyset")
    keys: dict[int, ec.EllipticCurvePublicKey] = {}
    for entry in keyset["key"]:
        if entry["status"] != "ENABLED":
            continue
        data = entry["keyData"]
        key_id = entry["keyId"]
        if (
            entry["outputPrefixType"] != "TINK"
            or data["keyMaterialType"] != "ASYMMETRIC_PUBLIC"
            or data["typeUrl"] != "type.googleapis.com/google.crypto.tink.EcdsaPublicKey"
            or type(key_id) is not int
            or key_id in keys
        ):
            raise ValueError("Unexpected Google Health key metadata")
        match = _KEY.fullmatch(base64.b64decode(_text(data["value"]), validate=True))
        if match is None:
            raise ValueError("Unsupported Google Health public key encoding")
        x, y = match.groups()
        keys[key_id] = ec.EllipticCurvePublicNumbers(
            int.from_bytes(x), int.from_bytes(y), ec.SECP256R1()
        ).public_key()
    if not keys:
        raise ValueError("No enabled Google Health keys")
    return keys


class GoogleHealthWebhook:
    """Reuse one receiver across requests. An explicit trusted keyset pins keys offline.

    Supply the full configured Authorization header as secret. A supplied HTTP client
    must be dedicated to public keys with no credentials and is owned by the caller.
    """

    def __init__(
        self,
        secret: str,
        *,
        keyset: dict[str, object] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        """Validate configuration before accepting deliveries."""
        self._secret = _text(secret).encode()
        self._client = client
        self._lock = Lock()
        self._pinned = keyset is not None
        self._keys = _keys(keyset) if self._pinned else {}
        self._expires = 0.0

    def _key(self, key_id: int) -> ec.EllipticCurvePublicKey:
        """Replace the cache on expiry or when Google rotates to a new key ID."""
        with self._lock:
            if not self._pinned and (monotonic() >= self._expires or key_id not in self._keys):
                try:
                    get = httpx.get if self._client is None else self._client.get
                    response = get(_KEYSET_URL, timeout=2.0, follow_redirects=False)
                    self._keys = _keys(response.raise_for_status().json())
                    self._expires = monotonic() + 3600
                except httpx.HTTPError, ValueError, KeyError, TypeError, RecursionError:
                    raise RuntimeError("Google Health signing keys unavailable") from None
            if key_id not in self._keys:
                raise PermissionError("Unknown Google Health signing key")
            return self._keys[key_id]

    def receive(
        self, body: bytes, authorization: str | None, signature: str | None
    ) -> tuple[GoogleHealthEvent, ...]:
        """Return () for the authorized 200 handshake, or a verified batch for 204.

        Map PermissionError to 401, ValueError to 400 and RuntimeError to 503.
        """
        if not hmac.compare_digest((authorization or "").encode(), self._secret):
            raise PermissionError("Invalid Google Health authorization")
        if not 0 < len(body) <= 1_048_576:
            raise ValueError("Invalid Google Health body size")
        try:
            payload = json.loads(body.decode())
            if payload == {"type": "verification"}:
                return ()
        except ValueError, RecursionError:
            raise ValueError("Invalid Google Health JSON") from None
        try:
            signed = base64.b64decode(signature or "", validate=True)
            if len(signed) <= 5 or signed[0] != 1:
                raise ValueError("Invalid Tink signature")
            key = self._key(int.from_bytes(signed[1:5]))
            key.verify(signed[5:], body, ec.ECDSA(hashes.SHA256()))
        except ValueError, InvalidSignature:
            raise PermissionError("Invalid Google Health signature") from None
        if not isinstance(payload, list) or not payload:
            raise ValueError("Expected Google Health notification batch")
        try:
            return tuple(_event(item) for item in payload)
        except KeyError, TypeError, ValueError:
            raise ValueError("Invalid Google Health event") from None
