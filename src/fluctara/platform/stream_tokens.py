# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stream tokens
"""Short-lived HMAC-signed tokens authorising one audio stream render.

The token carries the full render parameters, so the streaming GET endpoint
needs no other input: the URL alone fully determines — and authorises — one
specific protocol render, and the parameters cannot be tampered with without
invalidating the signature. This lets an HTML5 ``<audio>`` element (which
cannot send an ``Authorization`` header) play a protected, long-form session
via a signed URL, mirroring the Bearer scheme in :mod:`fluctara.platform.auth`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any


def create_stream_token(
    secret: str,
    *,
    protocol_id: str,
    duration_s: float | None,
    sample_rate: int,
    bit_depth: int,
    amplitude_scale: float,
    ttl_s: int,
) -> str:
    """Sign a stream token binding the render parameters and an expiry."""
    payload = {
        "pid": protocol_id,
        "dur": duration_s,
        "sr": sample_rate,
        "bd": bit_depth,
        "amp": amplitude_scale,
        "exp": int(time.time()) + ttl_s,
    }
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_stream_token(token: str, secret: str) -> dict[str, Any] | None:
    """Return the render parameters for a valid, unexpired token, else ``None``."""
    parts = token.split(".")
    if len(parts) != 2:
        return None
    payload_b64, sig = parts
    expected = hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    padding = 4 - len(payload_b64) % 4
    if padding != 4:
        payload_b64 += "=" * padding
    try:
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
    except (ValueError, TypeError):
        # ValueError covers json.JSONDecodeError and base64 binascii.Error.
        return None
    # A signed-but-non-object payload (a bare number, string, list or null) is
    # rejected rather than raising AttributeError on ``.get`` — mirroring the
    # defensive check in :func:`fluctara.platform.auth.verify_token`.
    if not isinstance(payload, dict):
        return None
    if payload.get("exp", 0) < time.time():
        return None
    try:
        return {
            "protocol_id": str(payload["pid"]),
            "duration_s": None if payload["dur"] is None else float(payload["dur"]),
            "sample_rate": int(payload["sr"]),
            "bit_depth": int(payload["bd"]),
            "amplitude_scale": float(payload["amp"]),
            "exp": int(payload["exp"]),
        }
    except (KeyError, TypeError, ValueError):
        return None
