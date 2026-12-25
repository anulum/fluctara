# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Passwordless Purchase Access Contracts
"""Guest checkout, recovery, purchase-session, and object-delivery contracts."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from fluctara.contracts.programme_catalogue import Digest, IdempotencyKey, Identifier

EmailAddress = Annotated[str, Field(min_length=3, max_length=320)]
PurchaseToken = Annotated[str, Field(min_length=32, max_length=256)]
ContractVersion = Annotated[
    str,
    Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$"),
]


def _aware(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must include a UTC offset")
    return value.astimezone(UTC)


class PurchaseModel(BaseModel):
    """Closed immutable base for passwordless purchase records."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class PurchaseAccessState(StrEnum):
    """Owner-controlled access lifecycle independent of checkout UI state."""

    AWAITING_PAYMENT = "awaiting_payment"
    ACTIVE = "active"
    EXPIRED = "expired"
    REFUNDED = "refunded"
    REVOKED = "revoked"


class PublicPurchaseCreate(PurchaseModel):
    """Start one guest checkout under explicit versioned contract notices."""

    idempotency_key: IdempotencyKey
    sku_id: Identifier
    email: EmailAddress
    locale: Annotated[str, Field(pattern=r"^[a-z]{2}(?:-[A-Z]{2})?$", max_length=16)] = "en"
    terms_version: ContractVersion
    media_licence_version: ContractVersion
    statutory_rights_notice_version: ContractVersion
    immediate_digital_delivery_requested: Literal[True]
    statutory_rights_notice_acknowledged: Literal[True]

    @field_validator("email")
    @classmethod
    def normalized_email_shape(cls, value: str) -> str:
        """Reject surrounding whitespace and structurally invalid addresses."""
        if value != value.strip() or value.count("@") != 1:
            raise ValueError("email must be one normalized address")
        local, domain = value.rsplit("@", 1)
        if not local or not domain or "." not in domain or any(char.isspace() for char in value):
            raise ValueError("email must be one normalized address")
        return f"{local}@{domain.lower()}"


class PublicPurchaseCheckout(PurchaseModel):
    """Public checkout response without order claim or storage credentials."""

    purchase_id: Identifier
    checkout_id: Identifier
    provider: Literal["polar"] = "polar"
    #: Which provider organisation the checkout was created against. It is
    #: reported rather than chosen: a caller cannot ask for one environment and
    #: be served another, because the client is bound to one for its life.
    environment: Literal["sandbox", "production"] = "sandbox"
    redirect_url: str = Field(min_length=1, max_length=2083)
    expires_at: datetime

    @field_validator("expires_at")
    @classmethod
    def aware_expiry(cls, value: datetime) -> datetime:
        """Require an absolute provider checkout expiry."""
        return _aware(value, "expires_at")


class PurchaseRecoveryRequest(PurchaseModel):
    """Request an enumeration-resistant access-link reissue."""

    email: EmailAddress

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        """Apply the same public email normalization as checkout."""
        return PublicPurchaseCreate.normalized_email_shape(value)


class PurchaseRecoveryAccepted(PurchaseModel):
    """Constant public recovery response that reveals no purchase existence."""

    status: Literal["accepted"] = "accepted"


class PurchaseAccessExchange(PurchaseModel):
    """Consume a one-use emailed link token."""

    token: PurchaseToken


class PurchaseAsset(PurchaseModel):
    """Exact purchased object identity exposed inside an authorized session."""

    asset_id: Identifier
    artifact_sha256: Digest
    byte_length: int = Field(ge=1)
    media_type: str = Field(min_length=3, max_length=128)


class PurchasedFile(PurchaseAsset):
    """A purchased object with the time at which its first download began.

    Portable references carry :class:`PurchaseAsset` alone, so the time never leaves the
    purchase session.
    """

    first_download_at: datetime | None = None

    @field_validator("first_download_at")
    @classmethod
    def aware_first_download(cls, value: datetime | None) -> datetime | None:
        """Express the time of the first download in UTC."""
        return None if value is None else _aware(value, "first_download_at")


class PurchaseSession(PurchaseModel):
    """Short-lived passwordless vault session and its immutable purchased set."""

    purchase_id: Identifier
    order_id: Identifier
    programme_id: Identifier
    programme_version: Identifier
    assets: tuple[PurchasedFile, ...] = Field(min_length=1, max_length=32)
    session_token: PurchaseToken
    expires_at: datetime

    @field_validator("assets")
    @classmethod
    def sorted_unique_assets(cls, values: tuple[PurchasedFile, ...]) -> tuple[PurchasedFile, ...]:
        """Keep the purchased set deterministic and free of duplicate identities."""
        identities = tuple(asset.asset_id for asset in values)
        if identities != tuple(sorted(set(identities))):
            raise ValueError("assets must be unique and ascending by asset_id")
        return values

    @field_validator("expires_at")
    @classmethod
    def aware_expiry(cls, value: datetime) -> datetime:
        """Require an absolute session expiry."""
        return _aware(value, "expires_at")


class PurchaseDownloadAuthorization(PurchaseModel):
    """Short-lived, exact-object authorization returned only inside the vault."""

    asset: PurchasedFile
    download_url: str = Field(min_length=1, max_length=4096)
    expires_at: datetime

    @field_validator("expires_at")
    @classmethod
    def aware_expiry(cls, value: datetime) -> datetime:
        """Require an absolute authorization expiry."""
        return _aware(value, "expires_at")


class PurchaseClaimRequest(PurchaseModel):
    """Bind the current passwordless purchase to an authenticated account."""

    idempotency_key: IdempotencyKey
