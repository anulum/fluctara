# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Passwordless Purchase Access Tests
"""Real-store guest purchase, recovery, session, claim, and revocation tests."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.commerce.object_storage import PrivateObjectDelivery
from fluctara.commerce.protected_file_delivery import ProtectedFileDelivery, ProtectedFileGone
from fluctara.commerce.purchase_access import (
    ACCESS_LIFETIME,
    MAX_RECOVERIES_PER_WINDOW,
    PurchaseAccessConflict,
    PurchaseAccessGone,
    PurchaseAccessNotFound,
    PurchaseAccessService,
    PurchaseAccessUnavailable,
)
from fluctara.commerce.purchase_policy import (
    PURCHASE_MEDIA_LICENCE_VERSION,
    PURCHASE_STATUTORY_RIGHTS_NOTICE_VERSION,
    PURCHASE_TERMS_VERSION,
)
from fluctara.commerce.store import CommerceStore, CommerceTransitionError
from fluctara.config import commerce_withdrawal_url
from fluctara.contracts.checkout import ProviderEvent, ReceiptSummary
from fluctara.contracts.commerce import (
    Entitlement,
    EntitlementState,
    OrderCreate,
    PaymentAttemptCreate,
    PaymentEventApply,
    PaymentState,
)
from fluctara.contracts.programme_catalogue import (
    AssetRole,
    ProgrammeAsset,
    ProgrammeSku,
    TaxBehaviour,
)
from fluctara.contracts.purchase_access import (
    PublicPurchaseCheckout,
    PublicPurchaseCreate,
    PurchaseAccessState,
    PurchasedFile,
    PurchaseDownloadAuthorization,
    PurchaseRecoveryRequest,
    PurchaseSession,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import (
    Base,
    CommerceEntitlementRecord,
    CommercePurchaseAccessRecord,
    ProgrammeAssetRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionStateRecord,
)
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from tests.purchase_ignored_event_support import assert_nonpurchase_event_ignored
from tests.unit.test_object_storage import object_origin, settings

MERCHANT = "merchant-main"
TOKEN_KEY = b"passwordless-purchase-test-key-32-bytes"
START = datetime(2026, 8, 26, 16, tzinfo=UTC)
SKU_ID = "sku-focus-chf"
ASSET_ID = "asset-focus-flac"
DIGEST = "a" * 64


@dataclass
class Clock:
    value: datetime = START

    def __call__(self) -> datetime:
        return self.value

    def advance(self, **kwargs: float) -> None:
        self.value += timedelta(**kwargs)


@dataclass
class PurchaseHarness:
    db: Session
    store: CommerceStore
    service: PurchaseAccessService
    mail: SQLiteMailStore
    clock: Clock
    asset: ProgrammeAsset


@pytest.fixture()
def purchase(tmp_path: Path) -> PurchaseHarness:
    engine = create_engine(sqlite_url_for_path(tmp_path / "purchase.db"))
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    asset = _seed_catalogue(db)
    clock = Clock()
    store = CommerceStore(db, token_key=TOKEN_KEY, now=clock)
    mail = SQLiteMailStore(str(tmp_path / "mail.db"))
    service = PurchaseAccessService(
        db,
        store=store,
        token_key=TOKEN_KEY,
        mail_store=mail,
        mail_service=MailService(mail),
        access_base_url="https://fluctara.test/purchase/access/",
        now=clock,
    )
    return PurchaseHarness(db, store, service, mail, clock, asset)


def _seed_catalogue(db: Session) -> ProgrammeAsset:
    sku = ProgrammeSku(
        sku_id=SKU_ID,
        programme_id="programme-focus",
        version="1.0.0",
        currency="CHF",
        unit_amount_minor=4900,
        tax_behaviour=TaxBehaviour.INCLUSIVE,
        created_at=START,
    )
    asset = ProgrammeAsset(
        asset_id=ASSET_ID,
        programme_id=sku.programme_id,
        version=sku.version,
        role=AssetRole.SOURCE_MASTER,
        artifact_sha256=DIGEST,
        media_type="audio/flac",
        byte_length=1024,
        created_at=START,
    )
    db.add_all(
        [
            ProgrammeSkuRecord(
                owner_id=MERCHANT,
                sku_id=sku.sku_id,
                programme_id=sku.programme_id,
                version=sku.version,
                sku_json=sku.model_dump_json(),
                created_at=START,
            ),
            ProgrammeAssetRecord(
                owner_id=MERCHANT,
                asset_id=asset.asset_id,
                programme_id=asset.programme_id,
                version=asset.version,
                asset_json=asset.model_dump_json(),
                artifact_sha256=asset.artifact_sha256,
                created_at=START,
            ),
            ProgrammeVersionStateRecord(
                owner_id=MERCHANT,
                programme_id=sku.programme_id,
                version=sku.version,
                state_revision=1,
                lifecycle="active",
                reason="test",
                changed_at=START,
            ),
        ]
    )
    db.commit()
    return asset


def _request(
    *, email: str = "buyer@example.com", key: str = "purchase-one"
) -> PublicPurchaseCreate:
    return PublicPurchaseCreate(
        idempotency_key=key,
        sku_id=SKU_ID,
        email=email,
        terms_version=PURCHASE_TERMS_VERSION,
        media_licence_version=PURCHASE_MEDIA_LICENCE_VERSION,
        statutory_rights_notice_version=PURCHASE_STATUTORY_RIGHTS_NOTICE_VERSION,
        immediate_digital_delivery_requested=True,
        statutory_rights_notice_acknowledged=True,
    )


def _prepared(
    harness: PurchaseHarness,
    request: PublicPurchaseCreate | None = None,
    asset_ids: tuple[str, ...] = (ASSET_ID,),
) -> tuple[str, str]:
    resolved = request or _request()
    created = harness.store.create_order(
        MERCHANT,
        None,
        OrderCreate(idempotency_key=resolved.idempotency_key, sku_id=resolved.sku_id),
    )
    assets = harness.service.resolve_assets(MERCHANT, created, {SKU_ID: asset_ids})
    purchase_id = harness.service.prepare(MERCHANT, created, resolved, assets)
    return purchase_id, created.order.order_id


def _provider_event(
    order_id: str,
    attempt_id: str,
    *,
    email: str | None = "buyer@example.com",
    verified: bool = True,
    event_type: Literal["order.created", "order.paid", "order.refunded"] = "order.paid",
) -> ProviderEvent:
    refunded = 4900 if event_type == "order.refunded" else 0
    return ProviderEvent(
        event_id=f"provider-{event_type}-{attempt_id}",
        event_type=event_type,
        occurred_at=START + timedelta(minutes=1),
        order_id=order_id,
        attempt_id=attempt_id,
        provider_checkout_id="polar-checkout",
        provider_order_id="polar-order",
        provider_product_id="polar-product",
        customer_email=email,
        customer_email_verified=verified,
        paid=event_type == "order.paid",
        receipt=ReceiptSummary(
            provider_order_id="polar-order",
            currency="CHF",
            subtotal_amount_minor=4900,
            tax_amount_minor=0,
            total_amount_minor=4900,
            refunded_amount_minor=refunded,
            receipt_available=True,
        ),
    )


def _activate(
    harness: PurchaseHarness,
    asset_ids: tuple[str, ...] = (ASSET_ID,),
) -> tuple[str, str, ProviderEvent]:
    purchase_id, order_id = _prepared(harness, asset_ids=asset_ids)
    attempt_id = "attempt-one"
    harness.store.create_payment_attempt(
        MERCHANT,
        purchase_id,
        order_id,
        PaymentAttemptCreate(idempotency_key="attempt-one", attempt_id=attempt_id),
    )
    event = _provider_event(order_id, attempt_id)
    harness.service.capture_payer(MERCHANT, event)
    harness.store.apply_payment_event(
        MERCHANT,
        "provider:polar:sandbox",
        order_id,
        attempt_id,
        PaymentEventApply(
            event_id="provider-checkout-created",
            provider_sequence=1,
            target=PaymentState.PENDING,
            occurred_at=START,
            reason_code="provider.checkout_created",
        ),
    )
    harness.store.apply_payment_event(
        MERCHANT,
        "provider:polar:sandbox",
        order_id,
        attempt_id,
        PaymentEventApply(
            event_id=event.event_id,
            provider_sequence=2,
            target=PaymentState.CAPTURED,
            occurred_at=event.occurred_at,
            reason_code="provider.order_paid",
        ),
    )
    harness.service.activate_paid(MERCHANT, event)
    return purchase_id, order_id, event


def _mailed_token(harness: PurchaseHarness, index: int = -1) -> str:
    message = harness.mail.list_outbox(status="queued")[index]
    return str(message["text_body"]).split("/purchase/access/", 1)[1].split(".", 1)[0]


def test_the_access_message_confirms_what_the_buyer_accepted(purchase: PurchaseHarness) -> None:
    """The buyer keeps the consent, its effect and the version of the terms by email."""
    _activate(purchase)
    text = str(purchase.mail.list_outbox(status="queued")[0]["text_body"])
    assert "you asked for delivery immediately after payment" in text
    assert "your right to withdraw within fourteen days ends when you download a file" in text
    assert f"terms of sale of {PURCHASE_TERMS_VERSION}: https://fluctara.com/terms-of-sale/" in text
    assert commerce_withdrawal_url() in text


def test_paid_purchase_recovers_exchanges_claims_and_revokes(purchase: PurchaseHarness) -> None:
    purchase_id, order_id, paid = _activate(purchase)
    purchase.service.capture_payer(MERCHANT, paid)
    purchase.service.activate_paid(MERCHANT, paid)
    assert len(purchase.mail.list_outbox(status="queued")) == 1

    token = _mailed_token(purchase)
    session = purchase.service.exchange(MERCHANT, token)
    assert session.purchase_id == purchase_id
    assert session.order_id == order_id
    assert tuple(asset.asset_id for asset in session.assets) == (ASSET_ID,)
    assert purchase.service.session(MERCHANT, session.session_token) == session

    claimed = purchase.service.claim(
        MERCHANT,
        "account-alice",
        session.session_token,
        "claim-to-account",
    )
    assert claimed.entitlements[0].subject_user_id == "account-alice"
    assert (
        purchase.service.claim(
            MERCHANT,
            "account-alice",
            session.session_token,
            "claim-to-account",
        )
        == claimed
    )

    assert purchase.service.recover(MERCHANT, "buyer@example.com").status == "accepted"
    recovery_token = _mailed_token(purchase)
    assert recovery_token != token
    recovered_session = purchase.service.exchange(MERCHANT, recovery_token)
    assert recovered_session.purchase_id == purchase_id

    refunded = _provider_event(order_id, paid.attempt_id, event_type="order.refunded")
    purchase.store.apply_payment_event(
        MERCHANT,
        "provider:polar:sandbox",
        order_id,
        paid.attempt_id,
        PaymentEventApply(
            event_id=refunded.event_id,
            provider_sequence=3,
            target=PaymentState.REFUNDED,
            occurred_at=refunded.occurred_at + timedelta(minutes=1),
            reason_code="provider.order_refunded",
        ),
    )
    purchase.service.revoke_from_refund(MERCHANT, refunded)
    with pytest.raises(PurchaseAccessNotFound, match="not found"):
        purchase.service.session(MERCHANT, recovered_session.session_token)


def test_prepare_and_checkout_binding_are_idempotent(purchase: PurchaseHarness) -> None:
    request = _request()
    purchase_id, _ = _prepared(purchase, request)
    replay_id, _ = _prepared(purchase, request)
    assert replay_id == purchase_id
    purchase.service.bind_checkout(MERCHANT, purchase_id, "checkout-one")
    purchase.service.bind_checkout(MERCHANT, purchase_id, "checkout-one")
    with pytest.raises(PurchaseAccessConflict, match="another checkout"):
        purchase.service.bind_checkout(MERCHANT, purchase_id, "checkout-two")


def test_purchase_session_preserves_the_complete_immutable_asset_set(
    purchase: PurchaseHarness,
) -> None:
    second = purchase.asset.model_copy(
        update={
            "asset_id": "asset-focus-mp3",
            "artifact_sha256": "b" * 64,
            "role": AssetRole.ENCODED_VARIANT,
            "codec": "mp3",
            "media_type": "audio/mpeg",
            "byte_length": 512,
        }
    )
    purchase.db.add(
        ProgrammeAssetRecord(
            owner_id=MERCHANT,
            asset_id=second.asset_id,
            programme_id=second.programme_id,
            version=second.version,
            asset_json=second.model_dump_json(),
            artifact_sha256=second.artifact_sha256,
            created_at=START,
        )
    )
    purchase.db.commit()

    _activate(purchase, asset_ids=(second.asset_id, ASSET_ID))
    session = purchase.service.exchange(MERCHANT, _mailed_token(purchase))
    assert tuple(asset.asset_id for asset in session.assets) == (ASSET_ID, second.asset_id)

    replay, _ = _prepared(purchase, asset_ids=(second.asset_id, ASSET_ID))
    assert replay == session.purchase_id
    with pytest.raises(PurchaseAccessNotFound, match="not found"):
        purchase.service.authorize_download(
            MERCHANT,
            session.session_token,
            "not-in-purchased-set",
        )


def test_prepare_rejects_changed_email_under_same_idempotency(purchase: PurchaseHarness) -> None:
    _prepared(purchase)
    with pytest.raises(PurchaseAccessConflict, match="idempotency"):
        _prepared(purchase, _request(email="other@example.com"))


def test_prepare_rejects_stale_public_contract(purchase: PurchaseHarness) -> None:
    request = _request().model_copy(update={"terms_version": "superseded"})

    with pytest.raises(CommerceTransitionError, match="not current"):
        _prepared(purchase, request)


def test_resolve_assets_rejects_missing_mapping(purchase: PurchaseHarness) -> None:
    created = purchase.store.create_order(
        MERCHANT,
        None,
        OrderCreate(idempotency_key="missing-map", sku_id=SKU_ID),
    )
    with pytest.raises(CommerceTransitionError, match="no private delivery"):
        purchase.service.resolve_assets(MERCHANT, created, {})


def test_resolve_assets_rejects_missing_record(purchase: PurchaseHarness) -> None:
    created = purchase.store.create_order(
        MERCHANT,
        None,
        OrderCreate(idempotency_key="missing-record", sku_id=SKU_ID),
    )
    with pytest.raises(CommerceTransitionError, match="not fully registered"):
        purchase.service.resolve_assets(MERCHANT, created, {SKU_ID: ("absent",)})


def test_prepare_rejects_account_order(purchase: PurchaseHarness) -> None:
    created = purchase.store.create_order(
        MERCHANT,
        "account-alice",
        OrderCreate(idempotency_key="account-order", sku_id=SKU_ID),
    )
    with pytest.raises(CommerceTransitionError, match="unbound guest"):
        purchase.service.prepare(
            MERCHANT,
            created,
            _request(key="account-order"),
            (purchase.asset,),
        )


def test_capture_payer_ignores_account_checkout_without_purchase(purchase: PurchaseHarness) -> None:
    """An account-only payer event preserves another guest's custody and access mail."""
    _activate(purchase)
    assert_nonpurchase_event_ignored(
        purchase, purchase.service.capture_payer, _provider_event("unknown", "attempt")
    )


