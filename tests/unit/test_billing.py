# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.billing.engine import BillingEngine


def test_demo_mode_by_default():
    engine = BillingEngine()
    assert not engine.is_live


def test_create_checkout_session():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM", "monthly")
    assert session.user_id == "u1"
    assert session.tier == "PREMIUM"
    assert session.interval == "monthly"
    assert session.amount_cents == 999  # $9.99
    assert session.status == "pending"
    assert "demo=true" in session.url


def test_create_checkout_yearly():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM", "yearly")
    assert session.amount_cents == 9999  # $99.99


def test_create_checkout_pro():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PRO", "monthly")
    assert session.amount_cents == 1999  # $19.99


def test_complete_checkout():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM")
    sub = engine.complete_checkout(session.session_id)
    assert sub is not None
    assert sub.user_id == "u1"
    assert sub.tier == "PREMIUM"
    assert sub.status == "active"
    assert sub.current_period_start != ""
    assert sub.current_period_end != ""


def test_complete_checkout_invalid_session():
    engine = BillingEngine()
    assert engine.complete_checkout("nonexistent") is None


def test_complete_checkout_already_completed():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PRO")
    engine.complete_checkout(session.session_id)
    assert engine.complete_checkout(session.session_id) is None


def test_get_subscription():
    engine = BillingEngine()
    assert engine.get_subscription("u1") is None

    session = engine.create_checkout_session("u1", "PREMIUM")
    engine.complete_checkout(session.session_id)

    sub = engine.get_subscription("u1")
    assert sub is not None
    assert sub["tier"] == "PREMIUM"
    assert sub["status"] == "active"


def test_cancel_subscription():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PRO")
    engine.complete_checkout(session.session_id)

    assert engine.cancel_subscription("u1") is True
    sub = engine.get_subscription("u1")
    assert sub["status"] == "canceled"
    assert sub["canceled_at"] is not None


def test_cancel_nonexistent():
    engine = BillingEngine()
    assert engine.cancel_subscription("nobody") is False


def test_cancel_already_canceled():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM")
    engine.complete_checkout(session.session_id)
    engine.cancel_subscription("u1")
    assert engine.cancel_subscription("u1") is False


def test_get_invoices():
    engine = BillingEngine()
    assert engine.get_invoices("u1") == []

    session = engine.create_checkout_session("u1", "PREMIUM")
    engine.complete_checkout(session.session_id)

    invoices = engine.get_invoices("u1")
    assert len(invoices) == 1
    assert invoices[0]["amount_cents"] == 999
    assert invoices[0]["status"] == "paid"


def test_user_tier_default():
    engine = BillingEngine()
    assert engine.user_tier("u1") == "FREE"


def test_user_tier_after_subscription():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PRO")
    engine.complete_checkout(session.session_id)
    assert engine.user_tier("u1") == "PRO"


def test_user_tier_after_cancel():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM")
    engine.complete_checkout(session.session_id)
    engine.cancel_subscription("u1")
    assert engine.user_tier("u1") == "FREE"


def test_handle_webhook_checkout_completed():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM")
    result = engine.handle_webhook(
        "checkout.session.completed",
        {"metadata": {"fluctara_session_id": session.session_id}},
    )
    assert result["action"] == "subscription_created"
    assert result["ok"] is True


def test_handle_webhook_subscription_deleted():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PRO")
    engine.complete_checkout(session.session_id)
    result = engine.handle_webhook(
        "customer.subscription.deleted",
        {"metadata": {"user_id": "u1"}},
    )
    assert result["action"] == "subscription_canceled"
    assert result["ok"] is True


def test_handle_webhook_unknown_event():
    engine = BillingEngine()
    result = engine.handle_webhook("charge.refunded", {})
    assert result["action"] == "ignored"


def test_get_checkout_session():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "PREMIUM")
    retrieved = engine.get_checkout_session(session.session_id)
    assert retrieved is not None
    assert retrieved["tier"] == "PREMIUM"


def test_get_checkout_session_not_found():
    engine = BillingEngine()
    assert engine.get_checkout_session("fake") is None


def test_free_tier_zero_amount():
    engine = BillingEngine()
    session = engine.create_checkout_session("u1", "FREE")
    assert session.amount_cents == 0
