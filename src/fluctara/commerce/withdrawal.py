# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withdrawal statements
"""Store a consumer's withdrawal from a contract and confirm it by mail at once.

The statement counts from the moment it arrives. Whether the right to withdraw still
exists, and the refund, are decided by a person, who gets the stored facts by mail.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from fluctara.commerce.purchase_custody import PurchaseCustody
from fluctara.contracts.withdrawal import WithdrawalReceipt, WithdrawalStatement
from fluctara.db.models import (
    CommerceDeliveryRecord,
    CommerceEntitlementRecord,
    CommercePurchaseAccessRecord,
    CommercePurchaseAssetRecord,
    CommerceWithdrawalRecord,
)
from fluctara.mail.bootstrap import ensure_withdrawal_mail_contracts, support_address
from fluctara.mail.models import MailQueueRequest
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore

STATEMENT_WINDOW = timedelta(hours=24)
MAX_CONFIRMATIONS_PER_WINDOW = 5
CONFIRMED = "A confirmation was sent to the consumer."
NOT_CONFIRMED = (
    f"No confirmation was sent, because this address already got {MAX_CONFIRMATIONS_PER_WINDOW} "
    "of them within a day. Confirm this statement to the consumer yourself."
)


def spoken_time(value: datetime) -> str:
    """Write a time as a page or a message states it, always in UTC."""
    return f"{_utc(value):%d %B %Y, %H:%M:%S} UTC"


def _utc(value: datetime) -> datetime:
    """Read a stored time without an offset as UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class WithdrawalService:
    """Keep statements sealed and queue the two messages that follow one."""

    def __init__(
        self,
        db: Session,
        *,
        custody: PurchaseCustody,
        mail_store: SQLiteMailStore,
        mail_service: MailService,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """Wire the statement store to the purchase custody and the mail queue."""
        self._db = db
        self._custody = custody
        self._mail_store = mail_store
        self._mail = mail_service
        self._now = now or (lambda: datetime.now(UTC))

    def declare(self, merchant_id: str, statement: WithdrawalStatement) -> WithdrawalReceipt:
        """Store a statement, confirm it to the consumer and tell the support address.

        The same statement sent again within a day, for example by a second click, keeps
        its first number and time and sends no further message. Every statement is stored
        and reported to the support address. Only the confirmations by mail are limited,
        because a stranger can enter the address of somebody else: after
        ``MAX_CONFIRMATIONS_PER_WINDOW`` of them within a day the support address is asked
        to confirm by hand.

        Parameters
        ----------
        merchant_id : str
            Server-owned merchant scope.
        statement : WithdrawalStatement
            Name, contract and address as the consumer wrote them.

        Returns
        -------
        WithdrawalReceipt
            Number of the statement, the time at which it arrived, and whether a
            confirmation goes out by mail.
        """
        now = _utc(self._now())
        content = json.dumps(statement.model_dump(), sort_keys=True, ensure_ascii=False)
        email_digest = self._custody.email_digest(statement.email)
        digest = self._custody.digest("withdrawal", content)
        recent = (
            self._db.query(CommerceWithdrawalRecord)
            .filter(
                CommerceWithdrawalRecord.merchant_id == merchant_id,
                CommerceWithdrawalRecord.email_digest == email_digest,
                CommerceWithdrawalRecord.received_at > now - STATEMENT_WINDOW,
            )
            .order_by(CommerceWithdrawalRecord.received_at)
            .all()
        )
        place, row = next(
            ((place, row) for place, row in enumerate(recent) if row.statement_digest == digest),
            (len(recent), None),
        )
        if row is None:
            row = CommerceWithdrawalRecord(
                merchant_id=merchant_id,
                statement_id="W-" + secrets.token_hex(6).upper(),
                email_digest=email_digest,
                statement_digest=digest,
                statement_ciphertext=self._custody.seal(content),
                received_at=now,
            )
            self._db.add(row)
            self._db.commit()
        receipt = WithdrawalReceipt(
            statement_id=row.statement_id,
            received_at=_utc(row.received_at),
            confirmed_by_mail=place < MAX_CONFIRMATIONS_PER_WINDOW,
        )
        # The mail queue knows both keys, so a repeated statement queues nothing twice, and a
        # statement whose first messages could not be queued gets them now.
        self._queue_messages(merchant_id, statement, receipt)
        return receipt

    def _queue_messages(
        self, merchant_id: str, statement: WithdrawalStatement, receipt: WithdrawalReceipt
    ) -> None:
        """Queue the confirmation, unless the address had enough, and the notice to support."""
        ensure_withdrawal_mail_contracts(self._mail_store)
        variables = {
            "statement_id": receipt.statement_id,
            "received_at": spoken_time(receipt.received_at),
            "name": statement.name,
            "contract": statement.contract,
            "email": statement.email,
            "support_email": support_address(),
        }
        if receipt.confirmed_by_mail:
            self._mail.queue_template(
                MailQueueRequest(
                    template_key="purchase.withdrawal_receipt",
                    message_class="product_notice",
                    sender_role="no-reply",
                    to_email=statement.email,
                    user_id=None,
                    locale="en",
                    variables=variables,
                    idempotency_key=f"withdrawal-receipt:{receipt.statement_id}",
                    metadata={"purpose": "withdrawal_receipt"},
                )
            )
        self._mail.queue_template(
            MailQueueRequest(
                template_key="purchase.withdrawal_notice",
                message_class="operational",
                sender_role="no-reply",
                to_email=support_address(),
                user_id=None,
                locale="en",
                variables={
                    **variables,
                    "confirmation": CONFIRMED if receipt.confirmed_by_mail else NOT_CONFIRMED,
                    "purchases": self._stored_purchases(merchant_id, statement.email),
                },
                idempotency_key=f"withdrawal-notice:{receipt.statement_id}",
                metadata={"purpose": "withdrawal_notice"},
            )
        )

    def _stored_purchases(self, merchant_id: str, email: str) -> str:
        """Describe the purchases of an address by order, payment and first download."""
        digest = self._custody.email_digest(email)
        access = CommercePurchaseAccessRecord
        rows = (
            self._db.query(access)
            .filter(
                access.merchant_id == merchant_id,
                (access.payer_email_digest == digest) | (access.email_digest == digest),
            )
            .order_by(access.created_at)
            .all()
        )
        if not rows:
            return "No purchase of a programme without an account is stored under this address."
        return "\n".join(self._purchase_line(row) for row in rows)

    def _purchase_line(self, row: CommercePurchaseAccessRecord) -> str:
        """State what decides about the right to withdraw from one purchase.

        A buyer can load the files with the link of the purchase or, once the order belongs
        to an account, with a delivery ticket of that account. Both ways count.
        """
        asset = CommercePurchaseAssetRecord
        delivery = CommerceDeliveryRecord
        entitlement = CommerceEntitlementRecord
        by_link = self._db.query(asset.first_download_at).filter(
            asset.merchant_id == row.merchant_id, asset.purchase_id == row.purchase_id
        )
        by_account = (
            self._db.query(delivery.created_at)
            .join(
                entitlement,
                (entitlement.merchant_id == delivery.merchant_id)
                & (entitlement.entitlement_id == delivery.entitlement_id),
            )
            .filter(
                entitlement.merchant_id == row.merchant_id,
                entitlement.order_id == row.order_id,
                delivery.request_count > 0,
            )
        )
        fetched = [_utc(time) for (time,) in (*by_link, *by_account) if time is not None]
        paid = "not paid" if row.activated_at is None else f"paid {spoken_time(row.activated_at)}"
        download = (
            f"first download {spoken_time(min(fetched))}" if fetched else "no download recorded"
        )
        return f"Order {row.order_id}: {row.state}, {paid}, {download}."
