# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One-Time Checkout Fulfilment
"""Durable checkout, signed-event fulfilment, retry, and reconciliation."""

from __future__ import annotations

import hashlib
import sqlite3
from collections import Counter
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import ColumnElement, and_, or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from fluctara.commerce.order_turns import order_turn
from fluctara.commerce.provider import CommerceProvider, CommerceProviderError
from fluctara.commerce.purchase_access import PurchaseAccessError
from fluctara.commerce.store import (
    CommerceConflictError,
    CommerceNotFoundError,
    CommerceStore,
    CommerceTransitionError,
)
from fluctara.contracts.checkout import (
    CheckoutCreate,
    CheckoutSession,
    CheckoutState,
    EventJournalEntry,
    JournalState,
    ProviderEvent,
    RecoveryResult,
    WebhookResult,
)
from fluctara.contracts.commerce import (
    Order,
    PartialRefundRecord,
    PaymentAttemptCreate,
    PaymentEventApply,
    PaymentState,
)
from fluctara.contracts.programme_catalogue import ProgrammeSku, TaxBehaviour
from fluctara.db.models import (
    CommerceCheckoutRecord,
    CommerceOrderRecord,
    CommercePaymentAttemptRecord,
    CommerceProviderEventRecord,
    CommercePurchaseAccessRecord,
    ProgrammeSkuRecord,
)

MAX_RETRIES = 5
# An entry still marked as received after this time belongs to an interrupted delivery.
INTERRUPTED_AFTER = timedelta(minutes=5)
# The attempts without an operator end here. The journal contract allows no higher number.
MAX_AUTOMATIC_TRIES = 100
_LONGEST_PAUSE = timedelta(days=1)
# States of an entry that still has to be finished.
_UNFINISHED = frozenset({JournalState.RECEIVED, JournalState.RETRY, JournalState.DEAD_LETTER})


def _due(now: datetime) -> ColumnElement[bool]:
    """Select the journal entries whose next attempt is due and the interrupted ones."""
    record = CommerceProviderEventRecord
    return or_(
        and_(
            record.state.in_([JournalState.RETRY.value, JournalState.DEAD_LETTER.value]),
            record.retry_count < MAX_AUTOMATIC_TRIES,
            or_(record.next_retry_at.is_(None), record.next_retry_at <= now),
        ),
        and_(
            record.state == JournalState.RECEIVED.value,
            record.received_at <= now - INTERRUPTED_AFTER,
        ),
    )


def messages_are_due(db: Session, merchant_id: str) -> bool:
    """Whether a stored message of a merchant waits for an attempt that is due now.

    Parameters
    ----------
    db : Session
        Main database.
    merchant_id : str
        Merchant whose journal is read.

    Returns
    -------
    bool
        ``True`` when at least one message is due.
    """
    due = db.query(CommerceProviderEventRecord.event_id).filter(
        CommerceProviderEventRecord.merchant_id == merchant_id, _due(datetime.now(UTC))
    )
    return due.first() is not None


class PurchaseAccessEvents(Protocol):
    """Passwordless purchase hooks invoked only after provider verification."""

    def capture_payer(self, merchant_id: str, event: ProviderEvent) -> None:
        """Encrypt and bind the verified payer identity."""

    def activate_paid(self, merchant_id: str, event: ProviderEvent) -> None:
        """Activate owner-controlled access after capture."""

    def revoke_from_refund(self, merchant_id: str, event: ProviderEvent) -> None:
        """Revoke passwordless access after a verified full refund."""


