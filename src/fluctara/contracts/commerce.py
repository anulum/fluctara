# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One-Time Commerce Contracts
"""Provider-independent orders, entitlements, and bounded download grants."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.contracts.programme_catalogue import Currency, Digest, IdempotencyKey, Identifier

COMMERCE_SCHEMA_V1: Literal["fluctara.commerce-order.v1"] = "fluctara.commerce-order.v1"
ClaimToken = Annotated[str, Field(min_length=32, max_length=256)]
ReasonCode = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$"),
]


class CommerceModel(BaseModel):
    """Closed immutable base for commerce wire records."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class OrderState(StrEnum):
    """Current one-time order state."""

    CREATED = "created"
    PAYMENT_PENDING = "payment_pending"
    PAID = "paid"
    FULFILLED = "fulfilled"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"
    DISPUTED = "disputed"


class PaymentState(StrEnum):
    """Provider-independent state of one payment attempt."""

    CREATED = "created"
    PENDING = "pending"
    AUTHORISED = "authorised"
    CAPTURED = "captured"
    FAILED = "failed"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"
    DISPUTED = "disputed"


class EntitlementState(StrEnum):
    """Access state derived from immutable payment history."""

    PENDING_CLAIM = "pending_claim"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    REVOKED = "revoked"
    REFUNDED = "refunded"


class GiftState(StrEnum):
    """Recipient-binding state of a one-time order."""

    NOT_GIFT = "not_gift"
    UNCLAIMED = "unclaimed"
    CLAIMED = "claimed"
    REVOKED = "revoked"


class GrantState(StrEnum):
    """Least-privilege download-grant lifecycle."""

    ACTIVE = "active"
    CONSUMED = "consumed"
    EXPIRED = "expired"
    REVOKED = "revoked"


def _aware(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must include a UTC offset")
    return value.astimezone(UTC)


def canonical_commerce_json(value: object) -> str:
    """Serialise one commerce value deterministically."""

    payload = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_json_default,
    )


def _json_default(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, datetime):
        return _aware(value, "timestamp").isoformat()
    raise TypeError(f"unsupported canonical commerce value: {type(value).__name__}")


def commerce_digest(value: object) -> str:
    """Return the SHA-256 digest of a canonical commerce value."""

    return hashlib.sha256(canonical_commerce_json(value).encode()).hexdigest()


class OrderCreate(CommerceModel):
    """Create one immutable-price one-time order."""

    idempotency_key: IdempotencyKey
    sku_id: Identifier
    gift: bool = False


class Order(CommerceModel):
    """Current order snapshot with immutable local SKU terms."""

    schema_name: Literal["fluctara.commerce-order.v1"] = Field(
        default=COMMERCE_SCHEMA_V1,
        alias="schema",
        serialization_alias="schema",
    )
    order_id: Identifier
    merchant_id: Identifier
    purchaser_user_id: Identifier | None
    sku_id: Identifier
    programme_id: Identifier
    programme_version: Identifier
    currency: Currency
    unit_amount_minor: int = Field(ge=0, le=2_147_483_647)
    state: OrderState
    gift_state: GiftState
    revision: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def aware_times(cls, value: datetime, info: object) -> datetime:
        """Normalise order timestamps to UTC."""

        return _aware(value, getattr(info, "field_name", "timestamp"))


class OrderCreated(CommerceModel):
    """Order response with an optional one-time account or gift claim token."""

    order: Order
    claim_token: ClaimToken | None = None


class PaymentAttemptCreate(CommerceModel):
    """Open one provider-independent payment attempt."""

    idempotency_key: IdempotencyKey
    attempt_id: Identifier | None = None


class PaymentAttempt(CommerceModel):
    """Current payment attempt with monotonic provider ordering."""

    attempt_id: Identifier
    order_id: Identifier
    state: PaymentState
    revision: int = Field(ge=1)
    provider_sequence: int = Field(ge=0)
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def aware_times(cls, value: datetime, info: object) -> datetime:
        """Normalise attempt timestamps to UTC."""

        return _aware(value, getattr(info, "field_name", "timestamp"))


class PartialRefundRecord(CommerceModel):
    """One verified provider refund smaller than the order total.

    The refund is recorded in the order's audit chain and changes no order, payment or
    entitlement state: whether a partial refund also ends access has not been decided.
    """

    event_id: Identifier
    refunded_amount_minor: int = Field(ge=1, le=2_147_483_647)
    occurred_at: datetime

    @field_validator("occurred_at")
    @classmethod
    def aware_occurred_at(cls, value: datetime) -> datetime:
        """Require explicit absolute provider event time."""

        return _aware(value, "occurred_at")


