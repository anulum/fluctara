# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One-Time Commerce Store Tests
"""State transitions, persistence, replay, BOLA, and bearer-secret custody."""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from fluctara.commerce.store import (
    CommerceConflictError,
    CommerceNotFoundError,
    CommerceStore,
    CommerceTransitionError,
)
from fluctara.contracts.commerce import (
    ClaimOrder,
    DownloadGrantCreate,
    DownloadGrantRedeem,
    EntitlementRevoke,
    EntitlementState,
    GiftState,
    OrderCreate,
    OrderCreated,
    OrderState,
    OrderView,
    PartialRefundRecord,
    PaymentAttemptCreate,
    PaymentEventApply,
    PaymentState,
    commerce_digest,
)
from fluctara.contracts.programme_catalogue import (
    AssetRole,
    LocalSkuStatus,
    ProgrammeAsset,
    ProgrammeSku,
    TaxBehaviour,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import (
    Base,
    CommerceEntitlementRecord,
    CommerceOrderRecord,
    ProgrammeAssetRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionStateRecord,
)

MERCHANT = "merchant-main"
TOKEN_KEY = b"commerce-test-key-material-32-bytes!!"
START = datetime(2026, 8, 8, 20, 0, tzinfo=UTC)


class Clock:
    """Mutable deterministic clock."""

    def __init__(self) -> None:
        self.value = START

    def __call__(self) -> datetime:
        return self.value

    def advance(self, **kwargs: float) -> None:
        self.value += timedelta(**kwargs)


@pytest.fixture()
def commerce(tmp_path: Path) -> tuple[sessionmaker[Session], CommerceStore, Clock, Path]:
    path = tmp_path / "commerce.db"
    engine = create_engine(
        sqlite_url_for_path(path),
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = factory()
    _seed_catalogue(db)
    clock = Clock()
    return factory, CommerceStore(db, token_key=TOKEN_KEY, now=clock), clock, path


def _seed_catalogue(
    db: Session,
    *,
    sku_id: str = "sku-focus-chf",
    lifecycle: str = "active",
    include_asset: bool = True,
    asset_role: AssetRole = AssetRole.SOURCE_MASTER,
    sku_status: LocalSkuStatus = LocalSkuStatus.LOCAL_DRAFT,
) -> None:
    programme_id = "programme-focus" if sku_id == "sku-focus-chf" else f"programme-{sku_id}"
    asset_id = "asset-focus-flac" if sku_id == "sku-focus-chf" else f"asset-{sku_id}"
    sku = ProgrammeSku(
        sku_id=sku_id,
        programme_id=programme_id,
        version="1.0.0",
        currency="CHF",
        unit_amount_minor=4900,
        tax_behaviour=TaxBehaviour.INCLUSIVE,
        status=sku_status,
        created_at=START,
    )
    db.add(
        ProgrammeSkuRecord(
            owner_id=MERCHANT,
            sku_id=sku_id,
            programme_id=sku.programme_id,
            version=sku.version,
            sku_json=sku.model_dump_json(),
            created_at=START,
        )
    )
    db.add(
        ProgrammeVersionStateRecord(
            owner_id=MERCHANT,
            programme_id=sku.programme_id,
            version=sku.version,
            state_revision=1,
            lifecycle=lifecycle,
            reason="test",
            changed_at=START,
        )
    )
    if include_asset:
        artifact_sha256 = hashlib.sha256(sku_id.encode()).hexdigest()
        asset = ProgrammeAsset(
            asset_id=asset_id,
            programme_id=sku.programme_id,
            version=sku.version,
            role=asset_role,
            artifact_sha256=artifact_sha256,
            media_type="audio/flac" if asset_role is AssetRole.SOURCE_MASTER else "image/png",
            byte_length=1024,
            created_at=START,
        )
        db.add(
            ProgrammeAssetRecord(
                owner_id=MERCHANT,
                asset_id=asset_id,
                programme_id=sku.programme_id,
                version=sku.version,
                asset_json=asset.model_dump_json(),
                artifact_sha256=artifact_sha256,
                created_at=START,
            )
        )
    db.commit()


def _create_order(
    store: CommerceStore,
    user_id: str | None = "alice",
    **kwargs: bool,
) -> OrderCreated:
    return store.create_order(
        MERCHANT,
        user_id,
        OrderCreate(
            idempotency_key=f"order.create.{user_id or 'guest'}.{int(kwargs.get('gift', False))}",
            sku_id="sku-focus-chf",
            gift=kwargs.get("gift", False),
        ),
    )


def _attempt(store: CommerceStore, order_id: str, suffix: str = "1") -> str:
    attempt_id = f"attempt-{suffix}"
    view = store.create_payment_attempt(
        MERCHANT,
        "operator",
        order_id,
        PaymentAttemptCreate(
            idempotency_key=f"attempt.create.{suffix}",
            attempt_id=attempt_id,
        ),
    )
    assert any(attempt.attempt_id == attempt_id for attempt in view.payment_attempts)
    return attempt_id


def _event(
    store: CommerceStore,
    order_id: str,
    attempt_id: str,
    sequence: int,
    target: PaymentState,
    *,
    event_id: str | None = None,
) -> OrderView:
    return store.apply_payment_event(
        MERCHANT,
        "operator",
        order_id,
        attempt_id,
        PaymentEventApply(
            event_id=event_id or f"provider-event-{attempt_id}-{sequence}-{target.value}",
            provider_sequence=sequence,
            target=target,
            occurred_at=START + timedelta(seconds=sequence),
            reason_code=f"provider.{target.value}",
        ),
    )


def _partial_refund(store: CommerceStore, order_id: str, event_id: str) -> OrderView:
    return store.record_partial_refund(
        MERCHANT,
        "provider:polar:sandbox",
        order_id,
        PartialRefundRecord(
            event_id=event_id,
            refunded_amount_minor=100,
            occurred_at=START + timedelta(seconds=10),
        ),
    )


def test_a_partial_refund_is_recorded_without_any_state_change(
    commerce: tuple[sessionmaker[Session], CommerceStore, Clock, Path],
) -> None:
    """The refund joins the audit chain; order, payment and entitlement are unchanged."""
    _factory, store, _clock, _db_path = commerce
    order_id = _create_order(store).order.order_id
    attempt_id = _attempt(store, order_id)
    with pytest.raises(CommerceTransitionError, match="entitlement is missing"):
        _partial_refund(store, order_id, "partial-before-capture")
    _event(store, order_id, attempt_id, 2, PaymentState.PENDING)
    captured = _event(store, order_id, attempt_id, 3, PaymentState.CAPTURED)
    recorded = _partial_refund(store, order_id, "partial-1")
    assert recorded.events[-1].action == "payment.partial_refund"
    assert recorded.events[-1].reason_code == "provider.order_partially_refunded"
    assert recorded.order == captured.order
    assert recorded.payment_attempts == captured.payment_attempts
    assert recorded.entitlements == captured.entitlements
    assert _partial_refund(store, order_id, "partial-1") == recorded
    with pytest.raises(CommerceNotFoundError):
        _partial_refund(store, "missing-order", "partial-2")


def test_account_order_capture_grant_replay_dispute_refund_and_restart(
    commerce: tuple[sessionmaker[Session], CommerceStore, Clock, Path],
) -> None:
    factory, store, clock, db_path = commerce
    created = _create_order(store)
    assert created.claim_token is None
    assert _create_order(store).order == created.order
    order_id = created.order.order_id
    attempt_id = _attempt(store, order_id)
    replayed_attempt = store.create_payment_attempt(
        MERCHANT,
        "operator",
        order_id,
        PaymentAttemptCreate(
            idempotency_key="attempt.create.1",
            attempt_id="attempt-1",
        ),
    )
    assert len(replayed_attempt.payment_attempts) == 1
    _event(store, order_id, attempt_id, 2, PaymentState.PENDING)
    stale = _event(
        store,
        order_id,
        attempt_id,
        1,
        PaymentState.AUTHORISED,
        event_id="provider-event-stale",
    )
    assert stale.payment_attempts[0].state is PaymentState.PENDING
    captured = _event(store, order_id, attempt_id, 3, PaymentState.CAPTURED)
    assert captured.order.state is OrderState.FULFILLED
    entitlement = captured.entitlements[0]
    assert entitlement.subject_user_id == "alice"
    assert entitlement.coexists_with_subscription is True

    issued = store.issue_download_grant(
        MERCHANT,
        "alice",
        DownloadGrantCreate(
            idempotency_key="grant.create.account.1",
            entitlement_id=entitlement.entitlement_id,
            asset_ids=("asset-focus-flac",),
            expires_at=clock.value + timedelta(hours=1),
            max_uses=2,
        ),
    )
    replayed = store.issue_download_grant(
        MERCHANT,
        "alice",
        DownloadGrantCreate(
            idempotency_key="grant.create.account.1",
            entitlement_id=entitlement.entitlement_id,
            asset_ids=("asset-focus-flac",),
            expires_at=clock.value + timedelta(hours=1),
            max_uses=2,
        ),
    )
    assert replayed == issued
    first = store.redeem_download_grant(
        MERCHANT,
        "alice",
        DownloadGrantRedeem(idempotency_key="grant.redeem.1", secret=issued.secret),
    )
    assert first.remaining_uses == 1
    assert (
        store.redeem_download_grant(
            MERCHANT,
            "alice",
            DownloadGrantRedeem(idempotency_key="grant.redeem.1", secret=issued.secret),
        )
        == first
    )
    second = store.redeem_download_grant(
        MERCHANT,
        "alice",
        DownloadGrantRedeem(idempotency_key="grant.redeem.2", secret=issued.secret),
    )
    assert second.remaining_uses == 0
    with pytest.raises(CommerceTransitionError, match="not active"):
        store.redeem_download_grant(
            MERCHANT,
            "alice",
            DownloadGrantRedeem(idempotency_key="grant.redeem.3", secret=issued.secret),
        )

    disputed = _event(store, order_id, attempt_id, 4, PaymentState.DISPUTED)
    assert disputed.order.state is OrderState.DISPUTED
    assert disputed.entitlements[0].state.value == "suspended"
    won = _event(store, order_id, attempt_id, 5, PaymentState.CAPTURED)
    assert won.entitlements[0].state.value == "active"
    refunded = _event(store, order_id, attempt_id, 6, PaymentState.REFUNDED)
    assert refunded.order.state is OrderState.REFUNDED
    assert refunded.entitlements[0].state.value == "refunded"
    assert refunded.grants[0].state.value == "consumed"
    assert store.list_orders(MERCHANT, "alice")[0].order.order_id == order_id

    restarted = CommerceStore(factory(), token_key=TOKEN_KEY, now=clock)
    assert restarted.get_order(MERCHANT, "alice", order_id) == refunded
    raw = db_path.read_bytes()
    assert issued.secret.encode() not in raw
    with factory() as db:
        replay_json = " ".join(
            row[0] for row in db.execute(text("SELECT response_json FROM commerce_replays"))
        )
    assert issued.secret not in replay_json


def test_guest_and_gift_claim_bind_once_and_keep_bola_closed(
    commerce: tuple[sessionmaker[Session], CommerceStore, Clock, Path],
) -> None:
    _, store, _, _ = commerce
    guest = _create_order(store, None)
    assert guest.claim_token is not None
    guest_attempt = _attempt(store, guest.order.order_id, "guest")
    paid_guest = _event(store, guest.order.order_id, guest_attempt, 1, PaymentState.PENDING)
    paid_guest = _event(store, guest.order.order_id, guest_attempt, 2, PaymentState.CAPTURED)
    assert paid_guest.entitlements[0].state.value == "pending_claim"
    guest_claim = ClaimOrder(
        idempotency_key="guest.claim.account.1",
        order_id=guest.order.order_id,
        claim_token=guest.claim_token,
    )
    claimed = store.claim_order(MERCHANT, "guest-owner", guest_claim)
    assert store.claim_order(MERCHANT, "guest-owner", guest_claim) == claimed
    assert claimed.order.purchaser_user_id == "guest-owner"
    assert claimed.entitlements[0].subject_user_id == "guest-owner"
    with pytest.raises(CommerceNotFoundError, match="order not found"):
        store.get_order(MERCHANT, "attacker", guest.order.order_id)
    with pytest.raises(CommerceNotFoundError, match="claim not found"):
        store.claim_order(
            MERCHANT,
            "attacker",
            ClaimOrder(
                idempotency_key="guest.claim.attacker.1",
                order_id=guest.order.order_id,
                claim_token=guest.claim_token,
            ),
        )

    gift = _create_order(store, "giver", gift=True)
    assert gift.claim_token is not None
    with pytest.raises(CommerceTransitionError, match="before capture"):
        store.claim_order(
            MERCHANT,
            "recipient",
            ClaimOrder(
                idempotency_key="gift.claim.before.capture.1",
                order_id=gift.order.order_id,
                claim_token=gift.claim_token,
            ),
        )
    gift_attempt = _attempt(store, gift.order.order_id, "gift")
    _event(store, gift.order.order_id, gift_attempt, 1, PaymentState.PENDING)
    _event(store, gift.order.order_id, gift_attempt, 2, PaymentState.CAPTURED)
    gift_claimed = store.claim_order(
        MERCHANT,
        "recipient",
        ClaimOrder(
            idempotency_key="gift.claim.recipient.1",
            order_id=gift.order.order_id,
            claim_token=gift.claim_token,
        ),
    )
    assert gift_claimed.order.gift_state is GiftState.CLAIMED
    assert gift_claimed.entitlements[0].subject_user_id == "recipient"
    assert store.get_order(MERCHANT, "giver", gift.order.order_id).order == gift_claimed.order
    assert store.get_order(MERCHANT, "recipient", gift.order.order_id).order == gift_claimed.order
    gift_grant = store.issue_download_grant(
        MERCHANT,
        "recipient",
        DownloadGrantCreate(
            idempotency_key="gift.grant.active.1",
            entitlement_id=gift_claimed.entitlements[0].entitlement_id,
            asset_ids=("asset-focus-flac",),
            expires_at=START + timedelta(hours=1),
            max_uses=1,
        ),
    )
    assert gift_grant.grant.state.value == "active"
    gift_refund = _event(store, gift.order.order_id, gift_attempt, 3, PaymentState.REFUNDED)
    assert gift_refund.order.gift_state is GiftState.REVOKED
    assert gift_refund.grants[0].state.value == "revoked"
    with pytest.raises(CommerceNotFoundError, match="claim not found"):
        store.claim_order(
            MERCHANT,
            "attacker",
            ClaimOrder(
                idempotency_key="gift.claim.after.refund.1",
                order_id=gift.order.order_id,
                claim_token=gift.claim_token,
            ),
        )


def test_invalid_catalogue_transitions_idempotency_and_grant_scope_fail_closed(
    commerce: tuple[sessionmaker[Session], CommerceStore, Clock, Path],
) -> None:
    factory, store, clock, _ = commerce
    with pytest.raises(CommerceNotFoundError, match="SKU"):
        store.create_order(
            MERCHANT,
            "alice",
            OrderCreate(idempotency_key="missing.sku.order.1", sku_id="sku-missing"),
        )
    with pytest.raises(CommerceTransitionError, match="guest gift"):
        store.create_order(
            MERCHANT,
            None,
            OrderCreate(idempotency_key="guest.gift.invalid.1", sku_id="sku-focus-chf", gift=True),
        )
    with factory() as db:
        _seed_catalogue(db, sku_id="sku-inactive", lifecycle="draft")
    with pytest.raises(CommerceTransitionError, match="not active"):
        store.create_order(
            MERCHANT,
            "alice",
            OrderCreate(idempotency_key="inactive.sku.order.1", sku_id="sku-inactive"),
        )
    with factory() as db:
        _seed_catalogue(
            db,
            sku_id="sku-withdrawn",
            sku_status=LocalSkuStatus.WITHDRAWN,
        )
    with pytest.raises(CommerceTransitionError, match="withdrawn"):
        store.create_order(
            MERCHANT,
            "alice",
            OrderCreate(idempotency_key="withdrawn.sku.order.1", sku_id="sku-withdrawn"),
        )
    with factory() as db:
        _seed_catalogue(db, sku_id="sku-no-asset", include_asset=False)
    with pytest.raises(CommerceTransitionError, match="no deliverable"):
        store.create_order(
            MERCHANT,
            "alice",
            OrderCreate(idempotency_key="assetless.sku.order.1", sku_id="sku-no-asset"),
        )
    with factory() as db:
        _seed_catalogue(db, sku_id="sku-artwork-only", asset_role=AssetRole.ARTWORK)
    with pytest.raises(CommerceTransitionError, match="no deliverable"):
        store.create_order(
            MERCHANT,
            "alice",
            OrderCreate(idempotency_key="artwork.sku.order.1", sku_id="sku-artwork-only"),
        )
    with factory() as db:
        _seed_catalogue(db, sku_id="sku-corrupt-asset")
        row = (
            db.query(ProgrammeAssetRecord)
            .filter(ProgrammeAssetRecord.programme_id == "programme-sku-corrupt-asset")
            .one()
        )
        row.asset_json = "{}"
        db.commit()
    with pytest.raises(CommerceTransitionError, match="no deliverable"):
        store.create_order(
            MERCHANT,
            "alice",
            OrderCreate(idempotency_key="corrupt.asset.order.1", sku_id="sku-corrupt-asset"),
        )

    created = _create_order(store)
    with pytest.raises(CommerceConflictError, match="already used"):
        store.create_order(
            MERCHANT,
            "bob",
            OrderCreate(
                idempotency_key="order.create.alice.0",
                sku_id="sku-focus-chf",
            ),
        )
    assert store.list_orders(MERCHANT, "bob") == ()
    with pytest.raises(CommerceConflictError, match="already used"):
        store.create_order(
            MERCHANT,
            "alice",
            OrderCreate(
                idempotency_key="order.create.alice.0",
                sku_id="sku-focus-chf",
                gift=True,
            ),
        )
    attempt_id = _attempt(store, created.order.order_id, "errors")
    with pytest.raises(CommerceConflictError, match="payment attempt"):
        store.create_payment_attempt(
            MERCHANT,
            "operator",
            created.order.order_id,
            PaymentAttemptCreate(
                idempotency_key="attempt.create.duplicate.identity",
                attempt_id="attempt-errors",
            ),
        )
    with pytest.raises(CommerceNotFoundError, match="attempt"):
        _event(store, created.order.order_id, "missing-attempt", 1, PaymentState.PENDING)
    competing_attempt = _attempt(store, created.order.order_id, "competing")
    _event(store, created.order.order_id, attempt_id, 1, PaymentState.PENDING)
    _event(store, created.order.order_id, competing_attempt, 1, PaymentState.PENDING)
    _event(store, created.order.order_id, attempt_id, 2, PaymentState.CAPTURED)
    with pytest.raises(CommerceTransitionError, match="already captured"):
        _event(
            store,
            created.order.order_id,
            competing_attempt,
            2,
            PaymentState.CAPTURED,
        )
    losing_attempt = _event(
        store,
        created.order.order_id,
        competing_attempt,
        3,
        PaymentState.FAILED,
    )
    assert losing_attempt.order.state is OrderState.FULFILLED
    assert (
        next(
            attempt
            for attempt in losing_attempt.payment_attempts
            if attempt.attempt_id == competing_attempt
        ).state
        is PaymentState.FAILED
    )
    with pytest.raises(CommerceTransitionError, match="not allowed"):
        _event(store, created.order.order_id, attempt_id, 3, PaymentState.FAILED)
    with pytest.raises(CommerceTransitionError, match="another payment"):
        _attempt(store, created.order.order_id, "too-late")

    entitlement = store.get_order(MERCHANT, "alice", created.order.order_id).entitlements[0]
    with pytest.raises(CommerceNotFoundError, match="entitlement"):
        store.issue_download_grant(
            MERCHANT,
            "attacker",
            DownloadGrantCreate(
                idempotency_key="grant.foreign.1",
                entitlement_id=entitlement.entitlement_id,
                asset_ids=("asset-focus-flac",),
                expires_at=clock.value + timedelta(hours=1),
                max_uses=1,
            ),
        )
    with pytest.raises(CommerceNotFoundError, match="asset"):
        store.issue_download_grant(
            MERCHANT,
            "alice",
            DownloadGrantCreate(
                idempotency_key="grant.badasset.1",
                entitlement_id=entitlement.entitlement_id,
                asset_ids=("asset-foreign",),
                expires_at=clock.value + timedelta(hours=1),
                max_uses=1,
            ),
        )
    with pytest.raises(CommerceTransitionError, match="seven days"):
        store.issue_download_grant(
            MERCHANT,
            "alice",
            DownloadGrantCreate(
                idempotency_key="grant.long.1",
                entitlement_id=entitlement.entitlement_id,
                asset_ids=("asset-focus-flac",),
                expires_at=clock.value + timedelta(days=8),
                max_uses=1,
            ),
        )
    active_grant = store.issue_download_grant(
        MERCHANT,
        "alice",
        DownloadGrantCreate(
            idempotency_key="grant.before.manual.revoke.1",
            entitlement_id=entitlement.entitlement_id,
            asset_ids=("asset-focus-flac",),
            expires_at=clock.value + timedelta(hours=1),
            max_uses=1,
        ),
    )
    revoke_request = EntitlementRevoke(
        idempotency_key="entitlement.revoke.manual.1",
        reason_code="operator.revoked",
    )
    revoked = store.revoke_entitlement(
        MERCHANT,
        "operator",
        entitlement.entitlement_id,
        revoke_request,
    )
    assert revoked.entitlements[0].state.value == "revoked"
    with pytest.raises(CommerceTransitionError, match="another payment"):
        _attempt(store, created.order.order_id, "after-manual-revoke")
    with pytest.raises(CommerceTransitionError, match="entitlement is not active"):
        store.redeem_download_grant(
            MERCHANT,
            "alice",
            DownloadGrantRedeem(
                idempotency_key="grant.after.manual.revoke.1",
                secret=active_grant.secret,
            ),
        )
    assert (
        store.revoke_entitlement(MERCHANT, "operator", entitlement.entitlement_id, revoke_request)
        == revoked
    )
    with pytest.raises(CommerceTransitionError, match="not active"):
        store.issue_download_grant(
            MERCHANT,
            "alice",
            DownloadGrantCreate(
                idempotency_key="grant.revoked.entitlement.1",
                entitlement_id=entitlement.entitlement_id,
                asset_ids=("asset-focus-flac",),
                expires_at=clock.value + timedelta(hours=1),
                max_uses=1,
            ),
        )
    with pytest.raises(CommerceTransitionError, match="terminal"):
        store.revoke_entitlement(
            MERCHANT,
            "operator",
            entitlement.entitlement_id,
            EntitlementRevoke(
                idempotency_key="entitlement.revoke.manual.2",
                reason_code="operator.revoked",
            ),
        )
    disputed_after_revoke = _event(
        store,
        created.order.order_id,
        attempt_id,
        3,
        PaymentState.DISPUTED,
    )
    assert disputed_after_revoke.entitlements[0].state is EntitlementState.REVOKED
    won_after_revoke = _event(
        store,
        created.order.order_id,
        attempt_id,
        4,
        PaymentState.CAPTURED,
    )
    assert won_after_revoke.order.state is OrderState.CANCELLED
    assert won_after_revoke.entitlements[0].state is EntitlementState.REVOKED
    with pytest.raises(CommerceNotFoundError, match="entitlement"):
        store.revoke_entitlement(
            MERCHANT,
            "operator",
            "entitlement-missing",
            EntitlementRevoke(
                idempotency_key="entitlement.revoke.missing.1",
                reason_code="operator.revoked",
            ),
        )


def test_expired_grant_persists_fail_closed_state(
    commerce: tuple[sessionmaker[Session], CommerceStore, Clock, Path],
) -> None:
    _, store, clock, _ = commerce
    order = _create_order(store).order
    attempt = _attempt(store, order.order_id, "expiry")
    _event(store, order.order_id, attempt, 1, PaymentState.PENDING)
    view = _event(store, order.order_id, attempt, 2, PaymentState.CAPTURED)
    issued = store.issue_download_grant(
        MERCHANT,
        "alice",
        DownloadGrantCreate(
            idempotency_key="grant.expiry.1",
            entitlement_id=view.entitlements[0].entitlement_id,
            asset_ids=("asset-focus-flac",),
            expires_at=clock.value + timedelta(seconds=1),
            max_uses=1,
        ),
    )
    clock.advance(seconds=2)
    with pytest.raises(CommerceTransitionError, match="expired"):
        store.redeem_download_grant(
            MERCHANT,
            "alice",
            DownloadGrantRedeem(idempotency_key="grant.expired.redeem.1", secret=issued.secret),
        )
    expired = store.get_order(MERCHANT, "alice", order.order_id)
    assert expired.grants[0].state.value == "expired"
    assert expired.events[-1].action == "download-grant.expire"
    with pytest.raises(CommerceNotFoundError, match="grant"):
        store.redeem_download_grant(
            MERCHANT,
            "attacker",
            DownloadGrantRedeem(idempotency_key="grant.attacker.redeem.1", secret=issued.secret),
        )


def test_failed_cancelled_and_corrupt_claim_or_entitlement_paths_fail_closed(
    commerce: tuple[sessionmaker[Session], CommerceStore, Clock, Path],
) -> None:
    factory, store, _, _ = commerce
    failed_order = store.create_order(
        MERCHANT,
        "alice",
        OrderCreate(idempotency_key="order.failed.path.1", sku_id="sku-focus-chf"),
    ).order
    failed_attempt = _attempt(store, failed_order.order_id, "failed")
    _event(store, failed_order.order_id, failed_attempt, 1, PaymentState.PENDING)
    failed = _event(store, failed_order.order_id, failed_attempt, 2, PaymentState.FAILED)
    assert failed.order.state is OrderState.CREATED

    cancelled_order = store.create_order(
        MERCHANT,
        "alice",
        OrderCreate(idempotency_key="order.cancelled.path.1", sku_id="sku-focus-chf"),
    ).order
    cancelled_attempt = _attempt(store, cancelled_order.order_id, "cancelled")
    _event(store, cancelled_order.order_id, cancelled_attempt, 1, PaymentState.PENDING)
    cancelled = _event(
        store, cancelled_order.order_id, cancelled_attempt, 2, PaymentState.CANCELLED
    )
    assert cancelled.order.state is OrderState.CANCELLED

    corrupt_claim_order = store.create_order(
        MERCHANT,
        "alice",
        OrderCreate(idempotency_key="order.corrupt.claim.1", sku_id="sku-focus-chf"),
    ).order
    corrupt_token = "x" * 32
    with factory() as db:
        row = (
            db.query(CommerceOrderRecord)
            .filter(CommerceOrderRecord.order_id == corrupt_claim_order.order_id)
            .one()
        )
        row.claim_secret_sha256 = hashlib.sha256(corrupt_token.encode()).hexdigest()
        db.commit()
    restarted = CommerceStore(factory(), token_key=TOKEN_KEY)
    with pytest.raises(CommerceConflictError, match="already claimed"):
        restarted.claim_order(
            MERCHANT,
            "attacker",
            ClaimOrder(
                idempotency_key="order.corrupt.claim.consume.1",
                order_id=corrupt_claim_order.order_id,
                claim_token=corrupt_token,
            ),
        )

    corrupt_entitlement_order = store.create_order(
        MERCHANT,
        "alice",
        OrderCreate(idempotency_key="order.corrupt.entitlement.1", sku_id="sku-focus-chf"),
    ).order
    corrupt_attempt = _attempt(store, corrupt_entitlement_order.order_id, "corrupt")
    _event(
        store,
        corrupt_entitlement_order.order_id,
        corrupt_attempt,
        1,
        PaymentState.PENDING,
    )
    _event(
        store,
        corrupt_entitlement_order.order_id,
        corrupt_attempt,
        2,
        PaymentState.CAPTURED,
    )
    corrupt_grant = store.issue_download_grant(
        MERCHANT,
        "alice",
        DownloadGrantCreate(
            idempotency_key="grant.corrupt.entitlement.1",
            entitlement_id=store.get_order(MERCHANT, "alice", corrupt_entitlement_order.order_id)
            .entitlements[0]
            .entitlement_id,
            asset_ids=("asset-focus-flac",),
            expires_at=START + timedelta(hours=1),
            max_uses=1,
        ),
    )
    with factory() as db:
        db.query(CommerceEntitlementRecord).filter(
            CommerceEntitlementRecord.order_id == corrupt_entitlement_order.order_id
        ).delete()
        db.commit()
    restarted = CommerceStore(factory(), token_key=TOKEN_KEY)
    with pytest.raises(CommerceNotFoundError, match="download grant"):
        restarted.redeem_download_grant(
            MERCHANT,
            "alice",
            DownloadGrantRedeem(
                idempotency_key="grant.corrupt.entitlement.redeem.1",
                secret=corrupt_grant.secret,
            ),
        )
    with pytest.raises(CommerceTransitionError, match="entitlement is missing"):
        _event(
            restarted,
            corrupt_entitlement_order.order_id,
            corrupt_attempt,
            3,
            PaymentState.DISPUTED,
        )
    with pytest.raises(CommerceTransitionError, match="entitlement is missing"):
        _event(
            restarted,
            corrupt_entitlement_order.order_id,
            corrupt_attempt,
            4,
            PaymentState.REFUNDED,
        )
    unchanged = restarted.get_order(MERCHANT, "alice", corrupt_entitlement_order.order_id)
    assert unchanged.payment_attempts[0].state is PaymentState.CAPTURED
    assert unchanged.payment_attempts[0].provider_sequence == 2


def test_suspended_guest_claim_does_not_reactivate_disputed_entitlement(
    commerce: tuple[sessionmaker[Session], CommerceStore, Clock, Path],
) -> None:
    _, store, _, _ = commerce
    guest = store.create_order(
        MERCHANT,
        None,
        OrderCreate(idempotency_key="order.guest.disputed.1", sku_id="sku-focus-chf"),
    )
    assert guest.claim_token is not None
    attempt = _attempt(store, guest.order.order_id, "guest-disputed")
    _event(store, guest.order.order_id, attempt, 1, PaymentState.PENDING)
    _event(store, guest.order.order_id, attempt, 2, PaymentState.CAPTURED)
    disputed = _event(store, guest.order.order_id, attempt, 3, PaymentState.DISPUTED)
    assert disputed.entitlements[0].state is EntitlementState.SUSPENDED

    claimed = store.claim_order(
        MERCHANT,
        "guest-owner",
        ClaimOrder(
            idempotency_key="order.guest.disputed.claim.1",
            order_id=guest.order.order_id,
            claim_token=guest.claim_token,
        ),
    )
    assert claimed.order.state is OrderState.DISPUTED
    assert claimed.entitlements[0].subject_user_id == "guest-owner"
    assert claimed.entitlements[0].state is EntitlementState.SUSPENDED


def test_multiple_attempt_aggregation_and_per_order_event_chain(
    commerce: tuple[sessionmaker[Session], CommerceStore, Clock, Path],
) -> None:
    _, store, _, _ = commerce
    order = store.create_order(
        MERCHANT,
        "alice",
        OrderCreate(idempotency_key="order.multi.attempt.1", sku_id="sku-focus-chf"),
    ).order
    attempt_a = _attempt(store, order.order_id, "multi-a")
    attempt_b = _attempt(store, order.order_id, "multi-b")
    _event(store, order.order_id, attempt_a, 1, PaymentState.PENDING)
    _event(store, order.order_id, attempt_b, 1, PaymentState.PENDING)
    one_failed = _event(store, order.order_id, attempt_a, 2, PaymentState.FAILED)
    assert one_failed.order.state is OrderState.PAYMENT_PENDING
    all_terminal = _event(store, order.order_id, attempt_b, 2, PaymentState.CANCELLED)
    assert all_terminal.order.state is OrderState.CANCELLED

    for index, event in enumerate(all_terminal.events):
        expected_previous = None if index == 0 else all_terminal.events[index - 1].event_sha256
        assert event.previous_event_sha256 == expected_previous
        assert event.event_sha256 == commerce_digest(
            {
                "event_id": event.event_id,
                "merchant_id": event.merchant_id,
                "actor_id": event.actor_id,
                "action": event.action,
                "order_id": event.order_id,
                "reason_code": event.reason_code,
                "occurred_at": event.occurred_at.isoformat(),
                "previous_event_sha256": event.previous_event_sha256,
            }
        )

    another = store.create_order(
        MERCHANT,
        "alice",
        OrderCreate(idempotency_key="order.separate.chain.1", sku_id="sku-focus-chf"),
    ).order
    assert (
        store.get_order(MERCHANT, "alice", another.order_id).events[0].previous_event_sha256 is None
    )


def test_store_rejects_short_key_and_database_contains_valid_json(
    commerce: tuple[sessionmaker[Session], CommerceStore, Clock, Path],
) -> None:
    factory, _, clock, _ = commerce
    with factory() as db, pytest.raises(ValueError, match="32 bytes"):
        CommerceStore(db, token_key=b"short", now=clock)
    with factory() as db:
        rows = db.execute(text("SELECT sku_json FROM programme_skus")).all()
    assert all(isinstance(json.loads(row[0]), dict) for row in rows)


def test_commit_integrity_failure_rolls_back_and_returns_domain_conflict(
    commerce: tuple[sessionmaker[Session], CommerceStore, Clock, Path],
) -> None:
    """A duplicate order at commit rolls back the new order and its replay key."""
    factory, store, _, _ = commerce
    existing = _create_order(store).order
    with factory() as db:
        writer = CommerceStore(db, token_key=TOKEN_KEY)
        # The new order is written at the commit and brings the duplicate with it.
        columns = "merchant_id, order_id, sku_id, snapshot_json, revision, created_at, updated_at"
        db.execute(
            text(
                "CREATE TRIGGER duplicate AFTER INSERT ON commerce_orders BEGIN "
                f"INSERT INTO commerce_orders ({columns}) SELECT {columns} "
                f"FROM commerce_orders WHERE order_id = '{existing.order_id}'; END"
            )
        )
        with pytest.raises(
            CommerceConflictError, match="order or idempotency identity already exists"
        ) as conflict:
            _create_order(writer, "bob")

        assert isinstance(conflict.value.__cause__, IntegrityError)
        assert "UNIQUE constraint failed: commerce_orders" in str(conflict.value.__cause__.orig)
        assert db.is_active and not db.in_transaction()
        assert writer.list_orders(MERCHANT, "bob") == ()
        assert writer.get_order(MERCHANT, "alice", existing.order_id).order == existing
        db.execute(text("DROP TRIGGER duplicate"))
        retry = _create_order(writer, "bob")
        assert writer.get_order(MERCHANT, "bob", retry.order.order_id).order == retry.order
        assert _create_order(writer, "bob") == retry
        assert len(writer.list_orders(MERCHANT, "bob")) == 1


def test_serialised_grant_rechecks_replay_and_identity_fail_closed(
    commerce: tuple[sessionmaker[Session], CommerceStore, Clock, Path],
) -> None:
    _, store, clock, _ = commerce
    order = _create_order(store).order
    attempt = _attempt(store, order.order_id, "locked-recheck")
    _event(store, order.order_id, attempt, 1, PaymentState.PENDING)
    captured = _event(store, order.order_id, attempt, 2, PaymentState.CAPTURED)
    entitlement = captured.entitlements[0]
    grant_request = DownloadGrantCreate(
        idempotency_key="grant.locked.recheck.1",
        entitlement_id=entitlement.entitlement_id,
        asset_ids=("asset-focus-flac",),
        expires_at=clock.value + timedelta(hours=1),
        max_uses=2,
    )
    issued = store.issue_download_grant(MERCHANT, "alice", grant_request)
    assert store._issue_download_grant_locked(MERCHANT, "alice", grant_request) == issued

    redeem_request = DownloadGrantRedeem(
        idempotency_key="grant.locked.redeem.1",
        secret=issued.secret,
    )
    redemption = store.redeem_download_grant(MERCHANT, "alice", redeem_request)
    assert store._redeem_download_grant_locked(MERCHANT, "alice", redeem_request) == redemption
    with pytest.raises(CommerceNotFoundError, match="download grant"):
        store._redeem_download_grant_locked(
            MERCHANT,
            "alice",
            DownloadGrantRedeem(
                idempotency_key="grant.locked.missing.1",
                secret="missing-grant-secret-value-000000",
            ),
        )

    entitlement_row = store._entitlement_row(MERCHANT, entitlement.entitlement_id)
    entitlement_row.snapshot_json = entitlement.model_copy(
        update={"subject_user_id": "bob"}
    ).model_dump_json()
    store._db.commit()
    with pytest.raises(CommerceNotFoundError, match="download grant"):
        store._redeem_download_grant_locked(
            MERCHANT,
            "alice",
            DownloadGrantRedeem(
                idempotency_key="grant.locked.identity.1",
                secret=issued.secret,
            ),
        )
    entitlement_row.snapshot_json = entitlement.model_dump_json()
    store._db.commit()

    revoke_request = EntitlementRevoke(
        idempotency_key="entitlement.locked.recheck.1",
        reason_code="operator.revoked",
    )
    revoked = store.revoke_entitlement(
        MERCHANT,
        "operator",
        entitlement.entitlement_id,
        revoke_request,
    )
    assert (
        store._revoke_entitlement_locked(
            MERCHANT,
            "operator",
            entitlement.entitlement_id,
            revoke_request,
        )
        == revoked
    )


def test_concurrent_provider_replay_and_grant_use_are_serialised(
    commerce: tuple[sessionmaker[Session], CommerceStore, Clock, Path],
) -> None:
    factory, store, clock, _ = commerce
    order = _create_order(store).order
    attempt = _attempt(store, order.order_id, "concurrent")
    event = PaymentEventApply(
        event_id="provider-event-concurrent-one",
        provider_sequence=1,
        target=PaymentState.PENDING,
        occurred_at=START + timedelta(seconds=1),
        reason_code="provider.pending",
    )

    def apply_once() -> str:
        with factory() as db:
            local = CommerceStore(db, token_key=TOKEN_KEY, now=clock)
            return (
                local.apply_payment_event(MERCHANT, "operator", order.order_id, attempt, event)
                .payment_attempts[0]
                .state.value
            )

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(lambda _: apply_once(), range(8))) == ["pending"] * 8

    _event(store, order.order_id, attempt, 2, PaymentState.CAPTURED)
    entitlement = store.get_order(MERCHANT, "alice", order.order_id).entitlements[0]
    issued = store.issue_download_grant(
        MERCHANT,
        "alice",
        DownloadGrantCreate(
            idempotency_key="grant.concurrent.create.1",
            entitlement_id=entitlement.entitlement_id,
            asset_ids=("asset-focus-flac",),
            expires_at=clock.value + timedelta(hours=1),
            max_uses=1,
        ),
    )

    def redeem_once(index: int) -> bool:
        with factory() as db:
            local = CommerceStore(db, token_key=TOKEN_KEY, now=clock)
            try:
                local.redeem_download_grant(
                    MERCHANT,
                    "alice",
                    DownloadGrantRedeem(
                        idempotency_key=f"grant.concurrent.redeem.{index}",
                        secret=issued.secret,
                    ),
                )
            except CommerceTransitionError:
                return False
            return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(redeem_once, range(8)))
    assert outcomes.count(True) == 1
    assert outcomes.count(False) == 7