class CommerceFulfilment:
    """Bind environment-selected Polar checkouts to the commerce authority."""

    def __init__(
        self,
        db: Session,
        *,
        store: CommerceStore,
        provider: CommerceProvider,
        product_map: Mapping[str, str],
        purchase_access: PurchaseAccessEvents | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """Bind checkouts from ``provider`` to grants in ``store``.

        ``product_map`` maps each catalogue item to its provider product. ``purchase_access``, when
        given, receives the verified payer, then each capture or refund. ``now`` replaces the UTC
        clock in tests.
        """
        self._db = db
        self._store = store
        self._provider = provider
        self._products = dict(product_map)
        self._purchase_access = purchase_access
        self._now = now or (lambda: datetime.now(UTC))

    def create_checkout(
        self,
        merchant_id: str,
        user_id: str,
        order_id: str,
        request: CheckoutCreate,
    ) -> CheckoutSession:
        """Create or replay one account-bound Polar checkout."""
        view = self._store.get_order(merchant_id, user_id, order_id)
        return self._open_checkout(
            merchant_id,
            customer_id=user_id,
            external_customer_id=user_id,
            customer_email=None,
            order=view.order,
            request=request,
        )

    def create_guest_checkout(
        self,
        merchant_id: str,
        purchase_id: str,
        order: Order,
        customer_email: str,
        request: CheckoutCreate,
    ) -> CheckoutSession:
        """Create or replay one unbound guest checkout without an app account."""
        if order.merchant_id != merchant_id or order.purchaser_user_id is not None:
            raise CommerceTransitionError("guest checkout requires an unbound merchant order")
        return self._open_checkout(
            merchant_id,
            customer_id=purchase_id,
            external_customer_id=purchase_id,
            customer_email=customer_email,
            order=order,
            request=request,
        )

    def _open_checkout(
        self,
        merchant_id: str,
        *,
        customer_id: str,
        external_customer_id: str,
        customer_email: str | None,
        order: Order,
        request: CheckoutCreate,
    ) -> CheckoutSession:
        """Open or reuse a checkout keyed by merchant, customer, order and idempotency key."""
        identity = hashlib.sha256(
            f"{merchant_id}\0{customer_id}\0{order.order_id}\0{request.idempotency_key}".encode()
        ).hexdigest()[:32]
        checkout_id = f"checkout-{identity}"
        attempt_id = f"attempt-{identity}"
        with order_turn(self._db, checkout_id):
            existing = self._checkout_row(merchant_id, checkout_id)
            if existing is not None:
                if existing.customer_id != customer_id or existing.order_id != order.order_id:
                    raise CommerceConflictError("checkout idempotency identity conflicts")
                session = self._checkout_snapshot(existing)
                if session.state is not CheckoutState.OPEN:
                    raise CommerceTransitionError(
                        "checkout is no longer open; request a new checkout for an unpaid order"
                    )
                return session
            product_id = self._products.get(order.sku_id)
            if not product_id:
                raise CommerceTransitionError("order SKU has no provider product mapping")
            self._store.create_payment_attempt(
                merchant_id,
                customer_id,
                order.order_id,
                PaymentAttemptCreate(
                    idempotency_key=f"checkout-attempt-{identity}",
                    attempt_id=attempt_id,
                ),
            )
            body = self._provider.create_checkout(
                product_id=product_id,
                currency=order.currency,
                external_customer_id=external_customer_id,
                customer_email=customer_email,
                order_id=order.order_id,
                attempt_id=attempt_id,
            )
            now = self._utcnow()
            provider_checkout_id = self._string(body, "id")
            provider_product_id = self._string(body, "product_id")
            if provider_product_id != product_id:
                raise CommerceProviderError("provider checkout selected an unexpected product")
            amount = body.get("amount")
            if type(amount) is not int or amount != order.unit_amount_minor:
                raise CommerceProviderError("provider checkout price does not match the order")
            discount = body.get("discount_amount")
            if type(discount) is not int or discount != 0:
                raise CommerceProviderError("provider checkout discount does not match the order")
            expires_at = self._timestamp(body.get("expires_at"))
            if expires_at <= now or self._string(body, "status", "open") != "open":
                raise CommerceProviderError("provider checkout is not open or has expired")
            session = CheckoutSession(
                environment=self._provider.environment.value,
                checkout_id=checkout_id,
                order_id=order.order_id,
                attempt_id=attempt_id,
                provider_checkout_id=provider_checkout_id,
                provider_product_id=provider_product_id,
                redirect_url=self._string(body, "url"),
                state=CheckoutState.OPEN,
                expires_at=expires_at,
                created_at=now,
                updated_at=now,
            )
            self._db.add(
                CommerceCheckoutRecord(
                    merchant_id=merchant_id,
                    checkout_id=checkout_id,
                    order_id=order.order_id,
                    attempt_id=attempt_id,
                    customer_id=customer_id,
                    provider="polar",
                    provider_checkout_id=provider_checkout_id,
                    provider_product_id=provider_product_id,
                    snapshot_json=session.model_dump_json(),
                    revision=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            try:
                self._db.commit()
            except IntegrityError as exc:
                self._db.rollback()
                raise CommerceConflictError("checkout identity already exists") from exc
            self._store.apply_payment_event(
                merchant_id,
                f"provider:polar:{self._provider.environment}",
                order.order_id,
                attempt_id,
                PaymentEventApply(
                    event_id=f"{provider_checkout_id}.created",
                    provider_sequence=1,
                    target=PaymentState.PENDING,
                    occurred_at=now,
                    reason_code="provider.checkout_created",
                ),
            )
            return session

    def _checkout_snapshot(self, row: CommerceCheckoutRecord) -> CheckoutSession:
        """Decode the stored session and reflect expiry when returning an overdue checkout."""
        session = CheckoutSession.model_validate_json(row.snapshot_json)
        if session.state is CheckoutState.OPEN and session.expires_at <= self._utcnow():
            return session.model_copy(update={"state": CheckoutState.EXPIRED})
        return session

    def get_checkout(self, merchant_id: str, user_id: str, checkout_id: str) -> CheckoutSession:
        """Return one checkout only to its bound account."""
        row = self._checkout_row(merchant_id, checkout_id)
        if row is None or row.customer_id != user_id:
            raise CommerceNotFoundError("checkout not found")
        return self._checkout_snapshot(row)

    def receive_webhook(
        self,
        merchant_id: str,
        payload: bytes,
        headers: Mapping[str, str],
    ) -> WebhookResult:
        """Verify, journal, and apply one provider event exactly once."""
        event = self._provider.verify_event(payload, headers)
        digest = hashlib.sha256(payload).hexdigest()
        # The payment and the refund of one order can arrive together, in different processes.
        with order_turn(self._db, event.order_id):
            existing = self._event_row(event.event_id)
            if existing is not None and existing.payload_sha256 != digest:
                raise CommerceConflictError("provider event identity has different bytes")
            row = existing or self._journal_event(merchant_id, event, digest)
            state = JournalState(row.state)
            if state is JournalState.RECEIVED:
                # An entry in this state is new, or its first delivery stopped before it was
                # processed and the provider sent the event again.
                state = self._process_row(row, event)
            if state is JournalState.PROCESSED and event.event_type == "order.paid":
                # A first delivery may have stopped before it reached these.
                for refund in self._waiting_refunds(merchant_id, event.order_id):
                    self._finish_in_turn(refund, self._message(refund, reconcile=False))
            return WebhookResult(
                event_id=event.event_id, state=state, duplicate=existing is not None
            )

    def _journal_event(
        self, merchant_id: str, event: ProviderEvent, digest: str
    ) -> CommerceProviderEventRecord:
        """Check a new event against its checkout and store it before anything is changed."""
        self._validate_binding(merchant_id, event)
        if self._purchase_access is not None:
            self._purchase_access.capture_payer(merchant_id, event)
        row = CommerceProviderEventRecord(
            merchant_id=merchant_id,
            provider="polar",
            event_id=event.event_id,
            event_type=event.event_type,
            order_id=event.order_id,
            attempt_id=event.attempt_id,
            payload_sha256=digest,
            event_json=event.model_copy(update={"customer_email": None}).model_dump_json(),
            state=JournalState.RECEIVED,
            retry_count=0,
            last_error="",
            received_at=self._utcnow(),
        )
        self._db.add(row)
        self._db.commit()
        return row

    def recover(self, merchant_id: str, limit: int) -> RecoveryResult:
        """Finish interrupted events, retry due ones and reconcile all dead letters from Polar."""
        dead = CommerceProviderEventRecord.state == JournalState.DEAD_LETTER.value
        due = or_(_due(self._utcnow()), dead)
        return self._recover_rows(merchant_id, due, limit, lambda: False)

    def recover_due(
        self, merchant_id: str, limit: int, stopping: Callable[[], bool]
    ) -> RecoveryResult:
        """Do what :meth:`recover` does, but leave a dead letter alone until its next attempt.

        Parameters
        ----------
        merchant_id : str
            Merchant whose events are finished.
        limit : int
            Most events to take.
        stopping : Callable[[], bool]
            Asked before every event. The rest is left when it answers ``True``.

        Returns
        -------
        RecoveryResult
            What became of the events that were taken.
        """
        return self._recover_rows(merchant_id, _due(self._utcnow()), limit, stopping)

    def _recover_rows(
        self,
        merchant_id: str,
        chosen: ColumnElement[bool],
        limit: int,
        stopping: Callable[[], bool],
    ) -> RecoveryResult:
        """Finish the oldest of the chosen entries and count what became of them."""
        rows = (
            self._db.query(CommerceProviderEventRecord)
            .filter(CommerceProviderEventRecord.merchant_id == merchant_id, chosen)
            .order_by(CommerceProviderEventRecord.received_at)
            .limit(limit)
            .all()
        )
        outcomes: Counter[JournalState] = Counter()
        for row in rows:
            if stopping():
                break
            state = self._recover_entry(row, reconcile=row.state == JournalState.DEAD_LETTER)
            if state is JournalState.PROCESSED and row.event_type == "order.paid":
                for refund in self._waiting_refunds(merchant_id, row.order_id):
                    self._recover_entry(refund, reconcile=False)
            outcomes[state] += 1
        return RecoveryResult(
            examined=outcomes.total(),
            processed=outcomes[JournalState.PROCESSED] + outcomes[JournalState.IGNORED],
            retried=outcomes[JournalState.RETRY],
            dead_lettered=outcomes[JournalState.DEAD_LETTER],
        )

    def journal(self, merchant_id: str, limit: int) -> tuple[EventJournalEntry, ...]:
        """Return newest bounded operational event records without raw payloads."""
        rows = (
            self._db.query(CommerceProviderEventRecord)
            .filter(CommerceProviderEventRecord.merchant_id == merchant_id)
            .order_by(CommerceProviderEventRecord.received_at.desc())
            .limit(limit)
            .all()
        )
        return tuple(self._journal_entry(row) for row in rows)

    def _process_row(self, row: CommerceProviderEventRecord, event: ProviderEvent) -> JournalState:
        """Process a journalled provider event and defer failures eligible for retry."""
        try:
            if event.event_type == "order.created":
                return self._finish(row, JournalState.IGNORED)
            target = (
                PaymentState.REFUNDED
                if event.event_type == "order.refunded"
                else PaymentState.CAPTURED
            )
            if target is PaymentState.CAPTURED and not event.paid:
                raise CommerceTransitionError("paid event does not report a paid order")
            expected_total = self._validate_terms(row.merchant_id, event)
            if target is PaymentState.REFUNDED and self._recorded_partial_refund(
                row.merchant_id, event, expected_total
            ):
                return self._finish(row, JournalState.PROCESSED)
            sequence = max(2, int(event.occurred_at.timestamp() * 1_000_000))
            view = self._store.apply_payment_event(
                row.merchant_id,
                f"provider:polar:{self._provider.environment}",
                event.order_id,
                event.attempt_id,
                PaymentEventApply(
                    event_id=event.event_id,
                    provider_sequence=sequence,
                    target=target,
                    occurred_at=event.occurred_at,
                    reason_code=f"provider.{event.event_type.replace('.', '_')}",
                ),
            )
            expected_order_state = (
                "refunded"
                if target is PaymentState.REFUNDED
                else "fulfilled"
                if view.order.purchaser_user_id is not None
                else "paid"
            )
            if view.order.state.value != expected_order_state:
                raise CommerceTransitionError("provider event did not reach its required state")
            if self._purchase_access is not None:
                if target is PaymentState.CAPTURED:
                    self._purchase_access.activate_paid(row.merchant_id, event)
                else:
                    self._purchase_access.revoke_from_refund(row.merchant_id, event)
            self._mark_checkout_succeeded(row.merchant_id, event.provider_checkout_id)
            return self._finish(row, JournalState.PROCESSED)
        except (CommerceConflictError, CommerceNotFoundError, CommerceTransitionError) as exc:
            return self._defer(row, str(exc))

    def _recorded_partial_refund(
        self, merchant_id: str, event: ProviderEvent, expected_total: int
    ) -> bool:
        """Record a refund of a part of the order; return ``False`` for a refund of the whole.

        A partial refund keeps the access (decided on 2026-12-25), so the order, the payment and
        the entitlement stay as they are.
        """
        refunded = event.receipt.refunded_amount_minor
        if not 0 < refunded <= expected_total:
            raise CommerceConflictError("provider refund is outside the immutable order total")
        if refunded == expected_total:
            return False
        self._store.record_partial_refund(
            merchant_id,
            f"provider:polar:{self._provider.environment}",
            event.order_id,
            PartialRefundRecord(
                event_id=event.event_id,
                refunded_amount_minor=refunded,
                occurred_at=event.occurred_at,
            ),
        )
        return True

    def _waiting_refunds(
        self, merchant_id: str, order_id: str
    ) -> list[CommerceProviderEventRecord]:
        """Find the refunds of an order that arrived before its payment was recorded.

        The provider has its answer for them and does not send them again, so whoever finishes
        the payment has to finish them, or the buyer would keep the access.
        """
        return (
            self._db.query(CommerceProviderEventRecord)
            .filter(
                CommerceProviderEventRecord.merchant_id == merchant_id,
                CommerceProviderEventRecord.order_id == order_id,
                CommerceProviderEventRecord.event_type == "order.refunded",
                CommerceProviderEventRecord.state.in_(
                    [JournalState.RETRY.value, JournalState.DEAD_LETTER.value]
                ),
            )
            .order_by(CommerceProviderEventRecord.received_at)
            .all()
        )

    def _recover_entry(self, row: CommerceProviderEventRecord, *, reconcile: bool) -> JournalState:
        """Finish one entry of a recovery without stopping the others.

        A database that refuses even the note about a failure leaves the entry as it was, so
        the next recovery takes it again.
        """
        state = JournalState.DEAD_LETTER if reconcile else JournalState.RETRY
        try:
            state = self._finish_entry(row, reconcile=reconcile)
        except SQLAlchemyError, sqlite3.Error:
            self._db.rollback()
        return state

    def _finish_entry(self, row: CommerceProviderEventRecord, *, reconcile: bool) -> JournalState:
        """Process one stored entry in the turn of its order.

        Another delivery can have finished or deferred the entry since it was chosen. It is
        read again in the turn, and left alone when it has moved on.
        """
        tries = row.retry_count
        # A slow answer of the provider holds up no delivery, because the turn begins after it.
        event = self._message(row, reconcile=reconcile)
        with order_turn(self._db, row.order_id):
            state = JournalState(row.state)
            if state not in _UNFINISHED or row.retry_count != tries:
                return state
            return self._finish_in_turn(row, event)

    def _message(
        self, row: CommerceProviderEventRecord, *, reconcile: bool
    ) -> ProviderEvent | Exception:
        """Return the message to apply for an entry, or why there is none.

        ``reconcile`` asks the provider for the present state of the order. When the provider
        gives no usable answer, the stored message counts: its signature was checked.
        """
        try:
            stored = ProviderEvent.model_validate_json(row.event_json)
        except ValueError as exc:
            return exc
        if not reconcile:
            return stored
        # The question can take seconds. No connection to the database is kept for it.
        self._db.commit()
        try:
            present = self._provider.get_order(stored.provider_order_id)
        except CommerceProviderError, ValueError:
            return stored
        if stored.event_type == "order.refunded":
            # The provider shows an order as paid when only a part of it was refunded.
            return present.model_copy(update={"event_type": stored.event_type})
        return present

    def _finish_in_turn(
        self, row: CommerceProviderEventRecord, event: ProviderEvent | Exception
    ) -> JournalState:
        """Apply a message to its order; one that cannot be applied is deferred on its own."""
        if isinstance(event, Exception):
            return self._defer(row, self._reason(event))
        try:
            return self._process_row(row, event)
        except (PurchaseAccessError, SQLAlchemyError, sqlite3.Error, ValueError) as exc:
            self._db.rollback()
            return self._defer(row, self._reason(exc))

    @staticmethod
    def _reason(exc: Exception) -> str:
        """Describe a refusal for the journal.

        The text of an error of the database or of a contract can name values of the customer,
        so only its kind is kept.
        """
        return str(exc) if isinstance(exc, PurchaseAccessError) else type(exc).__name__

    def _defer(self, row: CommerceProviderEventRecord, reason: str) -> JournalState:
        """Record the failure and schedule the next attempt, for a dead letter at least daily."""
        row.retry_count = min(row.retry_count + 1, MAX_AUTOMATIC_TRIES)
        row.last_error = reason[:512]
        state = JournalState.RETRY if row.retry_count < MAX_RETRIES else JournalState.DEAD_LETTER
        row.state = state
        pause = min(2**row.retry_count, _LONGEST_PAUSE.total_seconds())
        row.next_retry_at = (
            self._utcnow() + timedelta(seconds=pause)
            if row.retry_count < MAX_AUTOMATIC_TRIES
            else None
        )
        self._db.commit()
        return state

    def _finish(self, row: CommerceProviderEventRecord, state: JournalState) -> JournalState:
        """Commit the journal outcome and clear the previous error and retry schedule."""
        row.state = state
        row.last_error = ""
        row.next_retry_at = None
        row.processed_at = self._utcnow()
        self._db.commit()
        return state

    def _validate_binding(self, merchant_id: str, event: ProviderEvent) -> None:
        """Check the provider event against the identifiers held for the original checkout."""
        row = (
            self._db.query(CommerceCheckoutRecord)
            .filter(
                CommerceCheckoutRecord.merchant_id == merchant_id,
                CommerceCheckoutRecord.provider_checkout_id == event.provider_checkout_id,
            )
            .first()
        )
        if row is None:
            row = self._recover_checkout_binding(merchant_id, event)
        if (
            row.order_id != event.order_id
            or row.attempt_id != event.attempt_id
            or row.provider_product_id != event.provider_product_id
        ):
            raise CommerceConflictError("provider event metadata does not match checkout custody")

    def _recover_checkout_binding(
        self, merchant_id: str, event: ProviderEvent
    ) -> CommerceCheckoutRecord:
        """Rebuild checkout custody after a provider-success/local-commit crash."""
        order_row = (
            self._db.query(CommerceOrderRecord)
            .filter(
                CommerceOrderRecord.merchant_id == merchant_id,
                CommerceOrderRecord.order_id == event.order_id,
            )
            .first()
        )
        attempt_row = (
            self._db.query(CommercePaymentAttemptRecord)
            .filter(
                CommercePaymentAttemptRecord.merchant_id == merchant_id,
                CommercePaymentAttemptRecord.order_id == event.order_id,
                CommercePaymentAttemptRecord.attempt_id == event.attempt_id,
            )
            .first()
        )
        if order_row is None or attempt_row is None:
            raise CommerceNotFoundError("provider checkout is not registered")
        purchase_row = (
            self._db.query(CommercePurchaseAccessRecord)
            .filter(
                CommercePurchaseAccessRecord.merchant_id == merchant_id,
                CommercePurchaseAccessRecord.order_id == event.order_id,
            )
            .first()
        )
        customer_id = order_row.customer_id or (
            None if purchase_row is None else purchase_row.purchase_id
        )
        if customer_id is None:
            raise CommerceNotFoundError("provider checkout is not registered")
        order = Order.model_validate_json(order_row.snapshot_json)
        if self._products.get(order.sku_id) != event.provider_product_id:
            raise CommerceConflictError("provider event product is not mapped to the order SKU")
        existing_attempt = (
            self._db.query(CommerceCheckoutRecord)
            .filter(CommerceCheckoutRecord.attempt_id == event.attempt_id)
            .first()
        )
        if existing_attempt is not None:
            raise CommerceConflictError("payment attempt is bound to another provider checkout")
        now = self._utcnow()
        checkout_id = (
            "checkout-recovered-"
            + hashlib.sha256(event.provider_checkout_id.encode()).hexdigest()[:24]
        )
        session = CheckoutSession(
            environment=self._provider.environment.value,
            checkout_id=checkout_id,
            order_id=event.order_id,
            attempt_id=event.attempt_id,
            provider_checkout_id=event.provider_checkout_id,
            provider_product_id=event.provider_product_id,
            redirect_url=f"{self._provider.checkout_origin}/",
            state=CheckoutState.SUCCEEDED,
            expires_at=event.occurred_at,
            created_at=now,
            updated_at=now,
        )
        row = CommerceCheckoutRecord(
            merchant_id=merchant_id,
            checkout_id=checkout_id,
            order_id=event.order_id,
            attempt_id=event.attempt_id,
            customer_id=customer_id,
            provider="polar",
            provider_checkout_id=event.provider_checkout_id,
            provider_product_id=event.provider_product_id,
            snapshot_json=session.model_dump_json(),
            revision=1,
            created_at=now,
            updated_at=now,
        )
        self._db.add(row)
        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise CommerceConflictError("recovered checkout identity already exists") from exc
        return row

    def _validate_terms(self, merchant_id: str, event: ProviderEvent) -> int:
        """Check the provider's currency and totals against the order; return its total."""
        row = (
            self._db.query(CommerceOrderRecord)
            .filter(
                CommerceOrderRecord.merchant_id == merchant_id,
                CommerceOrderRecord.order_id == event.order_id,
            )
            .first()
        )
        if row is None:
            raise CommerceNotFoundError("order not found")
        order = Order.model_validate_json(row.snapshot_json)
        sku_row = (
            self._db.query(ProgrammeSkuRecord)
            .filter(
                ProgrammeSkuRecord.owner_id == merchant_id,
                ProgrammeSkuRecord.sku_id == order.sku_id,
            )
            .first()
        )
        if sku_row is None:
            raise CommerceNotFoundError("order SKU not found")
        sku = ProgrammeSku.model_validate_json(sku_row.sku_json)
        if event.receipt.currency != order.currency:
            raise CommerceConflictError("provider currency does not match immutable order terms")
        expected_total = order.unit_amount_minor
        if sku.tax_behaviour is TaxBehaviour.EXCLUSIVE:
            if event.receipt.subtotal_amount_minor != order.unit_amount_minor:
                raise CommerceConflictError(
                    "provider subtotal does not match immutable order terms"
                )
            expected_total += event.receipt.tax_amount_minor
        if event.receipt.total_amount_minor != expected_total:
            raise CommerceConflictError("provider total does not match immutable order terms")
        return expected_total

    def _mark_checkout_succeeded(self, merchant_id: str, provider_checkout_id: str) -> None:
        """Record successful checkout completion and advance the stored revision."""
        row = (
            self._db.query(CommerceCheckoutRecord)
            .filter(
                CommerceCheckoutRecord.merchant_id == merchant_id,
                CommerceCheckoutRecord.provider_checkout_id == provider_checkout_id,
            )
            .one()
        )
        session = CheckoutSession.model_validate_json(row.snapshot_json)
        if session.state is not CheckoutState.SUCCEEDED:
            now = self._utcnow()
            session = session.model_copy(
                update={"state": CheckoutState.SUCCEEDED, "updated_at": now}
            )
            row.snapshot_json = session.model_dump_json()
            row.revision += 1
            row.updated_at = now
            self._db.commit()

    def _checkout_row(self, merchant_id: str, checkout_id: str) -> CommerceCheckoutRecord | None:
        """Find a checkout by merchant and checkout ID."""
        return (
            self._db.query(CommerceCheckoutRecord)
            .filter(
                CommerceCheckoutRecord.merchant_id == merchant_id,
                CommerceCheckoutRecord.checkout_id == checkout_id,
            )
            .first()
        )

    def _event_row(self, event_id: str) -> CommerceProviderEventRecord | None:
        """Find the Polar journal record for a provider event ID."""
        return (
            self._db.query(CommerceProviderEventRecord)
            .filter(
                CommerceProviderEventRecord.provider == "polar",
                CommerceProviderEventRecord.event_id == event_id,
            )
            .first()
        )

    def _journal_entry(self, row: CommerceProviderEventRecord) -> EventJournalEntry:
        """Convert a stored provider event into a journal entry with UTC timestamps."""
        return EventJournalEntry(
            event_id=row.event_id,
            event_type=row.event_type,
            order_id=row.order_id,
            attempt_id=row.attempt_id,
            payload_sha256=row.payload_sha256,
            state=JournalState(row.state),
            retry_count=row.retry_count,
            last_error=row.last_error,
            received_at=self._utc(row.received_at),
            next_retry_at=None if row.next_retry_at is None else self._utc(row.next_retry_at),
            processed_at=None if row.processed_at is None else self._utc(row.processed_at),
        )

    def _utcnow(self) -> datetime:
        """Read the configured clock and return the time in UTC."""
        return self._utc(self._now())

    @staticmethod
    def _utc(value: datetime) -> datetime:
        """Treat a naive journal timestamp as UTC and convert an aware timestamp to UTC."""
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)

    @staticmethod
    def _timestamp(value: object) -> datetime:
        """Parse a provider checkout timestamp with a required offset and return UTC."""
        if not isinstance(value, str):
            raise CommerceProviderError("provider checkout has no expiry")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise CommerceProviderError("provider checkout expiry is invalid") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise CommerceProviderError("provider checkout expiry has no UTC offset")
        return parsed.astimezone(UTC)

    @staticmethod
    def _string(value: Mapping[str, object], key: str, default: str = "") -> str:
        """Require a nonempty checkout string after applying the supplied default."""
        item = value.get(key, default)
        if not isinstance(item, str) or not item:
            raise CommerceProviderError(f"provider checkout has no {key}")
        return item