class PaymentEventApply(CommerceModel):
    """Apply one signed-provider event after the provider signature boundary verifies it."""

    event_id: Identifier
    provider_sequence: int = Field(ge=1, le=9_223_372_036_854_775_807)
    target: PaymentState
    occurred_at: datetime
    reason_code: ReasonCode

    @field_validator("occurred_at")
    @classmethod
    def aware_occurred_at(cls, value: datetime) -> datetime:
        """Require explicit absolute provider event time."""

        return _aware(value, "occurred_at")

    @model_validator(mode="after")
    def cannot_target_created(self) -> PaymentEventApply:
        """Reserve ``created`` for local attempt creation."""

        if self.target is PaymentState.CREATED:
            raise ValueError("provider event cannot target created")
        return self


class ClaimOrder(CommerceModel):
    """Bind one unclaimed guest or gift order to the authenticated account."""

    idempotency_key: IdempotencyKey
    order_id: Identifier
    claim_token: ClaimToken


class Entitlement(CommerceModel):
    """One-time access independent of any subscription entitlement."""

    entitlement_id: Identifier
    order_id: Identifier
    subject_user_id: Identifier | None
    programme_id: Identifier
    programme_version: Identifier
    state: EntitlementState
    revision: int = Field(ge=1)
    access_source: Literal["one_time_purchase"] = "one_time_purchase"
    coexists_with_subscription: Literal[True] = True
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def aware_times(cls, value: datetime, info: object) -> datetime:
        """Normalise entitlement timestamps to UTC."""

        return _aware(value, getattr(info, "field_name", "timestamp"))


class EntitlementRevoke(CommerceModel):
    """Revoke an entitlement without mutating subscription state."""

    idempotency_key: IdempotencyKey
    reason_code: ReasonCode


class DownloadGrantCreate(CommerceModel):
    """Issue a bounded asset allowlist for one active entitlement."""

    idempotency_key: IdempotencyKey
    entitlement_id: Identifier
    asset_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=32)
    expires_at: datetime
    max_uses: int = Field(ge=1, le=8)

    @field_validator("asset_ids")
    @classmethod
    def sorted_unique_assets(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Require a deterministic least-privilege asset set."""

        if tuple(sorted(set(values))) != values:
            raise ValueError("asset_ids must be unique and ascending")
        return values

    @field_validator("expires_at")
    @classmethod
    def aware_expiry(cls, value: datetime) -> datetime:
        """Require an absolute grant expiry."""

        return _aware(value, "expires_at")


class DownloadGrant(CommerceModel):
    """Stored grant metadata; the bearer secret is never persisted."""

    grant_id: Identifier
    entitlement_id: Identifier
    subject_user_id: Identifier
    asset_ids: tuple[Identifier, ...]
    secret_sha256: Digest
    state: GrantState
    max_uses: int = Field(ge=1, le=8)
    used_count: int = Field(ge=0, le=8)
    expires_at: datetime
    created_at: datetime
    updated_at: datetime

    @field_validator("expires_at", "created_at", "updated_at")
    @classmethod
    def aware_times(cls, value: datetime, info: object) -> datetime:
        """Normalise grant timestamps to UTC."""

        return _aware(value, getattr(info, "field_name", "timestamp"))


class DownloadGrantIssued(CommerceModel):
    """One-time secret response for a new grant."""

    grant: DownloadGrant
    secret: ClaimToken


class DownloadGrantRedeem(CommerceModel):
    """Redeem a grant once without exposing asset bytes or a download URL."""

    idempotency_key: IdempotencyKey
    secret: ClaimToken


class DownloadGrantRedemption(CommerceModel):
    """Authorised asset identities for the future secure-delivery boundary."""

    grant_id: Identifier
    asset_ids: tuple[Identifier, ...]
    use_number: int = Field(ge=1, le=8)
    remaining_uses: int = Field(ge=0, le=7)
    redeemed_at: datetime

    @field_validator("redeemed_at")
    @classmethod
    def aware_redeemed_at(cls, value: datetime) -> datetime:
        """Normalise redemption time to UTC."""

        return _aware(value, "redeemed_at")


class CommerceEvent(CommerceModel):
    """Append-only predecessor-linked commerce mutation event."""

    sequence: int = Field(ge=1)
    event_id: Identifier
    merchant_id: Identifier
    actor_id: Identifier
    action: Identifier
    order_id: Identifier
    reason_code: ReasonCode
    occurred_at: datetime
    previous_event_sha256: Digest | None
    event_sha256: Digest

    @field_validator("occurred_at")
    @classmethod
    def aware_occurred_at(cls, value: datetime) -> datetime:
        """Normalise event time to UTC."""

        return _aware(value, "occurred_at")


class OrderView(CommerceModel):
    """Complete owner-safe order history without claim or bearer secrets."""

    order: Order
    payment_attempts: tuple[PaymentAttempt, ...]
    entitlements: tuple[Entitlement, ...]
    grants: tuple[DownloadGrant, ...]
    events: tuple[CommerceEvent, ...]
