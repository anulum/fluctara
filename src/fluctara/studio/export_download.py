# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Expiring owner-bound export delivery
"""Issue purpose-specific file tickets, subordinate to current account authentication."""

import hashlib
import json

from fluctara.contracts.studio_export import StudioExportDownloadAccess
from fluctara.platform.auth import create_token, get_auth_secret, verify_token

DOWNLOAD_PURPOSE = "studio-export-download.v1"
DOWNLOAD_TTL_SECONDS = 120


def _subject(owner: str, operation_id: str, artifact_sha256: str) -> str:
    """Bind account, original operation and completed bytes without a raw storage URL."""
    return hashlib.sha256(json.dumps([owner, operation_id, artifact_sha256]).encode()).hexdigest()


def studio_download_access(
    owner: str, operation_id: str, artifact_sha256: str
) -> StudioExportDownloadAccess:
    """Mint one two-minute signed ticket and return its actual signed expiry.

    The caller first verifies ownership and success. Possession never substitutes
    for current account authentication; download verifies both the owner and purpose.
    """
    token = create_token(
        _subject(owner, operation_id, artifact_sha256),
        get_auth_secret(),
        ttl_s=DOWNLOAD_TTL_SECONDS,
        token_type=DOWNLOAD_PURPOSE,
    )
    claims = verify_token(token, get_auth_secret(), expected_type=DOWNLOAD_PURPOSE)
    if claims is None:
        raise RuntimeError("Studio export download signing is unavailable")
    return StudioExportDownloadAccess(ticket=token, expires_at=int(claims["exp"]))


def verify_studio_download_access(
    owner: str, operation_id: str, artifact_sha256: str, ticket: str
) -> bool:
    """Verify expiry, purpose and exact owned file; the caller separately authenticates."""
    claims = verify_token(ticket, get_auth_secret(), expected_type=DOWNLOAD_PURPOSE)
    return claims is not None and claims["user_id"] == _subject(
        owner, operation_id, artifact_sha256
    )
