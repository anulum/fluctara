# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Billing notification service
"""Billing notification orchestration through the durable mail outbox."""

from __future__ import annotations

import os
from typing import Any

from fluctara.billing.subscriptions import CheckoutSession, Subscription
from fluctara.mail.bootstrap import (
    ensure_billing_checkout_created_mail_contract,
    ensure_billing_invoice_available_mail_contract,
    ensure_billing_payment_failed_mail_contract,
    ensure_billing_subscription_active_mail_contract,
    ensure_billing_subscription_cancelled_mail_contract,
)
from fluctara.mail.models import MailQueueRequest
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.platform.models import User


class BillingNotificationFlow:
    """Queue mandatory billing notices without direct transport access."""

    def __init__(
        self,
        *,
        mail_store: SQLiteMailStore,
        mail_service: MailService,
    ) -> None:
        self._mail_store = mail_store
        self._mail_service = mail_service

    def queue_checkout_created(
        self,
        *,
        user: User,
        session: CheckoutSession,
    ) -> dict[str, Any]:
        """Queue a mandatory notice after checkout-session creation.

        Parameters
        ----------
        user:
            Account that started the checkout flow.
        session:
            Persisted checkout session returned by SubscriptionBilling.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row.
        """
        ensure_billing_checkout_created_mail_contract(self._mail_store)
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="billing.checkout_created",
                message_class="billing",
                sender_role="billing",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={
                    "billing_email": _billing_email(),
                    "interval": session.interval,
                    "tier": session.tier,
                },
                idempotency_key=f"billing.checkout_created:{session.session_id}",
                metadata={
                    "flow": "billing",
                    "event": "checkout_created",
                    "session_id": session.session_id,
                    "tier": session.tier,
                    "interval": session.interval,
                    "amount_cents": session.amount_cents,
                    "currency": session.currency,
                    "provider": "local_checkout_session",
                    "contains_marketing": False,
                },
            )
        )

    def queue_subscription_active(
        self,
        *,
        user: User,
        subscription: Subscription,
        session_id: str,
    ) -> dict[str, Any]:
        """Queue a mandatory notice after subscription activation.

        Parameters
        ----------
        user:
            Account whose subscription became active.
        subscription:
            Persisted subscription returned by SubscriptionBilling.
        session_id:
            Checkout session that produced the subscription.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row.
        """
        ensure_billing_subscription_active_mail_contract(self._mail_store)
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="billing.subscription_active",
                message_class="billing",
                sender_role="billing",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={
                    "billing_email": _billing_email(),
                    "current_period_end": subscription.current_period_end,
                    "interval": subscription.interval,
                    "tier": subscription.tier,
                },
                idempotency_key=f"billing.subscription_active:{subscription.subscription_id}",
                metadata={
                    "flow": "billing",
                    "event": "subscription_active",
                    "session_id": session_id,
                    "subscription_id": subscription.subscription_id,
                    "tier": subscription.tier,
                    "interval": subscription.interval,
                    "current_period_end": subscription.current_period_end,
                    "provider": "local_checkout_session",
                    "contains_marketing": False,
                },
            )
        )

    def queue_subscription_cancelled(
        self,
        *,
        user: User,
        subscription: Subscription,
    ) -> dict[str, Any]:
        """Queue a mandatory notice after subscription cancellation.

        Parameters
        ----------
        user:
            Account whose subscription was cancelled.
        subscription:
            Bounded subscription snapshot captured before the cancellation was
            applied. Provider URLs, invoice links, and secrets must not be
            included in this object.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row.
        """
        ensure_billing_subscription_cancelled_mail_contract(self._mail_store)
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="billing.subscription_cancelled",
                message_class="billing",
                sender_role="billing",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={
                    "billing_email": _billing_email(),
                    "current_period_end": subscription.current_period_end,
                    "interval": subscription.interval,
                    "tier": subscription.tier,
                },
                idempotency_key=f"billing.subscription_cancelled:{subscription.subscription_id}",
                metadata={
                    "flow": "billing",
                    "event": "subscription_cancelled",
                    "subscription_id": subscription.subscription_id,
                    "tier": subscription.tier,
                    "interval": subscription.interval,
                    "current_period_end": subscription.current_period_end,
                    "provider": "billing_subscription_snapshot",
                    "contains_marketing": False,
                },
            )
        )

    def queue_payment_failed(
        self,
        *,
        user: User,
        provider: str,
        invoice_id: str,
        subscription_id: str,
        amount_due_cents: int,
        currency: str,
    ) -> dict[str, Any]:
        """Queue a mandatory notice after a verified payment-failure event.

        Parameters
        ----------
        user:
            Account owner resolved from trusted provider event metadata.
        provider:
            Verified billing provider that emitted the event.
        invoice_id:
            Provider invoice identifier used as the idempotency boundary.
        subscription_id:
            Provider subscription identifier when present.
        amount_due_cents:
            Provider-reported amount due in minor currency units.
        currency:
            Provider-reported ISO currency code.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row.
        """
        ensure_billing_payment_failed_mail_contract(self._mail_store)
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="billing.payment_failed",
                message_class="billing",
                sender_role="billing",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={"billing_email": _billing_email()},
                idempotency_key=f"billing.payment_failed:{provider}:{invoice_id}",
                metadata={
                    "flow": "billing",
                    "event": "payment_failed",
                    "invoice_id": invoice_id,
                    "subscription_id": subscription_id,
                    "amount_due_cents": amount_due_cents,
                    "currency": currency,
                    "provider": provider,
                    "contains_marketing": False,
                },
            )
        )

    def queue_invoice_available(
        self,
        *,
        user: User,
        provider: str,
        invoice_id: str,
        subscription_id: str,
        amount_paid_cents: int,
        currency: str,
    ) -> dict[str, Any]:
        """Queue a mandatory notice after a verified paid-invoice event.

        Parameters
        ----------
        user:
            Account owner resolved from trusted provider event metadata.
        provider:
            Verified billing provider that emitted the event.
        invoice_id:
            Provider invoice identifier used as the idempotency boundary.
        subscription_id:
            Provider subscription identifier when present.
        amount_paid_cents:
            Provider-reported paid amount in minor currency units.
        currency:
            Provider-reported ISO currency code.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row.
        """
        ensure_billing_invoice_available_mail_contract(self._mail_store)
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="billing.invoice_available",
                message_class="billing",
                sender_role="billing",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={"billing_email": _billing_email()},
                idempotency_key=f"billing.invoice_available:{provider}:{invoice_id}",
                metadata={
                    "flow": "billing",
                    "event": "invoice_available",
                    "invoice_id": invoice_id,
                    "subscription_id": subscription_id,
                    "amount_paid_cents": amount_paid_cents,
                    "currency": currency,
                    "provider": provider,
                    "contains_marketing": False,
                },
            )
        )


def _billing_email() -> str:
    return os.environ.get("FLUCTARA_MAIL_BILLING", "billing@fluctara.com")
