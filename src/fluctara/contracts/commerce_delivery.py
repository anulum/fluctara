# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Secure Commerce Delivery Contracts
"""Digest-bound delivery, purchase-export, and offline-custody contracts."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.contracts.commerce import ClaimToken, OrderView
from fluctara.contracts.programme_catalogue import Digest, IdempotencyKey, Identifier

MediaType = Annotated[str, Field(min_length=3, max_length=128)]


def _aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must include a UTC offset")
    return value.astimezone(UTC)


class DeliveryModel(BaseModel):
    """Closed immutable base for delivery wire records."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class DeliveryState(StrEnum):
    """Short-lived delivery ticket lifecycle."""

    ACTIVE = "active"
    COMPLETED = "completed"
    EXPIRED = "expired"
    REVOKED = "revoked"


class AssetPassport(DeliveryModel):
    """Immutable asset identity required for download and offline verification."""

    asset_id: Identifier
    programme_id: Identifier
    programme_version: Identifier
    role: Identifier
    artifact_sha256: Digest
    media_type: MediaType
    byte_length: int = Field(ge=1, le=17_592_186_044_416)
    codec: Identifier | None = None
    locale: str | None = Field(default=None, min_length=2, max_length=32)


class ByteRange(DeliveryModel):
    """Inclusive byte interval already authorised under one ticket."""

    start: int = Field(ge=0)
    end: int = Field(ge=0)

    @model_validator(mode="after")
    def ordered(self) -> ByteRange:
        """Reject inverted inclusive byte ranges."""

        if self.end < self.start:
            raise ValueError("byte range end must not precede start")
        return self


class DeliveryTicketCreate(DeliveryModel):
    """Request one resumable ticket for an entitled immutable asset."""

    idempotency_key: IdempotencyKey
    entitlement_id: Identifier
    asset_id: Identifier


class DeliveryTicket(DeliveryModel):
    """Persisted token-free state of one authenticated delivery."""

    delivery_id: Identifier
    entitlement_id: Identifier
    asset: AssetPassport
    state: DeliveryState
    request_count: int = Field(ge=0, le=64)
    served_ranges: tuple[ByteRange, ...] = Field(max_length=64)
    expires_at: datetime
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None

    @field_validator("expires_at", "created_at", "updated_at", "completed_at")
    @classmethod
    def aware_times(cls, value: datetime | None, info: object) -> datetime | None:
        """Normalise absolute delivery timestamps to UTC."""

        return None if value is None else _aware(value, getattr(info, "field_name", "timestamp"))


class DeliveryTicketIssued(DeliveryModel):
    """One-time bearer material returned only to the entitled account."""

    ticket: DeliveryTicket
    token: ClaimToken
    download_path: str = Field(pattern=r"^/api/v1/order-delivery/[A-Za-z0-9._-]+$")


class PurchaseExport(DeliveryModel):
    """Provider-independent purchase and asset-passport recovery payload."""

    schema_name: Literal["fluctara.purchase-export.v1"] = "fluctara.purchase-export.v1"
    subject_user_id: Identifier
    exported_at: datetime
    orders: tuple[OrderView, ...]
    assets: tuple[AssetPassport, ...]

    @field_validator("exported_at")
    @classmethod
    def aware_exported_at(cls, value: datetime) -> datetime:
        """Require an absolute export timestamp."""

        return _aware(value, "exported_at")


class PurchaseExportEnvelope(DeliveryModel):
    """Purchase export plus a deterministic digest for backup verification."""

    export: PurchaseExport
    export_sha256: Digest
