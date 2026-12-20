# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body and sensory profile validation
"""Field-level taxonomy, provenance, freshness, and minimisation validation."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from fluctara.profiles.codec import aware_utc
from fluctara.profiles.contracts import ProfileField, ProfileFieldInput, ProfileValueState
from fluctara.profiles.policy import executable_field, validate_field_value
from fluctara.refusals import RequestRefusal


def normalize_fields(
    fields: Iterable[ProfileFieldInput], purpose_id: str, now: datetime
) -> tuple[ProfileField, ...]:
    """Validate and normalize one bounded set of profile-field updates."""
    normalized: list[ProfileField] = []
    for field in fields:
        policy = executable_field(field.field_id, purpose_id)
        if field.provenance not in policy.provenances:
            raise RequestRefusal("field provenance is not authorised")
        if field.confidence not in policy.confidences:
            raise RequestRefusal("field confidence does not match its taxonomy")
        if field.provenance == "calibration" and not field.measurement_method:
            raise RequestRefusal("calibrated fields require a measurement method")
        if field.state is ProfileValueState.VALUE:
            validate_field_value(field.field_id, field.value)
        maximum = field.effective_at + timedelta(hours=policy.max_freshness_hours)
        expiry = field.expires_at or maximum
        if expiry <= aware_utc(now):
            raise RequestRefusal("profile field is already expired")
        if expiry > maximum:
            raise RequestRefusal("field expiry exceeds its reviewed freshness ceiling")
        normalized.append(
            ProfileField(
                field_id=field.field_id,
                path=policy.path,
                state=field.state,
                value=field.value,
                provenance=field.provenance,
                measurement_method=field.measurement_method,
                confidence=field.confidence,
                effective_at=field.effective_at,
                expires_at=expiry,
                correction_of_revision=field.correction_of_revision,
            )
        )
    return tuple(sorted(normalized, key=lambda item: item.field_id))
