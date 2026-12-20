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
    ensure_billing_subscription_ended_mail_contract,
    ensure_billing_subscription_resumed_mail_contract,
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
        """Register each mail contract before queuing the corresponding notice."""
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
        user : User
            Account that started the checkout flow.
        session : CheckoutSession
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
        user : User
            Account whose subscription became active.
        subscription : Subscription
            Persisted subscription returned by SubscriptionBilling.
        session_id : str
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
        cancellation_id: str = "",
    ) -> dict[str, Any] | None:
        """Queue a mandatory notice after a cancellation that keeps access until the period end.

        Parameters
        ----------
        user : User
            Account whose subscription was cancelled.
        subscription : Subscription
            Bounded subscription snapshot whose ``current_period_end`` is the moment paid
            access ends. Provider URLs, invoice links, and secrets must not be included.
        cancellation_id : str
            Identity of this cancellation, such as the provider's cancellation time. A
            cancellation withdrawn and made again is a new notice; a redelivery of the same
            one is not. Empty keeps one notice per subscription.

        Returns
        -------
        dict[str, Any] | None
            Persisted outbox row, or None when the subscription's end was already announced:
            a late cancellation event must not tell the customer access remains.
        """
        if self._ended_notice_exists(subscription):
            return None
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
                idempotency_key=_transition_key(
                    "billing.subscription_cancelled", subscription.subscription_id, cancellation_id
                ),
                metadata={
                    "flow": "billing",
                    "event": "subscription_cancelled",
                    "subscription_id": subscription.subscription_id,
                    "cancellation_id": cancellation_id,
                    "tier": subscription.tier,
                    "interval": subscription.interval,
                    "current_period_end": subscription.current_period_end,
                    "provider": "billing_subscription_snapshot",
                    "contains_marketing": False,
                },
            )
        )

    def queue_subscription_ended(
        self,
        *,
        user: User,
        subscription: Subscription,
        ended_at: str,
    ) -> dict[str, Any]:
        """Queue a mandatory notice when paid access has actually ended.

        A subscription ends once, so every report of the same ending — the provider's
        cancellation and revocation events, their redeliveries and the customer's own
        cancel request — yields one notice.

        Parameters
        ----------
        user : User
            Account whose subscription ended.
        subscription : Subscription
            Bounded snapshot of the ended subscription.
        ended_at : str
            ISO 8601 time the provider ended paid access.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row.
        """
        ensure_billing_subscription_ended_mail_contract(self._mail_store)
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="billing.subscription_ended",
                message_class="billing",
                sender_role="billing",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={
                    "billing_email": _billing_email(),
                    "ended_at": ended_at,
                    "interval": subscription.interval,
                    "tier": subscription.tier,
                },
                idempotency_key=_ended_key(subscription),
                metadata={
                    "flow": "billing",
                    "event": "subscription_ended",
                    "subscription_id": subscription.subscription_id,
                    "tier": subscription.tier,
                    "interval": subscription.interval,
                    "ended_at": ended_at,
                    "provider": "billing_subscription_snapshot",
                    "contains_marketing": False,
                },
            )
        )

    def queue_subscription_resumed(
        self,
        *,
        user: User,
        subscription: Subscription,
        resumed_at: str,
    ) -> dict[str, Any] | None:
        """Queue a mandatory notice when a scheduled cancellation is withdrawn.

        Parameters
        ----------
        user : User
            Account whose subscription continues.
        subscription : Subscription
            Bounded snapshot whose ``current_period_end`` is the next renewal.
        resumed_at : str
            Identity of this withdrawal, such as the provider's modification time, so a later
            cancellation and withdrawal notify again while redeliveries do not.

        Returns
        -------
        dict[str, Any] | None
            Persisted outbox row, or None when the subscription's end was already announced:
            a late withdrawal event must not tell the customer it continues.
        """
        if self._ended_notice_exists(subscription):
            return None
        ensure_billing_subscription_resumed_mail_contract(self._mail_store)
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="billing.subscription_resumed",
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
                idempotency_key=_transition_key(
                    "billing.subscription_resumed", subscription.subscription_id, resumed_at
                ),
                metadata={
                    "flow": "billing",
                    "event": "subscription_resumed",
                    "subscription_id": subscription.subscription_id,
                    "tier": subscription.tier,
                    "interval": subscription.interval,
                    "current_period_end": subscription.current_period_end,
                    "resumed_at": resumed_at,
                    "provider": "billing_subscription_snapshot",
                    "contains_marketing": False,
                },
            )
        )

    def _ended_notice_exists(self, subscription: Subscription) -> bool:
        """Whether this subscription's end was already announced."""
        return self._mail_store.get_outbox_by_idempotency_key(_ended_key(subscription)) is not None

    def queue_payment_failed(
        self,
        *,
        user: User,
        provider: str,
        invoice_id: str,
        subscription_id: str,
        amount_due_cents: int,
        currency: str,
        occurrence: str = "",
    ) -> dict[str, Any]:
        """Queue a mandatory notice after a verified payment-failure event.

        Parameters
        ----------
        user : User
            Account owner resolved from trusted provider event metadata.
        provider : str
            Verified billing provider that emitted the event.
        invoice_id : str
            Provider invoice identifier used as the idempotency boundary.
        subscription_id : str
            Provider subscription identifier when present.
        amount_due_cents : int
            Provider-reported amount due in minor currency units.
        currency : str
            Provider-reported ISO currency code.
        occurrence : str
            Identity of this failure when ``invoice_id`` names a long-lived object, such as a
            subscription that can fall past due in more than one period. Empty keeps one
            notice per invoice.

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
                idempotency_key=_transition_key(
                    f"billing.payment_failed:{provider}", invoice_id, occurrence
                ),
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
        user : User
            Account owner resolved from trusted provider event metadata.
        provider : str
            Verified billing provider that emitted the event.
        invoice_id : str
            Provider invoice identifier used as the idempotency boundary.
        subscription_id : str
            Provider subscription identifier when present.
        amount_paid_cents : int
            Provider-reported paid amount in minor currency units.
        currency : str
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


def _transition_key(prefix: str, subject: str, transition: str) -> str:
    """Build an outbox idempotency key, distinguishing repeated transitions of one subject."""
    return f"{prefix}:{subject}:{transition}" if transition else f"{prefix}:{subject}"


def _ended_key(subscription: Subscription) -> str:
    """Idempotency key of the one ended notice a subscription can have."""
    return f"billing.subscription_ended:{subscription.subscription_id}"
