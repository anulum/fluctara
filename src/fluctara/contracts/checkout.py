# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Commerce Checkout Contracts
"""Test-mode checkout, provider-event, receipt, and recovery contracts."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from fluctara.contracts.programme_catalogue import Currency, IdempotencyKey, Identifier

ProviderIdentifier = Annotated[str, Field(min_length=1, max_length=256)]
SafeError = Annotated[str, Field(max_length=512)]


def _aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must include a UTC offset")
    return value.astimezone(UTC)


class CheckoutModel(BaseModel):
    """Closed immutable base for checkout wire records."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class CheckoutState(StrEnum):
    """Local view of a provider checkout session."""

    OPEN = "open"
    SUCCEEDED = "succeeded"
    EXPIRED = "expired"
    FAILED = "failed"


class JournalState(StrEnum):
    """Durable provider-event processing state."""

    RECEIVED = "received"
    PROCESSED = "processed"
    RETRY = "retry"
    DEAD_LETTER = "dead_letter"
    IGNORED = "ignored"


class CheckoutCreate(CheckoutModel):
    """Open one checkout for an existing account-bound order."""

    idempotency_key: IdempotencyKey


class CheckoutSession(CheckoutModel):
    """Persisted checkout projection without provider credentials."""

    checkout_id: Identifier
    order_id: Identifier
    attempt_id: Identifier
    provider: Literal["polar"] = "polar"
    #: Which provider organisation the checkout was created against. It is
    #: reported rather than chosen: a caller cannot ask for one environment and
    #: be served another, because the client is bound to one for its life.
    environment: Literal["sandbox", "production"] = "sandbox"
    provider_checkout_id: ProviderIdentifier
    provider_product_id: ProviderIdentifier
    redirect_url: str = Field(min_length=1, max_length=2083)
    state: CheckoutState
    expires_at: datetime
    created_at: datetime
    updated_at: datetime

    @field_validator("expires_at", "created_at", "updated_at")
    @classmethod
    def aware_times(cls, value: datetime, info: object) -> datetime:
        """Normalise checkout timestamps to UTC."""
        return _aware(value, getattr(info, "field_name", "timestamp"))


class ReceiptSummary(CheckoutModel):
    """Provider receipt and tax projection without customer PII or signed URLs."""

    provider_order_id: ProviderIdentifier
    invoice_number: str = Field(default="", max_length=128)
    currency: Currency
    subtotal_amount_minor: int = Field(ge=0, le=2_147_483_647)
    tax_amount_minor: int = Field(ge=0, le=2_147_483_647)
    total_amount_minor: int = Field(ge=0, le=2_147_483_647)
    #: Total returned to the customer, including refunded tax.
    refunded_amount_minor: int = Field(ge=0, le=2_147_483_647)
    receipt_available: bool


class ProviderEvent(CheckoutModel):
    """Verified and PII-minimised provider event used for fulfilment."""

    event_id: ProviderIdentifier
    event_type: Literal["order.created", "order.paid", "order.refunded"]
    occurred_at: datetime
    order_id: Identifier
    attempt_id: Identifier
    provider_checkout_id: ProviderIdentifier
    provider_order_id: ProviderIdentifier
    provider_product_id: ProviderIdentifier
    customer_email: str | None = Field(default=None, min_length=3, max_length=320)
    customer_email_verified: bool = False
    paid: bool
    receipt: ReceiptSummary

    @field_validator("occurred_at")
    @classmethod
    def aware_occurred_at(cls, value: datetime) -> datetime:
        """Require an absolute provider-event time."""
        return _aware(value, "occurred_at")


class EventJournalEntry(CheckoutModel):
    """Operational projection of one verified provider delivery."""

    event_id: ProviderIdentifier
    event_type: str = Field(min_length=1, max_length=128)
    order_id: Identifier
    attempt_id: Identifier
    payload_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    state: JournalState
    retry_count: int = Field(ge=0, le=100)
    last_error: SafeError = ""
    received_at: datetime
    next_retry_at: datetime | None = None
    processed_at: datetime | None = None

    @field_validator("received_at", "next_retry_at", "processed_at")
    @classmethod
    def aware_times(cls, value: datetime | None, info: object) -> datetime | None:
        """Normalise optional journal timestamps to UTC."""
        return None if value is None else _aware(value, getattr(info, "field_name", "timestamp"))


class WebhookResult(CheckoutModel):
    """Bounded acknowledgement for a signed provider delivery."""

    event_id: ProviderIdentifier
    state: JournalState
    duplicate: bool


class RecoveryRequest(CheckoutModel):
    """Request a bounded retry/dead-letter recovery pass."""

    limit: int = Field(default=50, ge=1, le=200)


class RecoveryResult(CheckoutModel):
    """Counts from one recovery pass. Messages that were not due are not counted."""

    examined: int
    processed: int
    retried: int
    dead_lettered: int
