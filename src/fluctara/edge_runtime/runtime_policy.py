# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Edge Runtime Authority Policy
"""Time, attestation, and selective-disclosure authority checks."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from fluctara.edge_runtime.contracts import (
    AttestationLevel,
    DisclosureField,
    EdgeAttestation,
    EdgePackageUpdate,
    RuntimeEventKind,
)

_ATTESTATION_RANK = {
    AttestationLevel.NONE: 0,
    AttestationLevel.HOST_VERIFIED: 1,
    AttestationLevel.PLATFORM_VERIFIED: 2,
}


def runtime_time(value: datetime | None) -> datetime:
    """Return an operator instant normalized to UTC or fail closed."""

    instant = value or datetime.now(UTC)
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("runtime time must include a UTC offset")
    return instant.astimezone(UTC)


def verify_runtime_attestation(
    update: EdgePackageUpdate,
    attestation: EdgeAttestation | None,
    now: datetime,
) -> None:
    """Require sufficient, current evidence for the exact compatibility tuple."""

    required = update.required_attestation
    if required is AttestationLevel.NONE:
        return
    if attestation is None or _ATTESTATION_RANK[attestation.level] < _ATTESTATION_RANK[required]:
        raise ValueError("package update requires stronger runtime attestation")
    compatibility = update.package.compatibility
    if (
        attestation.device_id != compatibility.device_id
        or attestation.application_id != compatibility.application_id
        or attestation.application_version != compatibility.application_version
    ):
        raise ValueError("runtime attestation does not match package compatibility")
    if attestation.observed_at > now or (
        attestation.expires_at is not None and attestation.expires_at <= now
    ):
        raise ValueError("runtime attestation is stale")


def project_disclosure_fields(
    kind: RuntimeEventKind,
    payload: Mapping[str, Any],
    allowed: Sequence[DisclosureField],
) -> dict[DisclosureField, str]:
    """Project only explicitly allowed non-raw fields from a local event."""

    projected: dict[DisclosureField, str] = {}
    for field in allowed:
        if field is DisclosureField.EVENT_KIND:
            projected[field] = kind.value
        elif field.value in payload:
            projected[field] = str(payload[field.value])
    return projected


__all__ = ["project_disclosure_fields", "runtime_time", "verify_runtime_attestation"]
