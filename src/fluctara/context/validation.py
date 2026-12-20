# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Context profile validation
"""Field-level provenance, freshness, missingness, and minimisation validation."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from fluctara.context.codec import aware_utc
from fluctara.context.contracts import ContextField, ContextFieldInput, ContextValueState
from fluctara.context.policy import context_policy, validate_value
from fluctara.refusals import RequestRefusal


def normalize_fields(
    fields: Iterable[ContextFieldInput], now: datetime
) -> tuple[ContextField, ...]:
    """Validate and normalize one bounded context event."""
    current = aware_utc(now)
    normalized: list[ContextField] = []
    for field in fields:
        policy = context_policy(field.field_id)
        if field.source not in policy.sources:
            raise RequestRefusal("context source is not authorised for this field")
        if field.quality not in policy.qualities:
            raise RequestRefusal("context quality does not match its field policy")
        if field.source in {"device_import", "calibration"} and (
            field.frame_id is None or not field.method
        ):
            raise RequestRefusal("device and calibration context require frame_id and method")
        if field.observed_at > current + timedelta(minutes=5):
            raise RequestRefusal("context observation is unreasonably in the future")
        if field.state is ContextValueState.VALUE:
            if field.uncertainty is None:
                raise RequestRefusal("context values require explicit normalized uncertainty")
            validate_value(policy, field.value)
        maximum = field.observed_at + timedelta(minutes=policy.max_freshness_minutes)
        expiry = field.expires_at or maximum
        if expiry <= current:
            raise RequestRefusal("context field is already expired")
        if expiry > maximum:
            raise RequestRefusal("context expiry exceeds its freshness ceiling")
        normalized.append(
            ContextField(
                field_id=field.field_id,
                path=policy.path,
                purpose_id=policy.purpose_id,
                state=field.state,
                value=field.value,
                source=field.source,
                quality=field.quality,
                observed_at=field.observed_at,
                expires_at=expiry,
                uncertainty=field.uncertainty,
                method=field.method,
                frame_id=field.frame_id,
            )
        )
    event_expiry = min(field.expires_at for field in normalized)
    bounded = tuple(field.model_copy(update={"expires_at": event_expiry}) for field in normalized)
    return tuple(sorted(bounded, key=lambda item: item.field_id))
