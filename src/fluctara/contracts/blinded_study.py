# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Double-blind active versus sham personal study contracts
"""Concealed allocation, playback tickets and receipts of a double-blind personal study.

A double-blind study (owner decision 2026-12-16) plays one audio preset each intervention
period: arm A is the active binaural beat, arm B its matched sham. The allocation is drawn
when the study is created and only its commitment enters the protocol. Each day the account
holder receives an opaque ticket for the current period, fetches a sound that does not name
its arm, and confirms the playback before the period's observation is accepted. The
allocation and its nonce are revealed once the study is completed or stopped, so the account
holder can check them against the commitment.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Self

from pydantic import Field, field_validator, model_validator

from fluctara.contracts.self_tracking_study import ConditionCode, Digest, FrozenModel

TicketId = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
"""An opaque playback ticket: an HMAC that names no arm."""


def allocation_commitment(conditions: tuple[ConditionCode, ...], nonce: str) -> str:
    """Return the SHA-256 commitment to an allocation and its nonce.

    Parameters
    ----------
    conditions : tuple[ConditionCode, ...]
        Arm of each intervention period in schedule order, ``A`` or ``B``.
    nonce : str
        The secret 64-hex-character nonce drawn with the allocation.

    Returns
    -------
    str
        Hex digest of the canonical JSON of conditions and nonce.
    """
    payload = {"conditions": [item.value for item in conditions], "nonce": nonce}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(canonical).hexdigest()


class AllocationReveal(FrozenModel):
    """The allocation of a completed or stopped double-blind study, with its nonce."""

    conditions: tuple[ConditionCode, ...] = Field(min_length=2, max_length=16)
    nonce: Digest

    @model_validator(mode="after")
    def only_arms(self) -> Self:
        """Allow only the two arms; a revealed allocation conceals nothing."""
        if any(item not in {ConditionCode.A, ConditionCode.B} for item in self.conditions):
            raise ValueError("a revealed allocation names arm A or arm B for every period")
        return self


def _aware(value: datetime) -> datetime:
    """Require an aware timestamp and canonicalise it to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a UTC offset")
    return value.astimezone(UTC)


class PlaybackTicket(FrozenModel):
    """Today's opaque permission to fetch one period's sound."""

    ticket_id: TicketId
    period_index: int = Field(ge=0, le=64)
    study_day: int = Field(ge=0, le=2_048)
    session_minutes: int = Field(ge=5, le=60)
    expires_at: datetime

    _normalize_expires_at = field_validator("expires_at")(_aware)


class PlaybackReceiptCreate(FrozenModel):
    """The account holder's confirmation that a period's session was played."""

    ticket_id: TicketId
    listened_seconds: int = Field(ge=0, le=3_600)


class PlaybackReceipt(PlaybackReceiptCreate):
    """A stored playback confirmation; the period's observation needs it."""

    period_index: int = Field(ge=0, le=64)
    confirmed_at: datetime

    _normalize_confirmed_at = field_validator("confirmed_at")(_aware)
