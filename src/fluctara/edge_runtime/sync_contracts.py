# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy-Sovereign Edge Synchronisation Contracts
"""Closed records for explicit selective disclosure and acknowledgement."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from fluctara.edge_runtime.contracts import (
    Digest,
    DisclosureField,
    FrozenModel,
    Identifier,
    RuntimeEventKind,
    aware_utc,
)

EDGE_SYNC_BATCH_SCHEMA_V1 = "fluctara.edge-runtime-sync-batch.v1"
EDGE_SYNC_ACK_SCHEMA_V1 = "fluctara.edge-runtime-sync-ack.v1"
MAX_DISCLOSURE_ITEMS = 512
MAX_DISCLOSURE_FIELDS = 8


class EdgeEventHeader(FrozenModel):
    """Value-free identity and chain metadata for one encrypted event."""

    event_id: Identifier
    sequence: Annotated[int, Field(ge=1, le=9_007_199_254_740_991)]
    kind: RuntimeEventKind
    created_at: datetime
    payload_sha256: Digest
    previous_event_sha256: Digest | None = None
    event_sha256: Digest
    acknowledged: bool = False
    payload_deleted: bool = False

    @field_validator("created_at")
    @classmethod
    def aware_created_at(cls, value: datetime) -> datetime:
        """Normalize event creation time to UTC."""

        return aware_utc(value, "created_at")


class EdgeDisclosurePolicy(FrozenModel):
    """One bounded owner-purpose projection for pending events."""

    policy_id: Identifier
    purpose_id: Identifier
    event_kinds: tuple[RuntimeEventKind, ...] = Field(min_length=1)
    fields: tuple[DisclosureField, ...] = Field(min_length=1, max_length=MAX_DISCLOSURE_FIELDS)
    max_items: Annotated[int, Field(ge=1, le=MAX_DISCLOSURE_ITEMS)] = MAX_DISCLOSURE_ITEMS
    expires_at: datetime

    @field_validator("expires_at")
    @classmethod
    def aware_policy_expiry(cls, value: datetime) -> datetime:
        """Normalize the policy expiry to UTC."""

        return aware_utc(value, "expires_at")

    @model_validator(mode="after")
    def unique_scope(self) -> Self:
        """Require deterministic unique disclosure selectors."""

        if tuple(sorted(set(self.event_kinds))) != self.event_kinds:
            raise ValueError("event_kinds must be unique and ascending")
        if tuple(sorted(set(self.fields))) != self.fields:
            raise ValueError("fields must be unique and ascending")
        return self


class EdgeDisclosureItem(FrozenModel):
    """One value-minimised event projection in a sync batch."""

    header: EdgeEventHeader
    fields: dict[DisclosureField, str] = Field(max_length=MAX_DISCLOSURE_FIELDS)


class EdgeSyncBatch(FrozenModel):
    """Hash-bound selective-disclosure batch offered to a server."""

    schema_id: Literal["fluctara.edge-runtime-sync-batch.v1"] = Field(
        default="fluctara.edge-runtime-sync-batch.v1",
        alias="schema",
    )
    batch_id: Identifier
    runtime_id: Identifier
    policy_id: Identifier
    purpose_id: Identifier
    generated_at: datetime
    items: tuple[EdgeDisclosureItem, ...] = Field(
        min_length=1,
        max_length=MAX_DISCLOSURE_ITEMS,
    )
    head_event_sha256: Digest
    batch_sha256: Digest

    @field_validator("generated_at")
    @classmethod
    def aware_generated_at(cls, value: datetime) -> datetime:
        """Normalize batch creation time to UTC."""

        return aware_utc(value, "generated_at")

    @model_validator(mode="after")
    def validate_batch(self) -> Self:
        """Require ordered unique events and an authentic batch digest."""

        sequences = tuple(item.header.sequence for item in self.items)
        event_ids = tuple(item.header.event_id for item in self.items)
        if sequences != tuple(sorted(sequences)) or len(set(event_ids)) != len(event_ids):
            raise ValueError("sync batch events must be unique and ascending")
        if self.head_event_sha256 != self.items[-1].header.event_sha256:
            raise ValueError("sync batch head must match its final event")
        if self.batch_sha256 != edge_sync_batch_digest(self):
            raise ValueError("edge sync batch digest is invalid")
        return self


class EdgeSyncAcknowledgement(FrozenModel):
    """Exact server acknowledgement for every event in one batch."""

    schema_id: Literal["fluctara.edge-runtime-sync-ack.v1"] = Field(
        default="fluctara.edge-runtime-sync-ack.v1",
        alias="schema",
    )
    acknowledgement_id: Identifier
    batch_sha256: Digest
    acknowledged_event_ids: tuple[Identifier, ...] = Field(
        min_length=1,
        max_length=MAX_DISCLOSURE_ITEMS,
    )
    received_at: datetime
    receipt_sha256: Digest

    @field_validator("received_at")
    @classmethod
    def aware_received_at(cls, value: datetime) -> datetime:
        """Normalize acknowledgement time to UTC."""

        return aware_utc(value, "received_at")

    @model_validator(mode="after")
    def validate_acknowledgement(self) -> Self:
        """Require unique identifiers and an authentic receipt digest."""

        if tuple(sorted(set(self.acknowledged_event_ids))) != self.acknowledged_event_ids:
            raise ValueError("acknowledged_event_ids must be unique and ascending")
        if self.receipt_sha256 != edge_sync_acknowledgement_digest(self):
            raise ValueError("edge sync acknowledgement digest is invalid")
        return self


def _digest_record(value: BaseModel, omitted: str) -> str:
    payload = value.model_dump(mode="json", by_alias=True, exclude={omitted})
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(encoded.encode()).hexdigest()


def edge_sync_batch_digest(batch: EdgeSyncBatch) -> str:
    """Return the canonical SHA-256 identity of a disclosure batch."""

    return _digest_record(batch, "batch_sha256")


def edge_sync_acknowledgement_digest(acknowledgement: EdgeSyncAcknowledgement) -> str:
    """Return the canonical SHA-256 identity of an acknowledgement."""

    return _digest_record(acknowledgement, "receipt_sha256")


__all__ = [
    "EDGE_SYNC_ACK_SCHEMA_V1",
    "EDGE_SYNC_BATCH_SCHEMA_V1",
    "EdgeDisclosureItem",
    "EdgeDisclosurePolicy",
    "EdgeEventHeader",
    "EdgeSyncAcknowledgement",
    "EdgeSyncBatch",
    "edge_sync_acknowledgement_digest",
    "edge_sync_batch_digest",
]
