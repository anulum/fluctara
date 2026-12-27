# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One-Time Commerce Store
"""Transactional order, payment, entitlement, and download-grant state."""

from __future__ import annotations

import hmac
import uuid
from datetime import datetime
from typing import cast

from pydantic import ValidationError

from fluctara.contracts.commerce import (
    ClaimOrder,
    Entitlement,
    EntitlementState,
    GiftState,
    Order,
    OrderCreate,
    OrderCreated,
    OrderState,
    OrderView,
    PartialRefundRecord,
    PaymentAttempt,
    PaymentAttemptCreate,
    PaymentEventApply,
    PaymentState,
)
from fluctara.contracts.programme_catalogue import (
    AssetRole,
    LocalSkuStatus,
    ProgrammeAsset,
    ProgrammeSku,
)
from fluctara.db.models import (
    CommerceEntitlementRecord,
    CommerceOrderRecord,
    CommercePaymentAttemptRecord,
    ProgrammeAssetRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionStateRecord,
)

from .grants import CommerceGrantStore
from .persistence import (
    CommerceConflictError,
    CommerceNotFoundError,
    CommerceTransitionError,
)

__all__ = (
    "CommerceConflictError",
    "CommerceNotFoundError",
    "CommerceStore",
    "CommerceTransitionError",
)

_PAYMENT_TRANSITIONS: dict[PaymentState, frozenset[PaymentState]] = {
    PaymentState.CREATED: frozenset(
        {PaymentState.PENDING, PaymentState.AUTHORISED, PaymentState.FAILED, PaymentState.CANCELLED}
    ),
    PaymentState.PENDING: frozenset(
        {
            PaymentState.AUTHORISED,
            PaymentState.CAPTURED,
            PaymentState.FAILED,
            PaymentState.CANCELLED,
        }
    ),
    PaymentState.AUTHORISED: frozenset(
        {PaymentState.CAPTURED, PaymentState.FAILED, PaymentState.CANCELLED}
    ),
    PaymentState.CAPTURED: frozenset({PaymentState.REFUNDED, PaymentState.DISPUTED}),
    PaymentState.DISPUTED: frozenset({PaymentState.CAPTURED, PaymentState.REFUNDED}),
    PaymentState.FAILED: frozenset(),
    PaymentState.CANCELLED: frozenset(),
    PaymentState.REFUNDED: frozenset(),
}


