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
