# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth
"""HMAC-signed token creation and verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any

_EPHEMERAL_SECRET: str | None = None


def get_auth_secret() -> str:
    """The single auth-signing secret for the whole process.

    Returns ``FLUCTARA_AUTH_SECRET`` when set; otherwise one process-wide
    ephemeral secret generated on first use. Because token minting
    (login/register) and token verification (the auth middleware) both call
    this, they always agree on the key — even with the env var unset in dev
    (where tokens simply do not survive a restart).
    """
    global _EPHEMERAL_SECRET
    env = os.environ.get("FLUCTARA_AUTH_SECRET")
    if env:
        return env
    if _EPHEMERAL_SECRET is None:
        _EPHEMERAL_SECRET = secrets.token_hex(32)
    return _EPHEMERAL_SECRET


def create_token(user_id: str, secret: str, ttl_s: int = 86400) -> str:
    payload = {"sub": user_id, "exp": int(time.time()) + ttl_s}
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_token(token: str, secret: str) -> dict[str, Any] | None:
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
    if not isinstance(payload, dict):
        return None
    sub = payload.get("sub")
    exp = payload.get("exp")
    # A signed-but-malformed payload (missing/wrong-typed claims) is rejected as
    # invalid (→ 401), never raised as a KeyError (→ 500).
    if not isinstance(sub, str) or not isinstance(exp, int | float):
        return None
    if exp < time.time():
        return None
    return {"user_id": sub, "exp": exp}