class CommerceStore(CommerceGrantStore):
    """Owner-scoped commerce authority with append-only mutation evidence."""

    def create_order(
        self,
        merchant_id: str,
        purchaser_user_id: str | None,
        request: OrderCreate,
    ) -> OrderCreated:
        """Create an account, guest, or gift order from an active local SKU."""
        if purchaser_user_id is None and request.gift:
            raise CommerceTransitionError("guest gift orders are not supported")
        action = "order.create"
        replay_input = {"purchaser_user_id": purchaser_user_id, "request": request}
        token = self._token("order-claim", merchant_id, request.idempotency_key)
        with self._change(merchant_id, request.idempotency_key):
            replay = self._replay(
                merchant_id,
                request.idempotency_key,
                action,
                replay_input,
                Order,
            )
            if replay is not None:
                claimable = (
                    replay.purchaser_user_id is None or replay.gift_state is GiftState.UNCLAIMED
                )
                return OrderCreated(order=replay, claim_token=token if claimable else None)
            sku = self._saleable_sku(merchant_id, request.sku_id)
            now = self._now()
            order = Order(
                order_id=f"order-{uuid.uuid4().hex}",
                merchant_id=merchant_id,
                purchaser_user_id=purchaser_user_id,
                sku_id=sku.sku_id,
                programme_id=sku.programme_id,
                programme_version=sku.version,
                currency=sku.currency,
                unit_amount_minor=sku.unit_amount_minor,
                state=OrderState.CREATED,
                gift_state=GiftState.UNCLAIMED if request.gift else GiftState.NOT_GIFT,
                revision=1,
                created_at=now,
                updated_at=now,
            )
            claimable = purchaser_user_id is None or request.gift
            self._db.add(
                CommerceOrderRecord(
                    merchant_id=merchant_id,
                    order_id=order.order_id,
                    customer_id=purchaser_user_id,
                    claim_secret_sha256=self._secret_digest(token) if claimable else None,
                    sku_id=sku.sku_id,
                    snapshot_json=order.model_dump_json(),
                    revision=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            self._audit(
                merchant_id,
                purchaser_user_id or "guest",
                "order.create",
                order.order_id,
                "order.created",
            )
            self._remember(merchant_id, request.idempotency_key, action, replay_input, order)
            self._commit("order or idempotency identity already exists")
            return OrderCreated(order=order, claim_token=token if claimable else None)

    def create_payment_attempt(
        self,
        merchant_id: str,
        actor_id: str,
        order_id: str,
        request: PaymentAttemptCreate,
    ) -> OrderView:
        """Open one attempt without contacting or naming a provider."""
        action = f"payment-attempt.create:{order_id}"
        with self._change(merchant_id, order_id):
            replay = self._replay(merchant_id, request.idempotency_key, action, request, OrderView)
            if replay is not None:
                return replay
            order_row = self._order_row(merchant_id, order_id)
            order = Order.model_validate_json(order_row.snapshot_json)
            if (
                order.state
                in {
                    OrderState.PAID,
                    OrderState.FULFILLED,
                    OrderState.REFUNDED,
                    OrderState.DISPUTED,
                }
                or self._entitlement_for_order(merchant_id, order_id) is not None
            ):
                raise CommerceTransitionError("order cannot accept another payment attempt")
            now = self._now()
            attempt = PaymentAttempt(
                attempt_id=request.attempt_id or f"attempt-{uuid.uuid4().hex}",
                order_id=order_id,
                state=PaymentState.CREATED,
                revision=1,
                provider_sequence=0,
                created_at=now,
                updated_at=now,
            )
            self._db.add(
                CommercePaymentAttemptRecord(
                    merchant_id=merchant_id,
                    attempt_id=attempt.attempt_id,
                    order_id=order_id,
                    snapshot_json=attempt.model_dump_json(),
                    revision=1,
                    provider_sequence=0,
                    created_at=now,
                    updated_at=now,
                )
            )
            self._save_order(
                order_row, order.model_copy(update={"state": OrderState.PAYMENT_PENDING}), now
            )
            self._audit(
                merchant_id, actor_id, "payment.attempt.create", order_id, "payment.attempt_created"
            )
            self._flush("payment attempt or idempotency identity already exists")
            view = self._view(merchant_id, order_id)
            self._remember(merchant_id, request.idempotency_key, action, request, view)
            self._commit("payment attempt or idempotency identity already exists")
            return view

    def apply_payment_event(
        self,
        merchant_id: str,
        actor_id: str,
        order_id: str,
        attempt_id: str,
        request: PaymentEventApply,
    ) -> OrderView:
        """Apply one verified event with duplicate and stale-order protection."""
        key = f"provider:{request.event_id}"
        action = f"payment-event:{attempt_id}"
        with self._change(merchant_id, order_id):
            replay = self._replay(merchant_id, key, action, request, OrderView)
            if replay is not None:
                return replay
            order_row = self._order_row(merchant_id, order_id)
            attempt_row = self._attempt_row(merchant_id, order_id, attempt_id)
            attempt = PaymentAttempt.model_validate_json(attempt_row.snapshot_json)
            if request.provider_sequence <= attempt.provider_sequence:
                self._audit(
                    merchant_id,
                    actor_id,
                    "payment.event.ignore",
                    order_id,
                    "payment.out_of_order",
                    event_id=request.event_id,
                    occurred_at=request.occurred_at,
                )
                self._flush("provider event identity already exists")
                view = self._view(merchant_id, order_id)
                self._remember(merchant_id, key, action, request, view)
                self._commit("provider event identity already exists")
                return view
            if request.target not in _PAYMENT_TRANSITIONS[attempt.state]:
                raise CommerceTransitionError(
                    "payment transition "
                    f"{attempt.state.value}->{request.target.value} is not allowed"
                )
            order = Order.model_validate_json(order_row.snapshot_json)
            entitlement_row = self._entitlement_for_order(merchant_id, order_id)
            if (
                request.target is PaymentState.CAPTURED
                and attempt.state is not PaymentState.DISPUTED
                and entitlement_row is not None
            ):
                raise CommerceTransitionError("order was already captured by another attempt")
            if (
                request.target in {PaymentState.DISPUTED, PaymentState.REFUNDED}
                and entitlement_row is None
            ):
                raise CommerceTransitionError("captured order entitlement is missing")
            now = self._now()
            updated_attempt = attempt.model_copy(
                update={
                    "state": request.target,
                    "revision": attempt.revision + 1,
                    "provider_sequence": request.provider_sequence,
                    "updated_at": now,
                }
            )
            attempt_row.snapshot_json = updated_attempt.model_dump_json()
            attempt_row.revision = updated_attempt.revision
            attempt_row.provider_sequence = request.provider_sequence
            attempt_row.updated_at = now
            self._apply_payment_state(
                merchant_id,
                order_row,
                order,
                request.target,
                now,
                entitlement_row,
            )
            self._audit(
                merchant_id,
                actor_id,
                f"payment.{request.target.value}",
                order_id,
                request.reason_code,
                event_id=request.event_id,
                occurred_at=request.occurred_at,
            )
            self._flush("provider event identity or transition conflict")
            view = self._view(merchant_id, order_id)
            self._remember(merchant_id, key, action, request, view)
            self._commit("provider event identity or transition conflict")
            return view

    def record_partial_refund(
        self,
        merchant_id: str,
        actor_id: str,
        order_id: str,
        request: PartialRefundRecord,
    ) -> OrderView:
        """Record a provider refund smaller than the order total without any state change.

        The refund joins the order's audit chain as ``payment.partial_refund`` under the
        provider's event id; the order, its payment attempt and its entitlement stay as
        they are, because only a full refund ends access (decided on 2026-12-25). The
        same provider event recorded again returns the same view.

        Parameters
        ----------
        merchant_id : str
            Merchant responsible for the original transaction.
        actor_id : str
            Account initiating the refund.
        order_id : str
            Original order to which the refund applies.
        request : PartialRefundRecord
            Request carrying the caller's operation details.

        Returns
        -------
        OrderView
            Order view after applying the partial refund.

        Raises
        ------
        CommerceTransitionError
            If the order was never captured, so a refund cannot belong to it yet.

        Notes
        -----
        ``CommerceNotFoundError`` — If the order is unknown.

        ``CommerceConflictError`` — If the provider event id was already used for
        another command.
        """
        key = f"provider:{request.event_id}"
        action = f"partial-refund:{order_id}"
        with self._change(merchant_id, order_id):
            replay = self._replay(merchant_id, key, action, request, OrderView)
            if replay is not None:
                return replay
            self._order_row(merchant_id, order_id)
            if self._entitlement_for_order(merchant_id, order_id) is None:
                raise CommerceTransitionError("captured order entitlement is missing")
            self._audit(
                merchant_id,
                actor_id,
                "payment.partial_refund",
                order_id,
                "provider.order_partially_refunded",
                event_id=request.event_id,
                occurred_at=request.occurred_at,
            )
            self._flush("provider event identity already exists")
            view = self._view(merchant_id, order_id)
            self._remember(merchant_id, key, action, request, view)
            self._commit("provider event identity already exists")
            return view

    def claim_order(self, merchant_id: str, user_id: str, request: ClaimOrder) -> OrderView:
        """Consume a digest-only guest or gift claim and bind the account once."""
        action = f"order.claim:{request.order_id}"
        replay_input = {"user_id": user_id, "request": request}
        with self._change(merchant_id, request.order_id):
            replay = self._replay(
                merchant_id,
                request.idempotency_key,
                action,
                replay_input,
                OrderView,
            )
            if replay is not None:
                return replay
            row = self._order_row(merchant_id, request.order_id)
            if row.claim_secret_sha256 is None or not hmac.compare_digest(
                row.claim_secret_sha256, self._secret_digest(request.claim_token)
            ):
                raise CommerceNotFoundError("claim not found")
            order = Order.model_validate_json(row.snapshot_json)
            entitlement_row = self._entitlement_for_order(merchant_id, request.order_id)
            if order.gift_state is GiftState.UNCLAIMED:
                if entitlement_row is None:
                    raise CommerceTransitionError("gift order cannot be claimed before capture")
                order = order.model_copy(update={"gift_state": GiftState.CLAIMED})
            elif order.purchaser_user_id is None:
                order = order.model_copy(update={"purchaser_user_id": user_id})
                row.customer_id = user_id
            else:
                raise CommerceConflictError("order is already claimed")
            row.claim_secret_sha256 = None
            now = self._now()
            if entitlement_row is not None:
                entitlement = Entitlement.model_validate_json(entitlement_row.snapshot_json)
                state = (
                    EntitlementState.ACTIVE
                    if entitlement.state is EntitlementState.PENDING_CLAIM
                    else entitlement.state
                )
                entitlement = entitlement.model_copy(
                    update={
                        "subject_user_id": user_id,
                        "state": state,
                        "revision": entitlement.revision + 1,
                        "updated_at": now,
                    }
                )
                self._save_entitlement(entitlement_row, entitlement, now)
                if state is EntitlementState.ACTIVE:
                    order = order.model_copy(update={"state": OrderState.FULFILLED})
            self._save_order(row, order, now)
            self._audit(merchant_id, user_id, "order.claim", request.order_id, "order.claimed")
            self._flush("claim or idempotency conflict")
            view = self._view(merchant_id, request.order_id)
            self._remember(merchant_id, request.idempotency_key, action, replay_input, view)
            self._commit("claim or idempotency conflict")
            return view

    def _saleable_sku(self, merchant_id: str, sku_id: str) -> ProgrammeSku:
        """Check that the selected SKU can be sold and digital content can be delivered."""
        row = (
            self._db.query(ProgrammeSkuRecord)
            .filter(
                ProgrammeSkuRecord.owner_id == merchant_id,
                ProgrammeSkuRecord.sku_id == sku_id,
            )
            .first()
        )
        if row is None:
            raise CommerceNotFoundError("local SKU not found")
        sku = ProgrammeSku.model_validate_json(row.sku_json)
        if sku.status is LocalSkuStatus.WITHDRAWN:
            raise CommerceTransitionError("local SKU is withdrawn")
        state = (
            self._db.query(ProgrammeVersionStateRecord)
            .filter(
                ProgrammeVersionStateRecord.owner_id == merchant_id,
                ProgrammeVersionStateRecord.programme_id == sku.programme_id,
                ProgrammeVersionStateRecord.version == sku.version,
            )
            .order_by(ProgrammeVersionStateRecord.state_revision.desc())
            .first()
        )
        if state is None or state.lifecycle != "active":
            raise CommerceTransitionError("local SKU programme version is not active")
        asset_rows = (
            self._db.query(ProgrammeAssetRecord)
            .filter(
                ProgrammeAssetRecord.owner_id == merchant_id,
                ProgrammeAssetRecord.programme_id == sku.programme_id,
                ProgrammeAssetRecord.version == sku.version,
            )
            .all()
        )
        if not any(self._is_deliverable_asset(row, sku) for row in asset_rows):
            raise CommerceTransitionError("local SKU has no deliverable asset")
        return sku

    @staticmethod
    def _is_deliverable_asset(row: ProgrammeAssetRecord, sku: ProgrammeSku) -> bool:
        """Match a master or encoded asset to the SKU’s programme and version."""
        try:
            asset = ProgrammeAsset.model_validate_json(row.asset_json)
        except ValidationError:
            return False
        return (
            asset.asset_id == row.asset_id
            and asset.programme_id == sku.programme_id
            and asset.version == sku.version
            and asset.role in {AssetRole.SOURCE_MASTER, AssetRole.ENCODED_VARIANT}
        )

    def _apply_payment_state(
        self,
        merchant_id: str,
        order_row: CommerceOrderRecord,
        order: Order,
        target: PaymentState,
        now: datetime,
        entitlement_row: CommerceEntitlementRecord | None,
    ) -> None:
        """Apply a payment transition to the order and any affected entitlement."""
        if entitlement_row is not None and target in {
            PaymentState.PENDING,
            PaymentState.AUTHORISED,
            PaymentState.FAILED,
            PaymentState.CANCELLED,
        }:
            return
        if target in {PaymentState.PENDING, PaymentState.AUTHORISED}:
            self._save_order(
                order_row, order.model_copy(update={"state": OrderState.PAYMENT_PENDING}), now
            )
            return
        if target is PaymentState.CAPTURED:
            subject = None if order.gift_state is GiftState.UNCLAIMED else order.purchaser_user_id
            if entitlement_row is None:
                entitlement = Entitlement(
                    entitlement_id=f"entitlement-{uuid.uuid4().hex}",
                    order_id=order.order_id,
                    subject_user_id=subject,
                    programme_id=order.programme_id,
                    programme_version=order.programme_version,
                    state=(EntitlementState.ACTIVE if subject else EntitlementState.PENDING_CLAIM),
                    revision=1,
                    created_at=now,
                    updated_at=now,
                )
                self._db.add(
                    CommerceEntitlementRecord(
                        merchant_id=merchant_id,
                        entitlement_id=entitlement.entitlement_id,
                        order_id=order.order_id,
                        subject_user_id=subject,
                        snapshot_json=entitlement.model_dump_json(),
                        revision=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
            else:
                entitlement = Entitlement.model_validate_json(entitlement_row.snapshot_json)
                subject = entitlement.subject_user_id
                state = entitlement.state
                if state is not EntitlementState.REVOKED:
                    state = EntitlementState.ACTIVE if subject else EntitlementState.PENDING_CLAIM
                entitlement = entitlement.model_copy(
                    update={
                        "state": state,
                        "revision": entitlement.revision + 1,
                        "updated_at": now,
                    }
                )
                self._save_entitlement(entitlement_row, entitlement, now)
            order_state = (
                OrderState.CANCELLED
                if entitlement.state is EntitlementState.REVOKED
                else OrderState.FULFILLED
                if subject
                else OrderState.PAID
            )
            self._save_order(order_row, order.model_copy(update={"state": order_state}), now)
            return
        if target is PaymentState.DISPUTED:
            required_entitlement = cast(CommerceEntitlementRecord, entitlement_row)
            self._set_entitlement_state(required_entitlement, EntitlementState.SUSPENDED, now)
            self._save_order(
                order_row, order.model_copy(update={"state": OrderState.DISPUTED}), now
            )
            return
        if target is PaymentState.REFUNDED:
            required_entitlement = cast(CommerceEntitlementRecord, entitlement_row)
            refund_entitlement = self._set_entitlement_state(
                required_entitlement, EntitlementState.REFUNDED, now
            )
            self._revoke_grants(merchant_id, refund_entitlement.entitlement_id, now)
            gift_state = (
                GiftState.REVOKED
                if order.gift_state is not GiftState.NOT_GIFT
                else order.gift_state
            )
            order_row.claim_secret_sha256 = None
            self._save_order(
                order_row,
                order.model_copy(update={"state": OrderState.REFUNDED, "gift_state": gift_state}),
                now,
            )
            return
        active_attempt = self._has_active_payment_attempt(merchant_id, order.order_id)
        resulting_order_state = (
            OrderState.PAYMENT_PENDING
            if active_attempt
            else OrderState.CANCELLED
            if target is PaymentState.CANCELLED
            else OrderState.CREATED
        )
        self._save_order(
            order_row,
            order.model_copy(update={"state": resulting_order_state}),
            now,
        )

    def _set_entitlement_state(
        self,
        row: CommerceEntitlementRecord,
        state: EntitlementState,
        now: datetime,
    ) -> Entitlement:
        """Update the entitlement and its grants without downgrading a revocation to suspension."""
        entitlement = Entitlement.model_validate_json(row.snapshot_json)
        if entitlement.state is EntitlementState.REVOKED and state is EntitlementState.SUSPENDED:
            return entitlement
        entitlement = entitlement.model_copy(
            update={
                "state": state,
                "revision": entitlement.revision + 1,
                "updated_at": now,
            }
        )
        self._save_entitlement(row, entitlement, now)
        if state is EntitlementState.SUSPENDED:
            self._revoke_grants(row.merchant_id, entitlement.entitlement_id, now)
        return entitlement

    def _has_active_payment_attempt(self, merchant_id: str, order_id: str) -> bool:
        """Check whether the order has a payment attempt in an active state."""
        rows = (
            self._db.query(CommercePaymentAttemptRecord)
            .filter(
                CommercePaymentAttemptRecord.merchant_id == merchant_id,
                CommercePaymentAttemptRecord.order_id == order_id,
            )
            .all()
        )
        active_states = {
            PaymentState.CREATED,
            PaymentState.PENDING,
            PaymentState.AUTHORISED,
        }
        return any(
            PaymentAttempt.model_validate_json(row.snapshot_json).state in active_states
            for row in rows
        )
