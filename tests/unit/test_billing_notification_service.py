# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test billing notification service
"""Tests for durable billing notice queueing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fluctara.billing.notification_service import BillingNotificationFlow
from fluctara.billing.subscriptions import CheckoutSession, Subscription
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.platform.models import User


def test_checkout_created_notice_is_idempotent_and_metadata_safe(tmp_path: Path) -> None:
    """Billing checkout notices persist through the real mail policy/outbox path."""
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    service = MailService(store)
    flow = BillingNotificationFlow(mail_store=store, mail_service=service)
    user = User(
        id="user-billing-1",
        email="billing-user@test.io",
        display_name="Billing User",
        created_at="2026-06-27T00:00:00+00:00",
        email_verified_at="2026-06-27T00:00:00+00:00",
    )
    session = CheckoutSession(
        session_id="checkout_123",
        user_id=user.id,
        tier="PREMIUM",
        interval="monthly",
        amount_cents=999,
        currency="usd",
        url="https://provider.invalid/checkout/secret-link",
        status="pending",
        created_at="2026-06-27T00:00:00+00:00",
    )

    first = flow.queue_checkout_created(user=user, session=session)
    second = flow.queue_checkout_created(user=user, session=session)

    assert first["id"] == second["id"]
    assert first["template_key"] == "billing.checkout_created"
    assert first["class"] == "billing"
    assert first["sender_role"] == "billing"
    assert first["from_email"] == "billing@fluctara.com"
    assert first["reply_to_email"] == "billing@fluctara.com"
    assert first["status"] == "queued"
    assert first["metadata"]["flow"] == "billing"
    assert first["metadata"]["event"] == "checkout_created"
    assert first["metadata"]["session_id"] == "checkout_123"
    assert first["metadata"]["contains_marketing"] is False
    assert "url" not in first["metadata"]
    assert "secret-link" not in str(first["metadata"])
    assert [event["event_type"] for event in store.list_events(str(first["id"]))] == ["queued"]


def test_subscription_active_notice_is_idempotent_and_metadata_safe(tmp_path: Path) -> None:
    """Billing activation notices persist through the real mail policy/outbox path."""
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    service = MailService(store)
    flow = BillingNotificationFlow(mail_store=store, mail_service=service)
    user = User(
        id="user-billing-2",
        email="active-billing@test.io",
        display_name="Billing User",
        created_at="2026-06-27T00:00:00+00:00",
        email_verified_at="2026-06-27T00:00:00+00:00",
    )
    subscription = Subscription(
        subscription_id="sub_123",
        user_id=user.id,
        tier="PRO",
        status="active",
        interval="yearly",
        current_period_start="2026-06-27T00:00:00+00:00",
        current_period_end="2027-06-27T00:00:00+00:00",
        created_at="2026-06-27T00:00:00+00:00",
    )

    first = flow.queue_subscription_active(
        user=user,
        subscription=subscription,
        session_id="checkout_123",
    )
    second = flow.queue_subscription_active(
        user=user,
        subscription=subscription,
        session_id="checkout_123",
    )

    assert first["id"] == second["id"]
    assert first["template_key"] == "billing.subscription_active"
    assert first["class"] == "billing"
    assert first["sender_role"] == "billing"
    assert first["status"] == "queued"
    assert first["metadata"]["flow"] == "billing"
    assert first["metadata"]["event"] == "subscription_active"
    assert first["metadata"]["session_id"] == "checkout_123"
    assert first["metadata"]["subscription_id"] == "sub_123"
    assert first["metadata"]["contains_marketing"] is False
    assert "url" not in first["metadata"]
    assert [event["event_type"] for event in store.list_events(str(first["id"]))] == ["queued"]


def test_subscription_cancelled_notice_is_idempotent_and_metadata_safe(tmp_path: Path) -> None:
    """Billing cancellation notices persist through the real mail policy/outbox path."""
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    service = MailService(store)
    flow = BillingNotificationFlow(mail_store=store, mail_service=service)
    user = User(
        id="user-billing-3",
        email="cancelled-billing@test.io",
        display_name="Billing User",
        created_at="2026-06-27T00:00:00+00:00",
        email_verified_at="2026-06-27T00:00:00+00:00",
    )
    subscription = Subscription(
        subscription_id="sub_456",
        user_id=user.id,
        tier="PREMIUM",
        status="active",
        interval="monthly",
        current_period_start="2026-06-27T00:00:00+00:00",
        current_period_end="2026-07-27T00:00:00+00:00",
        created_at="2026-06-27T00:00:00+00:00",
    )

    first = flow.queue_subscription_cancelled(user=user, subscription=subscription)
    second = flow.queue_subscription_cancelled(user=user, subscription=subscription)
    assert first is not None and second is not None

    assert first["id"] == second["id"]
    assert first["template_key"] == "billing.subscription_cancelled"
    assert first["class"] == "billing"
    assert first["sender_role"] == "billing"
    assert first["status"] == "queued"
    assert first["metadata"]["flow"] == "billing"
    assert first["metadata"]["event"] == "subscription_cancelled"
    assert first["metadata"]["subscription_id"] == "sub_456"
    assert first["metadata"]["tier"] == "PREMIUM"
    assert first["metadata"]["interval"] == "monthly"
    assert first["metadata"]["contains_marketing"] is False
    assert "url" not in first["metadata"]
    assert "invoice" not in first["metadata"]
    assert [event["event_type"] for event in store.list_events(str(first["id"]))] == ["queued"]


def test_payment_failed_notice_is_idempotent_and_metadata_safe(tmp_path: Path) -> None:
    """Billing payment-failure notices persist through the real mail policy/outbox path."""
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    service = MailService(store)
    flow = BillingNotificationFlow(mail_store=store, mail_service=service)
    user = User(
        id="user-billing-4",
        email="payment-failed@test.io",
        display_name="Billing User",
        created_at="2026-06-27T00:00:00+00:00",
        email_verified_at="2026-06-27T00:00:00+00:00",
    )

    first = flow.queue_payment_failed(
        user=user,
        provider="stripe",
        invoice_id="in_123",
        subscription_id="sub_789",
        amount_due_cents=1999,
        currency="usd",
    )
    second = flow.queue_payment_failed(
        user=user,
        provider="stripe",
        invoice_id="in_123",
        subscription_id="sub_789",
        amount_due_cents=1999,
        currency="usd",
    )

    assert first["id"] == second["id"]
    assert first["template_key"] == "billing.payment_failed"
    assert first["class"] == "billing"
    assert first["sender_role"] == "billing"
    assert first["status"] == "queued"
    assert first["metadata"]["flow"] == "billing"
    assert first["metadata"]["event"] == "payment_failed"
    assert first["metadata"]["invoice_id"] == "in_123"
    assert first["metadata"]["subscription_id"] == "sub_789"
    assert first["metadata"]["amount_due_cents"] == 1999
    assert first["metadata"]["currency"] == "usd"
    assert first["metadata"]["provider"] == "stripe"
    assert first["metadata"]["contains_marketing"] is False
    assert "url" not in first["metadata"]
    assert "link" not in first["metadata"]
    assert "customer_email" not in first["metadata"]
    assert [event["event_type"] for event in store.list_events(str(first["id"]))] == ["queued"]


def test_invoice_available_notice_is_idempotent_and_metadata_safe(tmp_path: Path) -> None:
    """Billing invoice notices persist through the real mail policy/outbox path."""
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    service = MailService(store)
    flow = BillingNotificationFlow(mail_store=store, mail_service=service)
    user = User(
        id="user-billing-5",
        email="invoice-available@test.io",
        display_name="Billing User",
        created_at="2026-06-27T00:00:00+00:00",
        email_verified_at="2026-06-27T00:00:00+00:00",
    )

    first = flow.queue_invoice_available(
        user=user,
        provider="stripe",
        invoice_id="in_paid_123",
        subscription_id="sub_paid_123",
        amount_paid_cents=1999,
        currency="usd",
    )
    second = flow.queue_invoice_available(
        user=user,
        provider="stripe",
        invoice_id="in_paid_123",
        subscription_id="sub_paid_123",
        amount_paid_cents=1999,
        currency="usd",
    )

    assert first["id"] == second["id"]
    assert first["template_key"] == "billing.invoice_available"
    assert first["class"] == "billing"
    assert first["sender_role"] == "billing"
    assert first["status"] == "queued"
    assert first["metadata"]["flow"] == "billing"
    assert first["metadata"]["event"] == "invoice_available"
    assert first["metadata"]["invoice_id"] == "in_paid_123"
    assert first["metadata"]["subscription_id"] == "sub_paid_123"
    assert first["metadata"]["amount_paid_cents"] == 1999
    assert first["metadata"]["currency"] == "usd"
    assert first["metadata"]["provider"] == "stripe"
    assert first["metadata"]["contains_marketing"] is False
    assert "url" not in first["metadata"]
    assert "link" not in first["metadata"]
    assert "customer_email" not in first["metadata"]
    assert "invoice_pdf" not in first["metadata"]
    assert [event["event_type"] for event in store.list_events(str(first["id"]))] == ["queued"]


def _lifecycle_flow(
    tmp_path: Path,
) -> tuple[SQLiteMailStore, BillingNotificationFlow, User, Subscription]:
    """Real mail store, flow, account and subscription for lifecycle transition tests."""
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    flow = BillingNotificationFlow(mail_store=store, mail_service=MailService(store))
    user = User(
        id="user-billing-lifecycle",
        email="lifecycle-billing@test.io",
        display_name="Billing User",
        created_at="2026-09-13T00:00:00+00:00",
        email_verified_at="2026-09-13T00:00:00+00:00",
    )
    subscription = Subscription(
        subscription_id="sub_lifecycle",
        user_id=user.id,
        tier="PREMIUM",
        status="active",
        interval="monthly",
        current_period_start="2026-09-13T00:00:00+00:00",
        current_period_end="2026-10-13T00:00:00+00:00",
        created_at="2026-09-13T00:00:00+00:00",
    )
    return store, flow, user, subscription


def test_repeated_cancellations_and_withdrawals_each_notify_once(tmp_path: Path) -> None:
    """Cancel, withdraw, cancel again: three notices; redeliveries of each add none."""
    _, flow, user, subscription = _lifecycle_flow(tmp_path)

    def cancel(cancellation_id: str) -> dict[str, Any]:
        row = flow.queue_subscription_cancelled(
            user=user, subscription=subscription, cancellation_id=cancellation_id
        )
        assert row is not None
        return row

    def resume(resumed_at: str) -> dict[str, Any]:
        row = flow.queue_subscription_resumed(
            user=user, subscription=subscription, resumed_at=resumed_at
        )
        assert row is not None
        return row

    first = cancel("2026-09-13T16:28:33Z")
    assert cancel("2026-09-13T16:28:33Z")["id"] == first["id"]
    resumed = resume("2026-09-13T16:28:56Z")
    assert resume("2026-09-13T16:28:56Z")["id"] == resumed["id"]
    again = cancel("2026-09-14T09:00:00Z")

    assert len({first["id"], resumed["id"], again["id"]}) == 3
    assert first["metadata"]["cancellation_id"] == "2026-09-13T16:28:33Z"
    assert resumed["template_key"] == "billing.subscription_resumed"
    assert resumed["metadata"]["event"] == "subscription_resumed"
    assert resumed["metadata"]["resumed_at"] == "2026-09-13T16:28:56Z"
    assert resumed["metadata"]["current_period_end"] == "2026-10-13T00:00:00+00:00"
    assert resumed["metadata"]["contains_marketing"] is False
    assert "renews on 2026-10-13T00:00:00+00:00" in resumed["text_body"]


def test_an_ended_subscription_notifies_once_whatever_reports_the_end(tmp_path: Path) -> None:
    """The customer's cancel request and the provider's canceled/revoked events share one notice."""
    store, flow, user, subscription = _lifecycle_flow(tmp_path)
    scheduled = flow.queue_subscription_cancelled(
        user=user, subscription=subscription, cancellation_id="2026-09-13T16:28:33Z"
    )
    assert scheduled is not None
    ended = flow.queue_subscription_ended(
        user=user, subscription=subscription, ended_at="2026-09-13T16:29:21Z"
    )
    repeat = flow.queue_subscription_ended(
        user=user, subscription=subscription, ended_at="2026-09-13T16:29:22Z"
    )

    assert ended["id"] != scheduled["id"]
    assert (
        flow.queue_subscription_cancelled(
            user=user, subscription=subscription, cancellation_id="2026-09-13T16:28:33Z"
        )
        is None
    ), "a late scheduled-cancellation event must not say access remains"
    assert (
        flow.queue_subscription_resumed(
            user=user, subscription=subscription, resumed_at="2026-09-13T16:28:56Z"
        )
        is None
    ), "a late withdrawal event must not say the subscription continues"
    assert repeat["id"] == ended["id"]
    assert ended["template_key"] == "billing.subscription_ended"
    assert ended["metadata"]["event"] == "subscription_ended"
    assert ended["metadata"]["ended_at"] == "2026-09-13T16:29:21Z"
    assert "no longer available" in ended["text_body"]
    assert "remains available" not in ended["text_body"]
    assert "remains available until 2026-10-13" in scheduled["text_body"]
    assert "url" not in ended["metadata"]
    assert [event["event_type"] for event in store.list_events(str(ended["id"]))] == ["queued"]


def test_payment_failures_in_different_periods_of_one_subscription_each_notify(
    tmp_path: Path,
) -> None:
    """A past-due subscription id is long-lived; the occurrence separates its failures."""
    _, flow, user, _ = _lifecycle_flow(tmp_path)

    def fail(occurrence: str) -> dict[str, Any]:
        return flow.queue_payment_failed(
            user=user,
            provider="polar",
            invoice_id="sub_lifecycle",
            subscription_id="sub_lifecycle",
            amount_due_cents=999,
            currency="eur",
            occurrence=occurrence,
        )

    august = fail("2026-08-01T00:00:00Z")
    september = fail("2026-09-01T00:00:00Z")
    assert fail("2026-09-01T00:00:00Z")["id"] == september["id"]
    assert august["id"] != september["id"]
