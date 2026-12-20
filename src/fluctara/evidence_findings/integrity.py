# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Integrity
"""Canonical digests and authenticated revision-chain construction."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime

from fluctara.config import is_production, privacy_hmac_key
from fluctara.contracts.evidence_findings import (
    EVIDENCE_FINDING_SCHEMA_V1,
    EvidenceFindingCreate,
    EvidenceFindingRevision,
    FindingContent,
    FindingLifecycle,
)

_DEV_KEY = hashlib.sha256(b"fluctara-evidence-findings-development-key-v1").digest()


def integrity_key_id(key: bytes) -> str:
    """Return the non-secret identifier of one integrity key."""
    return hashlib.sha256(b"evidence-findings-key-id-v1\0" + key).hexdigest()[:16]


def derive_integrity_key(material: str | None = None) -> bytes:
    """Derive a domain-separated key from configured privacy HMAC material.

    Parameters
    ----------
    material : str | None
        Explicit key material, or ``None`` to use application configuration.

    Returns
    -------
    bytes
        A 32-byte evidence-findings integrity key.

    Raises
    ------
    RuntimeError
        If production key material is absent or shorter than 32 bytes.
    """
    configured = material if material is not None else privacy_hmac_key()
    if not configured:
        if is_production():
            raise RuntimeError(
                "FLUCTARA_PRIVACY_HMAC_KEY must be explicit for evidence findings "
                "when FLUCTARA_PRODUCTION=true"
            )
        source = _DEV_KEY
    else:
        source = configured.encode("utf-8")
    if is_production() and len(source) < 32:
        raise RuntimeError("FLUCTARA_PRIVACY_HMAC_KEY must contain at least 32 bytes")
    return hmac.new(
        source,
        b"fluctara-evidence-findings-integrity-v1",
        hashlib.sha256,
    ).digest()


def canonical_revision_json(revision: EvidenceFindingRevision) -> str:
    """Serialise a complete finding revision as stable UTF-8 JSON text."""
    return json.dumps(
        revision.model_dump(mode="json", by_alias=True),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def create_request_digest(request: EvidenceFindingCreate) -> str:
    """Return the canonical digest used for idempotent create replay."""
    payload = request.model_dump(mode="json", exclude={"idempotency_key"})
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def revision_digest(revision: EvidenceFindingRevision) -> str:
    """Return the canonical SHA-256 identifier of revision content."""
    payload = revision.model_dump(
        mode="json",
        by_alias=True,
        exclude={"finding_sha256", "revision_mac"},
    )
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def genesis_mac(key: bytes, finding_id: str) -> str:
    """Return the authenticated predecessor anchor for revision one."""
    return hmac.new(
        key,
        b"evidence-finding-genesis-v1\0" + finding_id.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def revision_mac(key: bytes, revision: EvidenceFindingRevision, digest: str) -> str:
    """Authenticate one revision digest and its predecessor MAC."""
    payload = (
        b"evidence-finding-revision-v1\0"
        + revision.finding_id.encode("utf-8")
        + b"\0"
        + str(revision.revision).encode("ascii")
        + b"\0"
        + digest.encode("ascii")
        + b"\0"
        + revision.previous_revision_mac.encode("ascii")
    )
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def head_mac(
    key: bytes,
    *,
    owner_id: str,
    finding_id: str,
    idempotency_key: str,
    request_digest: str,
    subject_ref: str,
    current_revision: int,
    current_digest: str,
    current_revision_mac: str,
) -> str:
    """Authenticate the mutable head pointer without dialect-specific clocks."""
    payload = json.dumps(
        {
            "current_digest": current_digest,
            "current_revision": current_revision,
            "current_revision_mac": current_revision_mac,
            "finding_id": finding_id,
            "idempotency_key": idempotency_key,
            "owner_id": owner_id,
            "request_digest": request_digest,
            "subject_ref": subject_ref,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hmac.new(key, b"evidence-finding-head-v1\0" + payload, hashlib.sha256).hexdigest()


def build_revision(
    *,
    key: bytes,
    finding_id: str,
    revision: int,
    operator_id: str,
    recorded_at: datetime,
    previous_revision_sha256: str | None,
    previous_revision_mac: str,
    correction_reason: str | None,
    lifecycle: FindingLifecycle,
    content: FindingContent,
) -> EvidenceFindingRevision:
    """Build, digest and authenticate one complete immutable revision."""
    content_values = {name: getattr(content, name) for name in FindingContent.model_fields}
    unchecked = EvidenceFindingRevision.model_construct(
        schema_id=EVIDENCE_FINDING_SCHEMA_V1,
        finding_id=finding_id,
        revision=revision,
        operator_id=operator_id,
        recorded_at=recorded_at,
        previous_revision_sha256=previous_revision_sha256,
        previous_revision_mac=previous_revision_mac,
        correction_reason=correction_reason,
        lifecycle=lifecycle,
        finding_sha256="sha256:" + "0" * 64,
        revision_mac="0" * 64,
        **content_values,
    )
    payload = unchecked.model_dump(mode="python", by_alias=True)
    payload["finding_sha256"] = revision_digest(unchecked)
    with_digest = EvidenceFindingRevision.model_construct(**payload)
    payload["revision_mac"] = revision_mac(key, with_digest, payload["finding_sha256"])
    return EvidenceFindingRevision.model_validate(payload)


def verify_revision(key: bytes, revision: EvidenceFindingRevision) -> bool:
    """Return whether one revision's digest and MAC are authentic."""
    digest = revision_digest(revision)
    return hmac.compare_digest(revision.finding_sha256, digest) and hmac.compare_digest(
        revision.revision_mac,
        revision_mac(key, revision, digest),
    )


__all__ = [
    "build_revision",
    "canonical_revision_json",
    "create_request_digest",
    "derive_integrity_key",
    "genesis_mac",
    "head_mac",
    "integrity_key_id",
    "revision_digest",
    "revision_mac",
    "verify_revision",
]
