# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Commerce ORM models
"""Commerce ORM models."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from fluctara.db.orm.base import Base, _utcnow


class CommerceOrderRecord(Base):
    """Current one-time order snapshot with a digest-only claim secret."""

    __tablename__ = "commerce_orders"
    __table_args__ = (
        Index("uq_commerce_order_merchant_id", "merchant_id", "order_id", unique=True),
        Index("ix_commerce_order_customer", "merchant_id", "customer_id", "created_at"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    customer_id: Mapped[str | None] = mapped_column(String(128))
    claim_secret_sha256: Mapped[str | None] = mapped_column(String(64))
    sku_id: Mapped[str] = mapped_column(String(128), nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommercePaymentAttemptRecord(Base):
    """Current provider-independent payment-attempt snapshot."""

    __tablename__ = "commerce_payment_attempts"
    __table_args__ = (
        Index("uq_commerce_attempt_merchant_id", "merchant_id", "attempt_id", unique=True),
        Index("ix_commerce_attempt_order", "merchant_id", "order_id", "created_at"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    attempt_id: Mapped[str] = mapped_column(String(128), nullable=False)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    provider_sequence: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommerceEntitlementRecord(Base):
    """Current one-time entitlement snapshot, independent of subscriptions."""

    __tablename__ = "commerce_entitlements"
    __table_args__ = (
        Index(
            "uq_commerce_entitlement_order",
            "merchant_id",
            "order_id",
            unique=True,
        ),
        Index("ix_commerce_entitlement_subject", "merchant_id", "subject_user_id"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    entitlement_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    subject_user_id: Mapped[str | None] = mapped_column(String(128))
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommerceDownloadGrantRecord(Base):
    """Digest-only bounded grant; no asset body or delivery URL is stored."""

    __tablename__ = "commerce_download_grants"
    __table_args__ = (
        Index("uq_commerce_grant_merchant_id", "merchant_id", "grant_id", unique=True),
        Index("uq_commerce_grant_secret", "secret_sha256", unique=True),
        Index("ix_commerce_grant_entitlement", "merchant_id", "entitlement_id"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    grant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    entitlement_id: Mapped[str] = mapped_column(String(128), nullable=False)
    subject_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    secret_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommerceEventRecord(Base):
    """Append-only predecessor-linked commerce mutation event."""

    __tablename__ = "commerce_events"
    __table_args__ = (
        Index("uq_commerce_event_merchant_id", "merchant_id", "event_id", unique=True),
        Index("ix_commerce_event_order", "merchant_id", "order_id", "sequence"),
    )

    sequence: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(128), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    previous_event_sha256: Mapped[str | None] = mapped_column(String(64))
    event_sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)


class CommerceReplayRecord(Base):
    """Durable owner-scoped idempotency result without bearer secrets."""

    __tablename__ = "commerce_replays"
    __table_args__ = (
        Index(
            "uq_commerce_replay_merchant_key",
            "merchant_id",
            "idempotency_key",
            unique=True,
        ),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    response_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommerceCheckoutRecord(Base):
    """Account-bound Polar sandbox checkout without credential material."""

    __tablename__ = "commerce_checkouts"
    __table_args__ = (
        Index("uq_commerce_checkout_merchant_id", "merchant_id", "checkout_id", unique=True),
        Index(
            "uq_commerce_checkout_provider_id",
            "provider",
            "provider_checkout_id",
            unique=True,
        ),
        Index("ix_commerce_checkout_order", "merchant_id", "order_id", "created_at"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    checkout_id: Mapped[str] = mapped_column(String(128), nullable=False)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    attempt_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    customer_id: Mapped[str] = mapped_column(String(128), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_checkout_id: Mapped[str] = mapped_column(String(256), nullable=False)
    provider_product_id: Mapped[str] = mapped_column(String(256), nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommerceProviderEventRecord(Base):
    """Signed-provider event journal with bounded retry/dead-letter state."""

    __tablename__ = "commerce_provider_events"
    __table_args__ = (
        Index("uq_commerce_provider_event", "provider", "event_id", unique=True),
        Index("ix_commerce_provider_event_recovery", "state", "next_retry_at", "received_at"),
        Index("ix_commerce_provider_event_order", "merchant_id", "order_id", "received_at"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    event_id: Mapped[str] = mapped_column(String(256), nullable=False)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    attempt_id: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    event_json: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CommerceDeliveryRecord(Base):
    """Digest-bound resumable delivery ticket without bearer token material."""

    __tablename__ = "commerce_deliveries"
    __table_args__ = (
        Index("uq_commerce_delivery_merchant_id", "merchant_id", "delivery_id", unique=True),
        Index("uq_commerce_delivery_token", "token_sha256", unique=True),
        Index(
            "ix_commerce_delivery_subject",
            "merchant_id",
            "subject_user_id",
            "created_at",
        ),
        Index("ix_commerce_delivery_entitlement", "merchant_id", "entitlement_id"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    delivery_id: Mapped[str] = mapped_column(String(128), nullable=False)
    entitlement_id: Mapped[str] = mapped_column(String(128), nullable=False)
    subject_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    asset_id: Mapped[str] = mapped_column(String(128), nullable=False)
    token_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    request_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CommercePurchaseAccessRecord(Base):
    """Encrypted payer custody and digest-only passwordless access state."""

    __tablename__ = "commerce_purchase_access"
    __table_args__ = (
        Index("uq_commerce_purchase_access_id", "merchant_id", "purchase_id", unique=True),
        Index("uq_commerce_purchase_access_order", "merchant_id", "order_id", unique=True),
        Index("ix_commerce_purchase_access_email", "merchant_id", "email_digest", "created_at"),
        Index(
            "ix_commerce_purchase_access_payer_email",
            "merchant_id",
            "payer_email_digest",
            "created_at",
        ),
        Index("uq_commerce_purchase_access_token", "access_token_digest", unique=True),
        Index("uq_commerce_purchase_session_token", "session_token_digest", unique=True),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    purchase_id: Mapped[str] = mapped_column(String(128), nullable=False)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    checkout_id: Mapped[str | None] = mapped_column(String(128))
    email_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    payer_email_digest: Mapped[str | None] = mapped_column(String(64))
    email_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    claim_token_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    consent_json: Mapped[str] = mapped_column(Text, nullable=False)
    consent_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    access_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    access_token_digest: Mapped[str | None] = mapped_column(String(64))
    access_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    session_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    session_token_digest: Mapped[str | None] = mapped_column(String(64))
    session_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recovery_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    recovery_window_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payer_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommercePurchaseAssetRecord(Base):
    """Asset-set member captured when a guest order is prepared.

    Only ``first_download_at`` changes later, once, when the file first leaves the server.
    """

    __tablename__ = "commerce_purchase_assets"
    __table_args__ = (
        Index(
            "uq_commerce_purchase_asset",
            "merchant_id",
            "purchase_id",
            "asset_id",
            unique=True,
        ),
        Index("ix_commerce_purchase_asset_purchase", "merchant_id", "purchase_id"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    purchase_id: Mapped[str] = mapped_column(String(128), nullable=False)
    asset_id: Mapped[str] = mapped_column(String(128), nullable=False)
    asset_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    first_download_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommerceWithdrawalRecord(Base):
    """A consumer's sealed statement that they withdraw from a contract."""

    __tablename__ = "commerce_withdrawals"
    __table_args__ = (
        Index("uq_commerce_withdrawal_id", "merchant_id", "statement_id", unique=True),
        Index("ix_commerce_withdrawal_email", "merchant_id", "email_digest", "received_at"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    statement_id: Mapped[str] = mapped_column(String(32), nullable=False)
    email_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    statement_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    statement_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
