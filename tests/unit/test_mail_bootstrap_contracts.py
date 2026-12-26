# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test mail bootstrap contracts
"""Tests for reviewed default mail identity and template seeding."""

from __future__ import annotations

from pathlib import Path

from fluctara.mail.bootstrap import (
    ensure_account_recovery_mail_contract,
    ensure_account_verification_mail_contract,
    ensure_billing_checkout_created_mail_contract,
    ensure_billing_invoice_available_mail_contract,
    ensure_billing_payment_failed_mail_contract,
    ensure_billing_subscription_active_mail_contract,
    ensure_billing_subscription_cancelled_mail_contract,
    ensure_billing_subscription_ended_mail_contract,
    ensure_billing_subscription_resumed_mail_contract,
    ensure_passkey_recovery_mail_contract,
    ensure_purchase_access_mail_contract,
    ensure_security_login_alert_mail_contract,
    ensure_security_mfa_mail_contracts,
    ensure_security_passkey_recovered_mail_contract,
    ensure_security_password_changed_mail_contract,
    ensure_withdrawal_mail_contracts,
)
from fluctara.mail.sqlite_store import SQLiteMailStore


def test_default_mail_contracts_seed_approved_templates(tmp_path: Path) -> None:
    """All reviewed default templates seed through the real SQLite mail store."""
    store = SQLiteMailStore(str(tmp_path / "mail.db"))

    ensure_account_verification_mail_contract(store)
    ensure_account_recovery_mail_contract(store)
    ensure_passkey_recovery_mail_contract(store)
    ensure_security_passkey_recovered_mail_contract(store)
    ensure_security_password_changed_mail_contract(store)
    ensure_security_mfa_mail_contracts(store)
    ensure_security_login_alert_mail_contract(store)
    ensure_billing_checkout_created_mail_contract(store)
    ensure_billing_subscription_active_mail_contract(store)
    ensure_billing_subscription_cancelled_mail_contract(store)
    ensure_billing_subscription_ended_mail_contract(store)
    ensure_billing_subscription_resumed_mail_contract(store)
    ensure_billing_payment_failed_mail_contract(store)
    ensure_billing_invoice_available_mail_contract(store)
    ensure_purchase_access_mail_contract(store)
    ensure_withdrawal_mail_contracts(store)

    identities = {
        str(role): store.get_identity(str(role)) for role in ("no-reply", "security", "billing")
    }
    assert identities["no-reply"] is not None
    assert identities["security"] is not None
    assert identities["billing"] is not None
    assert identities["billing"]["from_email"] == "billing@fluctara.com"

    expected_templates = {
        "account.email_verification": "account",
        "account.password_reset": "account",
        "account.passkey_recovery": "account",
        "security.passkey_recovered": "security",
        "security.password_changed": "security",
        "security.mfa_enabled": "security",
        "security.mfa_disabled": "security",
        "security.login_alert": "security",
        "billing.checkout_created": "billing",
        "billing.subscription_active": "billing",
        "billing.subscription_cancelled": "billing",
        "billing.subscription_ended": "billing",
        "billing.subscription_resumed": "billing",
        "billing.payment_failed": "billing",
        "billing.invoice_available": "billing",
        "purchase.passwordless_access": "product_notice",
        "purchase.withdrawal_receipt": "product_notice",
        "purchase.withdrawal_notice": "operational",
    }
    for key, message_class in expected_templates.items():
        template = store.get_template(key, "en")
        assert template is not None
        assert template["class"] == message_class
        assert template["approved"] is True
        assert template["requires_consent"] is False
        assert template["requires_unsubscribe"] is False
