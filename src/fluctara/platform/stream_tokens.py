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
import re
import time
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

# HKDF-SHA256 domain separation for the stream-token HMAC. ``info`` is this
# exact byte string. The salt is this exact byte string. Neither value is a
# rotation id: a token signed with the raw configured secret is refused.
STREAM_TOKEN_HKDF_INFO = b"fluctara-stream-token-hmac-v1"
STREAM_TOKEN_HKDF_SALT = b"fluctara-stream-token-hkdf-salt-v1"
_SIGNATURE = re.compile(r"^[0-9a-f]{64}$")
INVALID_STREAM_TOKEN_MESSAGE = "Invalid or expired stream token"
RETIRED_STREAM_TOKEN_MESSAGE = (
    "Stream token was signed with the previous key and is no longer accepted. "
    "Request a new stream token."
)


class RetiredStreamToken(Exception):
    """The token matches the retired raw-secret HMAC and is refused."""

    def __init__(self) -> None:
        """Carry the fixed message that tells the client to request a new token."""
        super().__init__(RETIRED_STREAM_TOKEN_MESSAGE)


def stream_token_hmac_key(secret: str) -> bytes:
    """Return the HMAC key derived from the configured stream secret.

    ``secret`` is input key material. It is the dedicated stream-token secret
    when one is configured, otherwise the Bearer secret. It is not the HMAC key.
    """
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=STREAM_TOKEN_HKDF_SALT,
        info=STREAM_TOKEN_HKDF_INFO,
    ).derive(secret.encode())


def create_stream_token(
    secret: str,
    *,
    protocol_id: str,
    duration_s: float | None,
    sample_rate: int,
    bit_depth: int,
    amplitude_scale: float,
    ttl_s: int,
    user_id: str | None = None,
    admission_id: str | None = None,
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
    if user_id is not None:
        payload["uid"] = user_id
        payload["admission"] = admission_id
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(stream_token_hmac_key(secret), payload_b64.encode(), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_stream_token(token: str, secret: str) -> dict[str, Any] | None:
    """Return the render parameters for a valid, unexpired token, else ``None``.

    Parameters
    ----------
    token : str
        Credential presented for stream access.
    secret : str
        Key for authenticating stream tokens.

    Returns
    -------
    dict[str, Any] | None
        Verified claims, or ``None`` for an invalid stream token.

    Raises
    ------
    RetiredStreamToken
        The signature matches the retired raw-secret HMAC. The token is refused.
    """
    parts = token.split(".")
    if len(parts) != 2:
        return None
    payload_b64, sig = parts
    # compare_digest rejects a non-ASCII str with TypeError. A signature that is
    # not 64 lowercase hex characters is simply invalid.
    if _SIGNATURE.fullmatch(sig) is None:
        return None
    signed = payload_b64.encode()
    expected = hmac.new(stream_token_hmac_key(secret), signed, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        retired = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig, retired):
            raise RetiredStreamToken
        return None
    padding = 4 - len(payload_b64) % 4
    if padding != 4:
        payload_b64 += "=" * padding
    try:
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
    except ValueError, TypeError:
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
        result = {
            "protocol_id": str(payload["pid"]),
            "duration_s": None if payload["dur"] is None else float(payload["dur"]),
            "sample_rate": int(payload["sr"]),
            "bit_depth": int(payload["bd"]),
            "amplitude_scale": float(payload["amp"]),
            "exp": int(payload["exp"]),
        }
        if "uid" in payload:
            if not isinstance(payload["uid"], str) or not payload["uid"]:
                return None
            admission = payload.get("admission")
            if admission is not None and (not isinstance(admission, str) or not admission):
                return None
            result["user_id"] = payload["uid"]
            result["admission_id"] = admission
        return result
    except KeyError, TypeError, ValueError:
        return None
