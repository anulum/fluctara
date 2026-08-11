# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body and sensory profile codec
"""Canonical serialization and authenticated encryption for profile snapshots."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any, cast

from pydantic import BaseModel

from fluctara.db.field_seal import seal, unseal
from fluctara.profiles.contracts import ProfileField


def canonical_json(value: object) -> str:
    """Serialize a model or JSON value deterministically."""

    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_digest(value: str) -> str:
    """Return a lowercase SHA-256 digest for canonical content."""

    return hashlib.sha256(value.encode()).hexdigest()


def aware_utc(value: datetime) -> datetime:
    """Attach UTC to database-naive values or normalize aware values."""

    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def seal_fields(fields: tuple[ProfileField, ...]) -> str:
    """Seal one deterministic field tuple for database persistence."""

    return seal(canonical_json([field.model_dump(mode="json") for field in fields]))


def unseal_fields(ciphertext: str) -> tuple[ProfileField, ...]:
    """Authenticate, decrypt, and validate one stored field tuple."""

    payload = cast(list[dict[str, Any]], json.loads(unseal(ciphertext)))
    return tuple(ProfileField.model_validate(item) for item in payload)