def test_capture_payer_requires_email(purchase: PurchaseHarness) -> None:
    _, order_id = _prepared(purchase)
    with pytest.raises(CommerceTransitionError, match="no payer email"):
        purchase.service.capture_payer(
            MERCHANT,
            _provider_event(order_id, "attempt", email=None, verified=False),
        )


def test_capture_payer_accepts_matching_unverified_email(purchase: PurchaseHarness) -> None:
    _, order_id = _prepared(purchase)
    event = _provider_event(order_id, "attempt", verified=False)

    purchase.service.capture_payer(MERCHANT, event)

    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    assert row.payer_verified_at is not None
    assert row.payer_verified_at.replace(tzinfo=UTC) == event.occurred_at
    assert row.email_ciphertext != "buyer@example.com"


def test_capture_payer_accepts_checkout_email_correction_then_rejects_drift(
    purchase: PurchaseHarness,
) -> None:
    _, order_id = _prepared(purchase)
    corrected = _provider_event(order_id, "attempt", email="corrected@example.com")

    purchase.service.capture_payer(MERCHANT, corrected)
    purchase.service.capture_payer(MERCHANT, corrected)

    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    assert row.payer_email_digest is not None
    assert row.payer_email_digest != row.email_digest
    with pytest.raises(CommerceTransitionError, match="changed after verification"):
        purchase.service.capture_payer(
            MERCHANT, _provider_event(order_id, "attempt", email="other@example.com")
        )


