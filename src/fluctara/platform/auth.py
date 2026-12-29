# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth
"""Auth token creation and verification across the Ed25519 migration."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import secrets
import threading
import time
from typing import Any

from fluctara.config import auth_secret as _configured_auth_secret

_EPHEMERAL_SECRET: str | None = None
_ephemeral_secret_lock = threading.Lock()


def _reject_non_finite_json(value: str) -> None:
    """Reject the non-standard JSON NaN and infinity constants."""
    raise ValueError(f"non-finite JSON number {value!r} is forbidden")


def get_auth_secret() -> str:
    """Return the shared legacy-token and MFA-encryption secret for the process.

    Returns ``FLUCTARA_AUTH_SECRET`` when set; otherwise one process-wide
    ephemeral secret generated on first use. During the migration window,
    HMAC token minting and verification agree on this key when Ed25519 is not
    configured. MFA secret sealing also derives from it, so production keeps
    this value explicit even after asymmetric token signing is enabled.

    Returns
    -------
    str
        Stable configured or process-ephemeral auth secret.
    """
    global _EPHEMERAL_SECRET
    env = _configured_auth_secret()
    if env:
        return env
    with _ephemeral_secret_lock:
        if _EPHEMERAL_SECRET is None:
            _EPHEMERAL_SECRET = secrets.token_hex(32)
        return _EPHEMERAL_SECRET


# Short-lived access tokens (minutes) paired with long-lived, rotating refresh
# tokens limit session risk: a stolen access token expires fast, and refresh
# tokens live server-side so they can be revoked.
ACCESS_TTL_S = 900  # 15 minutes
REFRESH_TTL_S = 30 * 86400  # 30 days

# httpOnly cookie names. The access/refresh cookies are httpOnly (JS cannot read
# them → not exposed to XSS); the CSRF cookie is deliberately readable so the SPA
# can echo it back in a header (double-submit CSRF defence for cookie auth).
ACCESS_COOKIE = "fl_access"
REFRESH_COOKIE = "fl_refresh"
CSRF_COOKIE = "fl_csrf"


def create_token(
    user_id: str,
    secret: str,
    ttl_s: int = 86400,
    token_type: str = "access",
    security_epoch: int = 0,
    jti: str | None = None,
) -> str:
    """Mint an Ed25519 token, or a legacy HMAC token before activation.

    Parameters
    ----------
    user_id : str
        Subject identifier written to the signed payload.
    secret : str
        HMAC secret used only when no Ed25519 private key is configured.
    ttl_s : int
        Lifetime in seconds from the current wall-clock time.
    token_type : str
        Exact purpose claim, normally ``access`` or ``mfa``.
    security_epoch : int
        Account identity epoch; old tokens fail after a verified identity change.
    jti : str | None
        Unique identifier for this token.

    Returns
    -------
    str
        Compact signed token.

    Raises
    ------
    ValueError
        If the signed payload cannot be represented within format limits.

    Notes
    -----
    ``TokenSigningConfigurationError`` — If asymmetric signing configuration is
    malformed.

    ``RuntimeError`` — If the legacy-HMAC migration flag is not a recognised
    boolean.
    """
    from fluctara.platform.token_signing import load_token_signing_settings, sign_payload

    if security_epoch < 0:
        raise ValueError("security_epoch must not be negative")
    payload: dict[str, Any] = {
        "sub": user_id,
        "exp": int(time.time()) + ttl_s,
        "typ": token_type,
        "epoch": security_epoch,
    }
    if jti is not None:
        if not isinstance(jti, str) or not jti.strip():
            raise ValueError("jti must be a non-empty string")
        payload["jti"] = jti
    settings = load_token_signing_settings()
    if settings.signing_enabled:
        return sign_payload(payload, settings)
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def new_refresh_token() -> str:
    """Return a high-entropy opaque refresh token (stored server-side, hashed)."""
    return secrets.token_urlsafe(32)


def hash_refresh(raw: str) -> str:
    """Return the SHA-256 digest of a refresh token.

    The database stores only the digest of the random 256-bit token.
    """
    return hashlib.sha256(raw.encode()).hexdigest()


def new_csrf_token() -> str:
    """Return a random CSRF token for the double-submit cookie pattern."""
    return secrets.token_urlsafe(24)


def verify_token(
    token: str, secret: str, expected_type: str | None = None
) -> dict[str, Any] | None:
    """Verify an Ed25519 or migration-window HMAC token.

    ``expected_type`` closes token-type confusion: a token minted for one purpose
    (e.g. the short-lived ``mfa`` password-step challenge) must not be accepted
    where a full ``access`` session is required. Session consumers pass
    ``expected_type="access"``; the MFA challenge check passes ``"mfa"``. When it
    is ``None`` the type is unconstrained (the caller inspects ``typ`` itself).

    Parameters
    ----------
    token : str
        Compact token received from a request.
    secret : str
        Shared secret for legacy two-part HMAC verification.
    expected_type : str | None
        Required exact purpose claim, or ``None`` to leave it unconstrained.

    Returns
    -------
    dict[str, Any] | None
        Normalised ``user_id``, ``exp``, and ``typ`` claims when valid;
        otherwise ``None``.

    Notes
    -----
    ``TokenSigningConfigurationError`` — If asymmetric verification configuration is
    malformed.

    ``RuntimeError`` — If the legacy-HMAC migration flag is not a recognised
    boolean.
    """
    from fluctara.platform.token_signing import load_token_signing_settings, verify_payload

    parts = token.split(".")
    settings = load_token_signing_settings()
    is_v2 = len(parts) == 3
    if is_v2:
        payload = verify_payload(token, settings)
        if payload is None:
            return None
    elif len(parts) == 2 and settings.accept_legacy_hmac:
        payload_b64, sig = parts
        expected = hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        padding = 4 - len(payload_b64) % 4
        if padding != 4:
            payload_b64 += "=" * padding
        try:
            payload = json.loads(
                base64.urlsafe_b64decode(payload_b64),
                parse_constant=_reject_non_finite_json,
            )
        except ValueError, TypeError:
            # ValueError covers json.JSONDecodeError and base64 binascii.Error.
            return None
    else:
        return None
    if not isinstance(payload, dict):
        return None
    sub = payload.get("sub")
    exp = payload.get("exp")
    # A signed-but-malformed payload (missing/wrong-typed claims) is rejected as
    # invalid (→ 401), never raised as a KeyError (→ 500).
    if (
        not isinstance(sub, str)
        or isinstance(exp, bool)
        or not isinstance(exp, int | float)
        or (isinstance(exp, float) and not math.isfinite(exp))
    ):
        return None
    if exp < time.time():
        return None
    typ = payload.get("typ")
    if is_v2 and not isinstance(typ, str):
        return None
    typ_str = typ if isinstance(typ, str) else "access"
    epoch = payload.get("epoch", 0)
    if isinstance(epoch, bool) or not isinstance(epoch, int) or epoch < 0:
        return None
    # A token minted for a different purpose must not satisfy a typed request.
    if expected_type is not None and typ_str != expected_type:
        return None
    jti_val = payload.get("jti")
    if jti_val is not None and (not isinstance(jti_val, str) or not jti_val.strip()):
        return None
    claims: dict[str, Any] = {"user_id": sub, "exp": exp, "typ": typ_str, "epoch": epoch}
    if jti_val is not None:
        claims["jti"] = jti_val
    return claims
