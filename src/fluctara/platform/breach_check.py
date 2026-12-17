# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breached Password Screening
"""Privacy-preserving password checks against HIBP Pwned Passwords."""

from __future__ import annotations

import hashlib
import hmac
import logging

from fluctara.config import hibp_enabled, hibp_range_url, hibp_timeout_seconds

logger = logging.getLogger(__name__)

_USER_AGENT = "Fluctara-Password-Screening/1.0"


class BreachedPasswordError(ValueError):
    """Raised when a password occurs in the Pwned Passwords corpus."""


def password_breach_count(password: str) -> int | None:
    """Return the HIBP occurrence count, or ``None`` when HIBP is unavailable.

    Only the first five hexadecimal characters of the password's SHA-1 digest
    leave this process. HIBP returns matching suffixes and counts; the complete
    digest comparison happens locally. Provider or transport failures fail open
    to preserve account availability, while a warning preserves operator signal.
    """
    # SHA-1 is required by the HIBP range protocol, not used as a local password
    # hash or cryptographic security primitive.
    digest = hashlib.sha1(password.encode("utf-8"), usedforsecurity=False).hexdigest().upper()
    prefix, suffix = digest[:5], digest[5:]

    # httpx is a core dependency, imported here only on first use; the handlers below name it.
    import httpx

    try:
        with httpx.Client(
            timeout=hibp_timeout_seconds(),
            follow_redirects=False,
            headers={"User-Agent": _USER_AGENT, "Add-Padding": "true"},
        ) as client:
            response = client.get(f"{hibp_range_url()}/{prefix}")
            response.raise_for_status()
    except (OSError, RuntimeError, ValueError) as exc:
        logger.warning("HIBP password screening unavailable (%s)", type(exc).__name__)
        return None
    except httpx.HTTPError as exc:
        # Do not persist the requested five-character hash prefix through an
        # HTTP client's exception string.
        logger.warning("HIBP password screening unavailable (%s)", type(exc).__name__)
        return None

    for row in response.text.splitlines():
        candidate, separator, raw_count = row.partition(":")
        if not separator or len(candidate) != 35:
            continue
        if hmac.compare_digest(candidate.upper(), suffix):
            try:
                return max(0, int(raw_count))
            except ValueError:
                logger.warning("HIBP password screening returned an invalid match count")
                return None
    return 0


def ensure_password_not_breached(password: str) -> None:
    """Reject a known-breached password when screening is enabled."""
    if not hibp_enabled():
        return
    count = password_breach_count(password)
    if count is not None and count > 0:
        raise BreachedPasswordError("Password appears in known breach data")