def test_activate_ignores_nonpurchase_order(purchase: PurchaseHarness) -> None:
    """An account-only paid event cannot change another guest's access or entitlement."""
    _activate(purchase)
    assert_nonpurchase_event_ignored(
        purchase, purchase.service.activate_paid, _provider_event("unknown", "attempt")
    )


def test_activate_requires_captured_payer(purchase: PurchaseHarness) -> None:
    _, order_id = _prepared(purchase)
    with pytest.raises(CommerceTransitionError, match="not verified"):
        purchase.service.activate_paid(MERCHANT, _provider_event(order_id, "attempt"))


def test_revoke_ignores_nonpurchase_order(purchase: PurchaseHarness) -> None:
    """An account-only refund cannot revoke another guest's access or alter its mail."""
    _activate(purchase)
    assert_nonpurchase_event_ignored(
        purchase,
        purchase.service.revoke_from_refund,
        _provider_event("unknown", "attempt", event_type="order.refunded"),
    )


def test_recovery_is_constant_for_unknown_email(purchase: PurchaseHarness) -> None:
    assert purchase.service.recover(MERCHANT, "unknown@example.com").status == "accepted"
    assert purchase.mail.list_outbox(status="queued") == []


def test_exchange_rejects_unknown_token(purchase: PurchaseHarness) -> None:
    with pytest.raises(PurchaseAccessNotFound, match="not found"):
        purchase.service.exchange(MERCHANT, "x" * 32)


