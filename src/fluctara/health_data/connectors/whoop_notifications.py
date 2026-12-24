# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WHOOP v2 webhook verification
"""Authenticate WHOOP change notifications before consent and replay checks.

Register a unique HTTPS URL for the app in the WHOOP Developer Dashboard
and select model v2. WHOOP sends all six event types to that URL.
See https://developer.whoop.com/docs/developing/webhooks/.
"""

from __future__ import annotations

import base64
import hmac
import json
import re
from dataclasses import dataclass
from time import time


class WhoopWebhookError(ValueError):
    """Reject a delivery without exposing credentials or health identifiers."""


@dataclass(frozen=True, repr=False)
class WhoopEvent:
    """Keep the full event type and the associated sleep UUID for recovery events."""

    health_user_id: str
    data_type: str
    event_type: str
    object_id: str
    trace_id: str


def _field(value: object, pattern: str) -> str:
    """Require a bounded string matching the complete wire format."""
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise WhoopWebhookError("Invalid WHOOP field")
    return value


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Prevent ambiguous event routing through duplicate JSON keys."""
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise WhoopWebhookError("Duplicate WHOOP field")
    return fields


def _event(data: object) -> WhoopEvent:
    """Require a positive int64 account and v2 resource UUID for all six events."""
    if not isinstance(data, dict):
        raise WhoopWebhookError("Invalid WHOOP payload")
    user = data.get("user_id")
    if type(user) is not int or not 0 < user < 2**63:
        raise WhoopWebhookError("Invalid WHOOP account")
    kind = _field(data.get("type"), r"(sleep|workout|recovery)\.(updated|deleted)")
    identifier = _field(data.get("id"), r"(?i)[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}")
    trace = _field(data.get("trace_id"), r"[!-~]{1,256}")
    return WhoopEvent(str(user), kind.partition(".")[0], kind, identifier.lower(), trace)


class WhoopWebhook:
    """Verify WHOOP's timestamped HMAC against the original request body."""

    def __init__(self, client_secret: str) -> None:
        """Bind a single app's client secret to the receiver."""
        self._key = _field(client_secret, r"[!-~]{1,1024}").encode()

    def verify(self, timestamp: str | None, signature: str | None, body: bytes) -> WhoopEvent:
        """Check the five-minute delivery window and signature before parsing JSON."""
        stamp = _field(timestamp, r"[0-9]{13}")
        if len(body) > 16384 or abs(time() * 1000 - int(stamp)) > 300_000:
            raise WhoopWebhookError("Invalid WHOOP delivery")
        supplied = _field(signature, r"[A-Za-z0-9+/]{43}=")
        digest = hmac.digest(self._key, stamp.encode() + body, "sha256")
        if not hmac.compare_digest(base64.b64encode(digest), supplied.encode()):
            raise WhoopWebhookError("Invalid WHOOP signature")
        try:
            return _event(json.loads(body.decode(), object_pairs_hook=_unique))
        except ValueError, RecursionError:
            pass
        raise WhoopWebhookError("Invalid WHOOP event")
