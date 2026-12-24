# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One-Time Commerce Persistence
"""Owner scoping, snapshots, audit chaining, replay, and secret custody."""

from __future__ import annotations

import base64
import hashlib
import hmac
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TypeVar

from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.commerce import (
    CommerceEvent,
    DownloadGrant,
    Entitlement,
    Order,
    OrderView,
    PaymentAttempt,
    commerce_digest,
)
from fluctara.db.models import (
    CommerceDownloadGrantRecord,
    CommerceEntitlementRecord,
    CommerceEventRecord,
    CommerceOrderRecord,
    CommercePaymentAttemptRecord,
    CommerceReplayRecord,
)


class CommerceNotFoundError(LookupError):
    """A commerce object is absent or outside the caller's scope."""


class CommerceConflictError(RuntimeError):
    """Idempotency, identity, concurrency, or claim conflict."""


class CommerceTransitionError(RuntimeError):
    """A requested state transition is invalid or unsafe."""


_ModelT = TypeVar("_ModelT", bound=BaseModel)


def _utc(value: datetime) -> datetime:
    """Interpret naive commerce timestamps as UTC and convert aware timestamps to UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class CommercePersistence:
    """Shared transactional persistence for one-time commerce operations."""

    _LOCK_COUNT = 64
    _locks = tuple(threading.RLock() for _ in range(_LOCK_COUNT))

    def __init__(
        self,
        db: Session,
        *,
        token_key: bytes,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """Use the supplied database and token signing key.

        Supply ``now`` to override the UTC clock in tests.

        Parameters
        ----------
        db : Session
            Database session used for persistence.
        token_key : bytes
            Key used to sign or verify access tokens.
        now : Callable[[], datetime] | None
            Clock or reference time for the operation.

        Raises
        ------
        ValueError
            When ``token_key`` is shorter than 32 bytes.
        """
        if len(token_key) < 32:
            raise ValueError("commerce token key must contain at least 32 bytes")
        self._db = db
        self._token_key = token_key
        self._now = now or (lambda: datetime.now(UTC))

    def _lock(self, merchant_id: str, identity: str) -> threading.RLock:
        """Select a shared lock using both the merchant and the record identity."""
        return self._locks[hash(f"{merchant_id}:{identity}") % self._LOCK_COUNT]

    def list_orders(self, merchant_id: str, user_id: str) -> tuple[OrderView, ...]:
        """List purchased or claimed orders visible to one account."""
        direct = {
            row.order_id
            for row in self._db.query(CommerceOrderRecord)
            .filter(
                CommerceOrderRecord.merchant_id == merchant_id,
                CommerceOrderRecord.customer_id == user_id,
            )
            .all()
        }
        claimed = {
            row.order_id
            for row in self._db.query(CommerceEntitlementRecord)
            .filter(
                CommerceEntitlementRecord.merchant_id == merchant_id,
                CommerceEntitlementRecord.subject_user_id == user_id,
            )
            .all()
        }
        return tuple(self._view(merchant_id, order_id) for order_id in sorted(direct | claimed))

    def get_order(self, merchant_id: str, user_id: str, order_id: str) -> OrderView:
        """Read one order only when the account purchased or claimed it."""
        row = self._order_row(merchant_id, order_id)
        claimed = (
            self._db.query(CommerceEntitlementRecord)
            .filter(
                CommerceEntitlementRecord.merchant_id == merchant_id,
                CommerceEntitlementRecord.order_id == order_id,
                CommerceEntitlementRecord.subject_user_id == user_id,
            )
            .first()
            is not None
        )
        if row.customer_id != user_id and not claimed:
            raise CommerceNotFoundError("order not found")
        return self._view(merchant_id, order_id)

    def _view(self, merchant_id: str, order_id: str) -> OrderView:
        """Assemble an order view with payment attempts, entitlements, grants and event history."""
        order = Order.model_validate_json(self._order_row(merchant_id, order_id).snapshot_json)
        attempts = tuple(
            PaymentAttempt.model_validate_json(row.snapshot_json)
            for row in self._db.query(CommercePaymentAttemptRecord)
            .filter(
                CommercePaymentAttemptRecord.merchant_id == merchant_id,
                CommercePaymentAttemptRecord.order_id == order_id,
            )
            .order_by(
                CommercePaymentAttemptRecord.created_at,
                CommercePaymentAttemptRecord.attempt_id,
            )
            .all()
        )
        entitlement_rows = (
            self._db.query(CommerceEntitlementRecord)
            .filter(
                CommerceEntitlementRecord.merchant_id == merchant_id,
                CommerceEntitlementRecord.order_id == order_id,
            )
            .order_by(CommerceEntitlementRecord.entitlement_id)
            .all()
        )
        entitlements = tuple(
            Entitlement.model_validate_json(row.snapshot_json) for row in entitlement_rows
        )
        entitlement_ids = [row.entitlement_id for row in entitlement_rows]
        grants: tuple[DownloadGrant, ...] = ()
        if entitlement_ids:
            grants = tuple(
                DownloadGrant.model_validate_json(row.snapshot_json)
                for row in self._db.query(CommerceDownloadGrantRecord)
                .filter(
                    CommerceDownloadGrantRecord.merchant_id == merchant_id,
                    CommerceDownloadGrantRecord.entitlement_id.in_(entitlement_ids),
                )
                .order_by(CommerceDownloadGrantRecord.grant_id)
                .all()
            )
        events = tuple(
            self._event(row)
            for row in self._db.query(CommerceEventRecord)
            .filter(
                CommerceEventRecord.merchant_id == merchant_id,
                CommerceEventRecord.order_id == order_id,
            )
            .order_by(CommerceEventRecord.sequence)
            .all()
        )
        return OrderView(
            order=order,
            payment_attempts=attempts,
            entitlements=entitlements,
            grants=grants,
            events=events,
        )

    def _order_row(self, merchant_id: str, order_id: str) -> CommerceOrderRecord:
        """Require an order row under the specified merchant."""
        row = (
            self._db.query(CommerceOrderRecord)
            .filter(
                CommerceOrderRecord.merchant_id == merchant_id,
                CommerceOrderRecord.order_id == order_id,
            )
            .first()
        )
        if row is None:
            raise CommerceNotFoundError("order not found")
        return row

    def _attempt_row(
        self, merchant_id: str, order_id: str, attempt_id: str
    ) -> CommercePaymentAttemptRecord:
        """Require a payment attempt within the requested order."""
        row = (
            self._db.query(CommercePaymentAttemptRecord)
            .filter(
                CommercePaymentAttemptRecord.merchant_id == merchant_id,
                CommercePaymentAttemptRecord.order_id == order_id,
                CommercePaymentAttemptRecord.attempt_id == attempt_id,
            )
            .first()
        )
        if row is None:
            raise CommerceNotFoundError("payment attempt not found")
        return row

    def _entitlement_row(self, merchant_id: str, entitlement_id: str) -> CommerceEntitlementRecord:
        """Require the merchant’s entitlement record or raise a lookup error."""
        row = (
            self._db.query(CommerceEntitlementRecord)
            .filter(
                CommerceEntitlementRecord.merchant_id == merchant_id,
                CommerceEntitlementRecord.entitlement_id == entitlement_id,
            )
            .first()
        )
        if row is None:
            raise CommerceNotFoundError("entitlement not found")
        return row

    def _entitlement_for_order(
        self, merchant_id: str, order_id: str
    ) -> CommerceEntitlementRecord | None:
        """Find the entitlement associated with a merchant’s order, if any."""
        return (
            self._db.query(CommerceEntitlementRecord)
            .filter(
                CommerceEntitlementRecord.merchant_id == merchant_id,
                CommerceEntitlementRecord.order_id == order_id,
            )
            .first()
        )

    def _grant_order_id(self, merchant_id: str, user_id: str, digest: str) -> str:
        """Trace a download grant through its entitlement to the originating order."""
        row = (
            self._db.query(CommerceDownloadGrantRecord)
            .filter(
                CommerceDownloadGrantRecord.merchant_id == merchant_id,
                CommerceDownloadGrantRecord.secret_sha256 == digest,
                CommerceDownloadGrantRecord.subject_user_id == user_id,
            )
            .first()
        )
        if row is None:
            raise CommerceNotFoundError("download grant not found")
        grant = DownloadGrant.model_validate_json(row.snapshot_json)
        entitlement_row = (
            self._db.query(CommerceEntitlementRecord)
            .filter(
                CommerceEntitlementRecord.merchant_id == merchant_id,
                CommerceEntitlementRecord.entitlement_id == grant.entitlement_id,
            )
            .first()
        )
        if entitlement_row is None:
            raise CommerceNotFoundError("download grant not found")
        return Entitlement.model_validate_json(entitlement_row.snapshot_json).order_id

    @staticmethod
    def _save_order(row: CommerceOrderRecord, order: Order, now: datetime) -> None:
        """Advance the order revision and store its updated snapshot and timestamp."""
        updated = order.model_copy(update={"revision": order.revision + 1, "updated_at": now})
        row.snapshot_json = updated.model_dump_json()
        row.revision = updated.revision
        row.updated_at = now

    @staticmethod
    def _save_entitlement(
        row: CommerceEntitlementRecord, entitlement: Entitlement, now: datetime
    ) -> None:
        """Copy the entitlement subject, snapshot and revision into the persistence row."""
        row.subject_user_id = entitlement.subject_user_id
        row.snapshot_json = entitlement.model_dump_json()
        row.revision = entitlement.revision
        row.updated_at = now

    @staticmethod
    def _save_grant(row: CommerceDownloadGrantRecord, grant: DownloadGrant, now: datetime) -> None:
        """Refresh the grant timestamp and snapshot and advance the row revision."""
        updated = grant.model_copy(update={"updated_at": now})
        row.snapshot_json = updated.model_dump_json()
        row.revision += 1
        row.updated_at = now

    def _audit(
        self,
        merchant_id: str,
        actor_id: str,
        action: str,
        order_id: str,
        reason_code: str,
        *,
        event_id: str | None = None,
        occurred_at: datetime | None = None,
    ) -> None:
        """Append an audit event linked to the preceding event by its digest."""
        with self._db.no_autoflush:
            previous = (
                self._db.query(CommerceEventRecord)
                .filter(
                    CommerceEventRecord.merchant_id == merchant_id,
                    CommerceEventRecord.order_id == order_id,
                )
                .order_by(CommerceEventRecord.sequence.desc())
                .first()
            )
        resolved_id = event_id or f"commerce-event-{uuid.uuid4().hex}"
        resolved_at = occurred_at or self._now()
        previous_digest = previous.event_sha256 if previous else None
        digest = commerce_digest(
            {
                "event_id": resolved_id,
                "merchant_id": merchant_id,
                "actor_id": actor_id,
                "action": action,
                "order_id": order_id,
                "reason_code": reason_code,
                "occurred_at": resolved_at.isoformat(),
                "previous_event_sha256": previous_digest,
            }
        )
        self._db.add(
            CommerceEventRecord(
                event_id=resolved_id,
                merchant_id=merchant_id,
                actor_id=actor_id,
                action=action,
                order_id=order_id,
                reason_code=reason_code,
                occurred_at=resolved_at,
                previous_event_sha256=previous_digest,
                event_sha256=digest,
            )
        )

    @staticmethod
    def _event(row: CommerceEventRecord) -> CommerceEvent:
        """Reconstruct a commerce event with its sequence and digest chain."""
        return CommerceEvent(
            sequence=row.sequence,
            event_id=row.event_id,
            merchant_id=row.merchant_id,
            actor_id=row.actor_id,
            action=row.action,
            order_id=row.order_id,
            reason_code=row.reason_code,
            occurred_at=_utc(row.occurred_at),
            previous_event_sha256=row.previous_event_sha256,
            event_sha256=row.event_sha256,
        )

    def _replay(
        self,
        merchant_id: str,
        idempotency_key: str,
        action: str,
        request: object,
        response_type: type[_ModelT],
    ) -> _ModelT | None:
        """Replay the saved response only if the action and request digest match the key."""
        row = (
            self._db.query(CommerceReplayRecord)
            .filter(
                CommerceReplayRecord.merchant_id == merchant_id,
                CommerceReplayRecord.idempotency_key == idempotency_key,
            )
            .first()
        )
        if row is None:
            return None
        digest = commerce_digest(request)
        if row.action != action or row.request_sha256 != digest:
            raise CommerceConflictError("idempotency key was already used for another command")
        return response_type.model_validate_json(row.response_json)

    def _remember(
        self,
        merchant_id: str,
        idempotency_key: str,
        action: str,
        request: object,
        response: BaseModel,
    ) -> None:
        """Stage the request identity and serialised response for idempotent replay."""
        self._db.add(
            CommerceReplayRecord(
                merchant_id=merchant_id,
                idempotency_key=idempotency_key,
                action=action,
                request_sha256=commerce_digest(request),
                response_json=response.model_dump_json(),
                created_at=self._now(),
            )
        )

    def _token(self, purpose: str, merchant_id: str, idempotency_key: str) -> str:
        """Derive a URL-safe token for a specific purpose, merchant and idempotency key."""
        digest = hmac.new(
            self._token_key,
            f"{purpose}\x00{merchant_id}\x00{idempotency_key}".encode(),
            hashlib.sha256,
        ).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()

    @staticmethod
    def _secret_digest(secret: str) -> str:
        """Return the SHA-256 digest of a commerce secret."""
        return hashlib.sha256(secret.encode()).hexdigest()

    def _commit(self, message: str) -> None:
        """Commit the transaction and roll back integrity failures as commerce conflicts."""
        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise CommerceConflictError(message) from exc

    def _flush(self, message: str) -> None:
        """Flush pending rows and roll back integrity failures as commerce conflicts."""
        try:
            self._db.flush()
        except IntegrityError as exc:
            self._db.rollback()
            raise CommerceConflictError(message) from exc