def test_exchange_rejects_expired_link(purchase: PurchaseHarness) -> None:
    _activate(purchase)
    token = _mailed_token(purchase)
    purchase.clock.advance(seconds=ACCESS_LIFETIME.total_seconds() + 1)
    with pytest.raises(PurchaseAccessGone, match="expired"):
        purchase.service.exchange(MERCHANT, token)


def test_session_rejects_expiry(purchase: PurchaseHarness) -> None:
    _activate(purchase)
    session = purchase.service.exchange(MERCHANT, _mailed_token(purchase))
    purchase.clock.advance(minutes=31)
    with pytest.raises(PurchaseAccessGone, match="expired"):
        purchase.service.session(MERCHANT, session.session_token)


def test_authorize_rejects_foreign_asset_and_missing_storage(purchase: PurchaseHarness) -> None:
    _activate(purchase)
    session = purchase.service.exchange(MERCHANT, _mailed_token(purchase))
    with pytest.raises(PurchaseAccessNotFound, match="not found"):
        purchase.service.authorize_download(MERCHANT, session.session_token, "foreign")
    with pytest.raises(PurchaseAccessUnavailable, match="not configured"):
        purchase.service.authorize_download(MERCHANT, session.session_token, ASSET_ID)


def test_recovery_rate_limit_is_durable_and_resets(purchase: PurchaseHarness) -> None:
    _activate(purchase)
    for _ in range(MAX_RECOVERIES_PER_WINDOW + 1):
        purchase.service.recover(MERCHANT, "buyer@example.com")
    assert len(purchase.mail.list_outbox(status="queued")) == 1 + MAX_RECOVERIES_PER_WINDOW
    purchase.clock.advance(hours=25)
    purchase.service.recover(MERCHANT, "buyer@example.com")
    assert len(purchase.mail.list_outbox(status="queued")) == 2 + MAX_RECOVERIES_PER_WINDOW


