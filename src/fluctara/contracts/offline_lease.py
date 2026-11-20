# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline Listening Lease Contracts
"""Wire contracts of a signed offline listening lease and the keys that verify it.

A lease lets a paid account start a local plan while the device is offline. The signed bytes
are the UTF-8 JSON of :class:`OfflineListeningLeasePayload`, carried as unpadded URL-safe
base64 in ``payload_base64url``; a verifier checks the Ed25519 signature over exactly those
bytes and then reads the fields from them, so no JSON canonicalisation is needed. The lease
names the account only as a SHA-256 digest and carries no e-mail address or account id.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

OFFLINE_LEASE_SCHEMA_V1 = "fluctara.offline-listening-lease.v1"
"""Schema identifier inside every lease payload."""

_KEY_ID = r"^[A-Za-z0-9._-]{1,64}$"
_B64URL = r"^[A-Za-z0-9_-]+$"


class OfflineListeningLeasePayload(BaseModel):
    """What a lease allows: whose, which tier, how long a session, and until when."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)

    schema_version: Literal["fluctara.offline-listening-lease.v1"]
    lease_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    account_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    tier: Literal["PREMIUM", "PRO", "ENTERPRISE"]
    max_duration_s: int = Field(gt=0)
    issued_at: str
    expires_at: str
    key_id: str = Field(pattern=_KEY_ID)


class SignedOfflineListeningLease(BaseModel):
    """The signed payload bytes, the detached signature and the key that made it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    payload_base64url: str = Field(pattern=_B64URL, max_length=4096)
    signature_base64url: str = Field(pattern=_B64URL, min_length=86, max_length=86)
    key_id: str = Field(pattern=_KEY_ID)


class OfflineLeaseKey(BaseModel):
    """One Ed25519 public key a client may pin to verify leases."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key_id: str = Field(pattern=_KEY_ID)
    public_key_base64url: str = Field(pattern=_B64URL, min_length=43, max_length=43)


class OfflineLeaseKeys(BaseModel):
    """The keys currently accepted for leases, the active signing key included."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    keys: list[OfflineLeaseKey]