def test_purchase_access_expires_ninety_days_after_paid_event(
    purchase: PurchaseHarness,
) -> None:
    _activate(purchase)
    purchase.clock.value = START + timedelta(days=90, minutes=2)

    accepted = purchase.service.recover(MERCHANT, "buyer@example.com")

    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    assert accepted.status == "accepted"
    assert row.state == PurchaseAccessState.EXPIRED
    assert row.access_token_digest is None
    assert row.session_token_digest is None
    assert len(purchase.mail.list_outbox(status="queued")) == 1


def test_old_paid_event_never_activates_access(purchase: PurchaseHarness) -> None:
    purchase.clock.value = START + timedelta(days=91)

    _activate(purchase)

    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    assert row.state == PurchaseAccessState.EXPIRED
    assert row.access_token_digest is None
    assert purchase.mail.list_outbox(status="queued") == []


def test_recovery_revokes_active_row_without_activation_timestamp(
    purchase: PurchaseHarness,
) -> None:
    _activate(purchase)
    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    row.activated_at = None
    purchase.db.commit()

    assert purchase.service.recover(MERCHANT, "buyer@example.com").status == "accepted"
    assert row.state == PurchaseAccessState.REVOKED
    assert len(purchase.mail.list_outbox(status="queued")) == 1


def test_session_revokes_active_row_without_activation_timestamp(
    purchase: PurchaseHarness,
) -> None:
    _activate(purchase)
    session = purchase.service.exchange(MERCHANT, _mailed_token(purchase))
    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    row.activated_at = None
    purchase.db.commit()

    with pytest.raises(PurchaseAccessUnavailable, match="timestamp is unavailable"):
        purchase.service.session(MERCHANT, session.session_token)
    assert row.state == PurchaseAccessState.REVOKED


def test_access_and_session_tokens_are_clamped_to_purchase_end(
    purchase: PurchaseHarness,
) -> None:
    _activate(purchase)
    purchase.clock.value = START + timedelta(days=89, hours=23, minutes=41)
    purchase.service.recover(MERCHANT, "buyer@example.com")

    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    access_end = START + timedelta(days=90, minutes=1)
    assert row.access_expires_at is not None
    assert row.access_expires_at.replace(tzinfo=UTC) == access_end
    session = purchase.service.exchange(MERCHANT, _mailed_token(purchase))
    assert session.expires_at == access_end

    purchase.clock.value = access_end
    with pytest.raises(PurchaseAccessGone, match="window has expired"):
        purchase.service.session(MERCHANT, session.session_token)


def test_session_rejects_suspended_entitlement(purchase: PurchaseHarness) -> None:
    _activate(purchase)
    session = purchase.service.exchange(MERCHANT, _mailed_token(purchase))
    row = purchase.db.query(CommerceEntitlementRecord).one()
    entitlement = Entitlement.model_validate_json(row.snapshot_json)
    row.snapshot_json = entitlement.model_copy(
        update={"state": EntitlementState.SUSPENDED}
    ).model_dump_json()
    purchase.db.commit()
    with pytest.raises(PurchaseAccessGone, match="entitlement"):
        purchase.service.session(MERCHANT, session.session_token)


def test_asset_metadata_drift_fails_closed(purchase: PurchaseHarness) -> None:
    _activate(purchase)
    session = purchase.service.exchange(MERCHANT, _mailed_token(purchase))
    row = purchase.db.query(ProgrammeAssetRecord).one()
    asset = ProgrammeAsset.model_validate_json(row.asset_json)
    row.asset_json = asset.model_copy(update={"artifact_sha256": "f" * 64}).model_dump_json()
    purchase.db.commit()
    with pytest.raises(PurchaseAccessUnavailable, match="drifted"):
        purchase.service.session(MERCHANT, session.session_token)


def test_missing_asset_metadata_fails_closed(purchase: PurchaseHarness) -> None:
    _activate(purchase)
    session = purchase.service.exchange(MERCHANT, _mailed_token(purchase))
    purchase.db.query(ProgrammeAssetRecord).delete()
    purchase.db.commit()
    with pytest.raises(PurchaseAccessUnavailable, match="unavailable"):
        purchase.service.session(MERCHANT, session.session_token)


def test_encrypted_custody_rejects_tampering(purchase: PurchaseHarness) -> None:
    _activate(purchase)
    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    # Change a decoded payload byte rather than a Base64 padding bit, which a
    # lenient decoder may ignore without changing the authenticated ciphertext.
    body = bytearray(base64.urlsafe_b64decode(row.email_ciphertext.removeprefix("purchase1:")))
    body[len(body) // 2] ^= 0x01
    row.email_ciphertext = "purchase1:" + base64.urlsafe_b64encode(bytes(body)).decode("ascii")
    row.access_generation += 1
    row.access_token_digest = None
    purchase.db.commit()
    with pytest.raises(PurchaseAccessUnavailable, match="authentication"):
        purchase.service.activate_paid(
            MERCHANT,
            _provider_event(row.order_id, "attempt-one"),
        )


def test_constructor_rejects_short_key(purchase: PurchaseHarness) -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        PurchaseAccessService(
            purchase.db,
            store=purchase.store,
            token_key=b"short",
            mail_store=purchase.mail,
            mail_service=MailService(purchase.mail),
            access_base_url="https://fluctara.test/access/",
        )


def test_constructor_rejects_unsafe_access_url(purchase: PurchaseHarness) -> None:
    with pytest.raises(ValueError, match="HTTPS directory"):
        PurchaseAccessService(
            purchase.db,
            store=purchase.store,
            token_key=TOKEN_KEY,
            mail_store=purchase.mail,
            mail_service=MailService(purchase.mail),
            access_base_url="http://example.com/access",
        )


def test_constructor_accepts_local_http_directory(purchase: PurchaseHarness) -> None:
    service = PurchaseAccessService(
        purchase.db,
        store=purchase.store,
        token_key=TOKEN_KEY,
        mail_store=purchase.mail,
        mail_service=MailService(purchase.mail),
        access_base_url="http://localhost:3000/access/",
    )
    assert service.delivery_configured is False


def test_bind_checkout_rejects_unknown_purchase(purchase: PurchaseHarness) -> None:
    with pytest.raises(PurchaseAccessNotFound, match="not found"):
        purchase.service.bind_checkout(MERCHANT, "purchase-unknown", "checkout")


def test_unsupported_encrypted_custody_fails_closed(purchase: PurchaseHarness) -> None:
    _activate(purchase)
    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    row.email_ciphertext = "legacy-cleartext"
    row.access_generation += 1
    row.access_token_digest = None
    purchase.db.commit()
    with pytest.raises(PurchaseAccessUnavailable, match="unsupported"):
        purchase.service.activate_paid(MERCHANT, _provider_event(row.order_id, "attempt-one"))


def test_exchange_rejects_revoked_state_with_still_matching_token(
    purchase: PurchaseHarness,
) -> None:
    _activate(purchase)
    token = _mailed_token(purchase)
    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    row.state = PurchaseAccessState.REVOKED
    purchase.db.commit()
    with pytest.raises(PurchaseAccessGone, match="no longer active"):
        purchase.service.exchange(MERCHANT, token)


def test_resolve_assets_reject_record_from_another_programme(
    purchase: PurchaseHarness,
) -> None:
    created = purchase.store.create_order(
        MERCHANT,
        None,
        OrderCreate(idempotency_key="wrong-programme", sku_id=SKU_ID),
    )
    row = purchase.db.query(ProgrammeAssetRecord).one()
    asset = ProgrammeAsset.model_validate_json(row.asset_json)
    row.asset_json = asset.model_copy(update={"programme_id": "other"}).model_dump_json()
    purchase.db.commit()
    with pytest.raises(CommerceTransitionError, match="does not match"):
        purchase.service.resolve_assets(MERCHANT, created, {SKU_ID: (ASSET_ID,)})


def test_activate_requires_entitlement(purchase: PurchaseHarness) -> None:
    _, order_id = _prepared(purchase)
    event = _provider_event(order_id, "attempt")
    purchase.service.capture_payer(MERCHANT, event)
    with pytest.raises(CommerceTransitionError, match="entitlement is missing"):
        purchase.service.activate_paid(MERCHANT, event)


def test_activate_rejects_inactive_entitlement(purchase: PurchaseHarness) -> None:
    _activate(purchase)
    entitlement_row = purchase.db.query(CommerceEntitlementRecord).one()
    entitlement = Entitlement.model_validate_json(entitlement_row.snapshot_json)
    entitlement_row.snapshot_json = entitlement.model_copy(
        update={"state": EntitlementState.SUSPENDED}
    ).model_dump_json()
    access_row = purchase.db.query(CommercePurchaseAccessRecord).one()
    access_row.access_token_digest = None
    purchase.db.commit()
    with pytest.raises(CommerceTransitionError, match="not active"):
        purchase.service.activate_paid(
            MERCHANT,
            _provider_event(access_row.order_id, "attempt-one"),
        )


def test_activate_rejects_revoked_purchase(purchase: PurchaseHarness) -> None:
    _activate(purchase)
    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    row.state = PurchaseAccessState.REVOKED
    row.access_token_digest = None
    purchase.db.commit()
    with pytest.raises(CommerceTransitionError, match="cannot be reactivated"):
        purchase.service.activate_paid(MERCHANT, _provider_event(row.order_id, "attempt-one"))


def test_authorize_returns_real_private_object_signature(purchase: PurchaseHarness) -> None:
    with object_origin() as endpoint:
        purchase.service = PurchaseAccessService(
            purchase.db,
            store=purchase.store,
            token_key=TOKEN_KEY,
            mail_store=purchase.mail,
            mail_service=MailService(purchase.mail),
            access_base_url="https://fluctara.test/purchase/access/",
            object_delivery=PrivateObjectDelivery(settings(endpoint)),
            now=purchase.clock,
        )
        _activate(purchase)
        session = purchase.service.exchange(MERCHANT, _mailed_token(purchase))
        authorized = purchase.service.authorize_download(MERCHANT, session.session_token, ASSET_ID)
        issued = purchase.clock.value
        purchase.clock.advance(minutes=2)
        repeated = purchase.service.authorize_download(MERCHANT, session.session_token, ASSET_ID)
    assert authorized.asset.asset_id == ASSET_ID
    assert "X-Amz-Signature=" in authorized.download_url
    # The object store does not report the transfer: the first address counts, a later one not.
    assert session.assets[0].first_download_at is None
    assert repeated.asset.first_download_at == issued
    stored = purchase.service.session(MERCHANT, session.session_token)
    assert stored.assets[0].first_download_at == issued


def test_authorize_maps_private_delivery_failure_to_service_error(
    purchase: PurchaseHarness,
    tmp_path: Path,
) -> None:
    purchase.service = PurchaseAccessService(
        purchase.db,
        store=purchase.store,
        token_key=TOKEN_KEY,
        mail_store=purchase.mail,
        mail_service=MailService(purchase.mail),
        access_base_url="https://fluctara.test/purchase/access/",
        file_delivery=ProtectedFileDelivery(
            root=tmp_path,
            token_key=TOKEN_KEY,
            download_base_url="https://fluctara.test/api/v1/public-purchases/downloads/",
        ),
        now=purchase.clock,
    )
    _activate(purchase)
    session = purchase.service.exchange(MERCHANT, _mailed_token(purchase))

    with pytest.raises(PurchaseAccessUnavailable, match="unavailable"):
        purchase.service.authorize_download(MERCHANT, session.session_token, ASSET_ID)


def test_authorize_maps_delivery_expiry_to_gone(
    purchase: PurchaseHarness,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    delivery = ProtectedFileDelivery(
        root=tmp_path,
        token_key=TOKEN_KEY,
        download_base_url="https://fluctara.test/api/v1/public-purchases/downloads/",
    )
    purchase.service = PurchaseAccessService(
        purchase.db,
        store=purchase.store,
        token_key=TOKEN_KEY,
        mail_store=purchase.mail,
        mail_service=MailService(purchase.mail),
        access_base_url="https://fluctara.test/purchase/access/",
        file_delivery=delivery,
        now=purchase.clock,
    )
    _activate(purchase)
    session = purchase.service.exchange(MERCHANT, _mailed_token(purchase))

    def expired(*_args: object, **_kwargs: object) -> None:
        raise ProtectedFileGone("purchase access window has expired")

    monkeypatch.setattr(delivery, "authorize", expired)
    with pytest.raises(PurchaseAccessGone, match="window has expired"):
        purchase.service.authorize_download(MERCHANT, session.session_token, ASSET_ID)


def test_session_rejects_revoked_purchase_with_matching_token(purchase: PurchaseHarness) -> None:
    _activate(purchase)
    session = purchase.service.exchange(MERCHANT, _mailed_token(purchase))
    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    row.state = PurchaseAccessState.REVOKED
    purchase.db.commit()
    with pytest.raises(PurchaseAccessGone, match="no longer active"):
        purchase.service.session(MERCHANT, session.session_token)


def test_encrypted_custody_rejects_too_short_payload(purchase: PurchaseHarness) -> None:
    _activate(purchase)
    row = purchase.db.query(CommercePurchaseAccessRecord).one()
    row.email_ciphertext = "purchase1:YQ=="
    row.access_generation += 1
    row.access_token_digest = None
    purchase.db.commit()
    with pytest.raises(PurchaseAccessUnavailable, match="authentication"):
        purchase.service.activate_paid(MERCHANT, _provider_event(row.order_id, "attempt-one"))


def test_real_database_integrity_failure_maps_to_purchase_conflict(
    purchase: PurchaseHarness,
) -> None:
    _activate(purchase)
    duplicate = ProgrammeAssetRecord(
        owner_id=MERCHANT,
        asset_id="duplicate-id",
        programme_id="programme-focus",
        version="1.0.0",
        asset_json=purchase.asset.model_copy(update={"asset_id": "duplicate-id"}).model_dump_json(),
        artifact_sha256=purchase.asset.artifact_sha256,
        created_at=START,
    )
    purchase.db.add(duplicate)
    with pytest.raises(PurchaseAccessConflict, match="recovery conflicts"):
        purchase.service.recover(MERCHANT, "buyer@example.com")


def test_purchase_contracts_normalize_email_and_absolute_times() -> None:
    request = _request(email="Buyer@EXAMPLE.COM")
    assert request.email == "Buyer@example.com"
    assert PurchaseRecoveryRequest(email="Buyer@EXAMPLE.COM").email == "Buyer@example.com"
    checkout = PublicPurchaseCheckout(
        purchase_id="purchase-one",
        checkout_id="checkout-one",
        redirect_url="https://sandbox.polar.sh/checkout/polar_c_one",
        expires_at=START,
    )
    authorization = PurchaseDownloadAuthorization.model_validate(
        {
            "asset": {
                "asset_id": ASSET_ID,
                "artifact_sha256": DIGEST,
                "byte_length": 1024,
                "media_type": "audio/flac",
            },
            "download_url": "https://private.example/object",
            "expires_at": START,
        }
    )
    assert checkout.expires_at.tzinfo is UTC
    assert authorization.expires_at.tzinfo is UTC


def test_purchase_session_rejects_duplicate_or_unsorted_asset_identity() -> None:
    first = PurchasedFile(
        asset_id="asset-a",
        artifact_sha256="a" * 64,
        byte_length=1,
        media_type="audio/flac",
    )
    second = first.model_copy(update={"asset_id": "asset-b", "artifact_sha256": "b" * 64})
    common = {
        "purchase_id": "purchase-one",
        "order_id": "order-one",
        "programme_id": "programme-one",
        "programme_version": "1.0.0",
        "session_token": "s" * 32,
        "expires_at": START,
    }
    with pytest.raises(ValueError, match="unique and ascending"):
        PurchaseSession.model_validate({**common, "assets": (first, first)})
    with pytest.raises(ValueError, match="unique and ascending"):
        PurchaseSession.model_validate({**common, "assets": (second, first)})


def test_the_first_download_time_of_a_file_is_absolute() -> None:
    """A time without an offset is refused, another offset is expressed in UTC."""
    file = {
        "asset_id": "asset-a",
        "artifact_sha256": "a" * 64,
        "byte_length": 1,
        "media_type": "audio/flac",
    }
    with pytest.raises(ValueError, match="first_download_at must include a UTC offset"):
        PurchasedFile.model_validate({**file, "first_download_at": "2026-12-25T10:00:00"})
    shown = PurchasedFile.model_validate({**file, "first_download_at": "2026-12-25T10:00:00+02:00"})
    assert shown.model_dump(mode="json")["first_download_at"] == "2026-12-25T08:00:00Z"


def test_purchase_contract_rejects_surrounding_email_whitespace() -> None:
    with pytest.raises(ValueError, match="normalized address"):
        _request(email=" buyer@example.com")


def test_purchase_contract_rejects_structurally_invalid_email() -> None:
    with pytest.raises(ValueError, match="normalized address"):
        _request(email="buyer@example")


def test_purchase_contracts_reject_naive_absolute_times() -> None:
    with pytest.raises(ValueError, match="UTC offset"):
        PublicPurchaseCheckout(
            purchase_id="purchase-one",
            checkout_id="checkout-one",
            redirect_url="https://sandbox.polar.sh/checkout/polar_c_one",
            expires_at=datetime(2026, 8, 26, 16),
        )
    with pytest.raises(ValueError, match="UTC offset"):
        PurchaseDownloadAuthorization.model_validate(
            {
                "asset": {
                    "asset_id": ASSET_ID,
                    "artifact_sha256": DIGEST,
                    "byte_length": 1024,
                    "media_type": "audio/flac",
                },
                "download_url": "https://private.example/object",
                "expires_at": datetime(2026, 8, 26, 16),
            }
        )
