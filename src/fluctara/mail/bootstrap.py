# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail bootstrap
"""Reviewed default mail identities and templates for account lifecycle mail."""

from __future__ import annotations

import os

from fluctara.mail.sqlite_store import SQLiteMailStore


def support_address() -> str:
    """Return the address at which a person answers."""
    return os.environ.get("FLUCTARA_MAIL_SUPPORT", "support@fluctara.com")


def _ensure_no_reply_identity(store: SQLiteMailStore) -> None:
    """Seed the shared no-reply identity used by transactional account mail."""
    default_from = os.environ.get("FLUCTARA_MAIL_DEFAULT_FROM", "no-reply@fluctara.com")
    reply_to = os.environ.get("FLUCTARA_MAIL_REPLY_TO", "support@fluctara.com")
    store.upsert_identity(
        {
            "id": "identity-no-reply",
            "role": "no-reply",
            "from_email": default_from,
            "reply_to_email": reply_to,
            "display_name": "Fluctara",
            "transport": "sink",
            "active": True,
        }
    )


def _ensure_security_identity(store: SQLiteMailStore) -> None:
    """Seed the shared security identity used by mandatory security notices."""
    from_email = os.environ.get("FLUCTARA_MAIL_SECURITY_FROM", "security@fluctara.com")
    reply_to = support_address()
    store.upsert_identity(
        {
            "id": "identity-security",
            "role": "security",
            "from_email": from_email,
            "reply_to_email": reply_to,
            "display_name": "Fluctara Security",
            "transport": "sink",
            "active": True,
        }
    )


def _ensure_billing_identity(store: SQLiteMailStore) -> None:
    """Seed the shared billing identity used by mandatory billing notices."""
    from_email = os.environ.get("FLUCTARA_MAIL_BILLING", "billing@fluctara.com")
    reply_to = os.environ.get("FLUCTARA_MAIL_BILLING_REPLY_TO", from_email)
    store.upsert_identity(
        {
            "id": "identity-billing",
            "role": "billing",
            "from_email": from_email,
            "reply_to_email": reply_to,
            "display_name": "Fluctara Billing",
            "transport": "sink",
            "active": True,
        }
    )


def ensure_account_verification_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the required account-verification sender and template idempotently.

    The seeded template is transactional account mail, approved by code review,
    and intentionally contains no marketing variables or promotional blocks.
    Deployment can override sender addresses through environment variables while
    preserving the same policy-gated outbox contract.
    """
    _ensure_no_reply_identity(store)
    store.upsert_template(
        {
            "id": "template-account-email-verification",
            "key": "account.email_verification",
            "message_class": "account",
            "locale": "en",
            "subject_template": "Confirm your Fluctara account",
            "text_template": "Confirm your account at {verification_url}",
            "html_template": None,
            "required_variables": ["verification_url"],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_email_change_mail_contract(store: SQLiteMailStore) -> None:
    """Seed purpose-specific new-address proof and token-free old-address notice."""
    _ensure_no_reply_identity(store)
    store.upsert_template(
        {
            "id": "template-account-email-change-confirmation",
            "key": "account.email_change_confirmation",
            "message_class": "account",
            "locale": "en",
            "subject_template": "Confirm your new Fluctara email address",
            "text_template": "Confirm your new address at {verification_url}",
            "html_template": None,
            "required_variables": ["verification_url"],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )
    store.upsert_template(
        {
            "id": "template-account-email-change-notice",
            "key": "account.email_change_notice",
            "message_class": "account",
            "locale": "en",
            "subject_template": "Fluctara email change requested",
            "text_template": (
                "A change of your Fluctara account email was requested. "
                "If this was not you, contact {support_email} immediately."
            ),
            "html_template": None,
            "required_variables": ["support_email"],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_billing_checkout_created_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the checkout-created billing sender and template idempotently.

    The notice is contract/accounting billing mail. It intentionally avoids
    checkout URLs, provider tokens, or promotional blocks so the durable outbox
    stores only bounded event metadata and a rendered-body hash.
    """
    _ensure_billing_identity(store)
    store.upsert_template(
        {
            "id": "template-billing-checkout-created",
            "key": "billing.checkout_created",
            "message_class": "billing",
            "locale": "en",
            "subject_template": "Your Fluctara checkout was started",
            "text_template": (
                "A Fluctara {tier} {interval} checkout was started for your account. "
                "If this was not you, contact {billing_email}."
            ),
            "html_template": None,
            "required_variables": ["billing_email", "interval", "tier"],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_billing_subscription_active_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the subscription-active billing sender and template idempotently.

    The notice is contract/accounting billing mail. It confirms local
    subscription activation without embedding invoice links, checkout URLs, or
    provider tokens in durable outbox metadata.
    """
    _ensure_billing_identity(store)
    store.upsert_template(
        {
            "id": "template-billing-subscription-active",
            "key": "billing.subscription_active",
            "message_class": "billing",
            "locale": "en",
            "subject_template": "Your Fluctara subscription is active",
            "text_template": (
                "Your Fluctara {tier} {interval} subscription is active until "
                "{current_period_end}. For billing help, contact {billing_email}."
            ),
            "html_template": None,
            "required_variables": [
                "billing_email",
                "current_period_end",
                "interval",
                "tier",
            ],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_billing_subscription_cancelled_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the subscription-cancelled billing sender and template idempotently.

    The notice is contract/accounting billing mail. It confirms the local
    cancellation event without embedding invoice links, payment-provider URLs,
    or provider tokens in durable outbox metadata.
    """
    _ensure_billing_identity(store)
    store.upsert_template(
        {
            "id": "template-billing-subscription-cancelled",
            "key": "billing.subscription_cancelled",
            "message_class": "billing",
            "locale": "en",
            "subject_template": "Your Fluctara subscription was cancelled",
            "text_template": (
                "Your Fluctara {tier} {interval} subscription was cancelled. "
                "Access remains available until {current_period_end}. "
                "For billing help, contact {billing_email}."
            ),
            "html_template": None,
            "required_variables": [
                "billing_email",
                "current_period_end",
                "interval",
                "tier",
            ],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_billing_subscription_ended_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the subscription-ended billing sender and template idempotently.

    The notice is contract/accounting billing mail sent when paid access has
    actually ended, as distinct from a cancellation that keeps access until the
    period end. It carries no invoice links, provider URLs or tokens.
    """
    _ensure_billing_identity(store)
    store.upsert_template(
        {
            "id": "template-billing-subscription-ended",
            "key": "billing.subscription_ended",
            "message_class": "billing",
            "locale": "en",
            "subject_template": "Your Fluctara subscription has ended",
            "text_template": (
                "Your Fluctara {tier} {interval} subscription ended on {ended_at}. "
                "Paid access is no longer available. "
                "For billing help, contact {billing_email}."
            ),
            "html_template": None,
            "required_variables": [
                "billing_email",
                "ended_at",
                "interval",
                "tier",
            ],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_billing_subscription_resumed_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the subscription-resumed billing sender and template idempotently.

    The notice is contract/accounting billing mail sent when a scheduled
    cancellation is withdrawn, so the last message the customer received does not
    say access is ending. It carries no invoice links, provider URLs or tokens.
    """
    _ensure_billing_identity(store)
    store.upsert_template(
        {
            "id": "template-billing-subscription-resumed",
            "key": "billing.subscription_resumed",
            "message_class": "billing",
            "locale": "en",
            "subject_template": "Your Fluctara subscription will continue",
            "text_template": (
                "The cancellation of your Fluctara {tier} {interval} subscription was "
                "withdrawn. It continues and renews on {current_period_end}. "
                "For billing help, contact {billing_email}."
            ),
            "html_template": None,
            "required_variables": [
                "billing_email",
                "current_period_end",
                "interval",
                "tier",
            ],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_billing_payment_failed_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the payment-failed billing sender and template idempotently.

    The notice is contract/accounting billing mail. It intentionally avoids
    provider payment links, hosted invoice URLs, invoice PDFs, or customer email
    copies from provider payloads so the durable outbox stores only bounded
    failure metadata.
    """
    _ensure_billing_identity(store)
    store.upsert_template(
        {
            "id": "template-billing-payment-failed",
            "key": "billing.payment_failed",
            "message_class": "billing",
            "locale": "en",
            "subject_template": "Your Fluctara payment failed",
            "text_template": (
                "A payment for your Fluctara subscription failed. "
                "For billing help, contact {billing_email}."
            ),
            "html_template": None,
            "required_variables": ["billing_email"],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_billing_invoice_available_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the invoice-available billing sender and template idempotently.

    The notice is contract/accounting billing mail. It intentionally avoids
    hosted invoice URLs, invoice PDFs, provider payment links, or customer email
    copies from provider payloads so durable outbox state remains bounded to the
    reviewed invoice event metadata.
    """
    _ensure_billing_identity(store)
    store.upsert_template(
        {
            "id": "template-billing-invoice-available",
            "key": "billing.invoice_available",
            "message_class": "billing",
            "locale": "en",
            "subject_template": "Your Fluctara invoice is available",
            "text_template": (
                "A Fluctara invoice is available for your account. "
                "For billing help, contact {billing_email}."
            ),
            "html_template": None,
            "required_variables": ["billing_email"],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_security_password_changed_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the required password-changed sender and template idempotently.

    The notice is mandatory security mail. It contains no promotional content
    and exists to alert the account holder after a sensitive credential change.
    """
    _ensure_security_identity(store)
    store.upsert_template(
        {
            "id": "template-security-password-changed",
            "key": "security.password_changed",
            "message_class": "security",
            "locale": "en",
            "subject_template": "Your Fluctara password was changed",
            "text_template": (
                "Your Fluctara password was changed. "
                "If this was not you, contact {support_email} immediately."
            ),
            "html_template": None,
            "required_variables": ["support_email"],
            "legal_basis": "account_security",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_security_mfa_mail_contracts(store: SQLiteMailStore) -> None:
    """Seed required MFA-change sender and templates idempotently.

    MFA enable/disable notices are mandatory security mail. They contain no
    promotional content and give the account holder a support contact for
    unauthorized second-factor changes.
    """
    _ensure_security_identity(store)
    store.upsert_template(
        {
            "id": "template-security-mfa-enabled",
            "key": "security.mfa_enabled",
            "message_class": "security",
            "locale": "en",
            "subject_template": "Multi-factor authentication was enabled",
            "text_template": (
                "Multi-factor authentication was enabled for your Fluctara account. "
                "If this was not you, contact {support_email} immediately."
            ),
            "html_template": None,
            "required_variables": ["support_email"],
            "legal_basis": "account_security",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )
    store.upsert_template(
        {
            "id": "template-security-mfa-disabled",
            "key": "security.mfa_disabled",
            "message_class": "security",
            "locale": "en",
            "subject_template": "Multi-factor authentication was disabled",
            "text_template": (
                "Multi-factor authentication was disabled for your Fluctara account. "
                "If this was not you, contact {support_email} immediately."
            ),
            "html_template": None,
            "required_variables": ["support_email"],
            "legal_basis": "account_security",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )
    store.upsert_template(
        {
            "id": "template-security-mfa-recovery-codes-regenerated",
            "key": "security.mfa_recovery_codes_regenerated",
            "message_class": "security",
            "locale": "en",
            "subject_template": "Multi-factor authentication recovery codes were regenerated",
            "text_template": (
                "New multi-factor authentication recovery codes were generated for your "
                "Fluctara account, replacing any previous codes. "
                "If this was not you, contact {support_email} immediately."
            ),
            "html_template": None,
            "required_variables": ["support_email"],
            "legal_basis": "account_security",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_security_passkey_removed_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the mandatory security sender and template for passkey removal alerts."""
    _ensure_security_identity(store)
    store.upsert_template(
        {
            "id": "template-security-passkey-removed",
            "key": "security.passkey_removed",
            "message_class": "security",
            "locale": "en",
            "subject_template": "A passkey was removed from your Fluctara account",
            "text_template": (
                "A passkey was removed from your Fluctara account. "
                "If this was not you, contact {support_email} immediately."
            ),
            "html_template": None,
            "required_variables": ["support_email"],
            "legal_basis": "account_security",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_security_login_alert_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the required successful-login alert sender and template.

    Login alerts are mandatory security mail. They deliberately avoid embedding
    IP addresses, user agents, device fingerprints, or location claims until a
    reviewed privacy/risk policy defines those fields.
    """
    _ensure_security_identity(store)
    store.upsert_template(
        {
            "id": "template-security-login-alert",
            "key": "security.login_alert",
            "message_class": "security",
            "locale": "en",
            "subject_template": "New Fluctara sign-in",
            "text_template": (
                "Your Fluctara account was signed in. "
                "If this was not you, contact {support_email} immediately."
            ),
            "html_template": None,
            "required_variables": ["support_email"],
            "legal_basis": "account_security",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_account_recovery_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the required password-reset sender and template idempotently.

    Password reset is transactional account mail. The template is intentionally
    sparse, carries only the single reset URL variable, and remains policy-gated
    by the durable outbox before any transport can deliver it.
    """
    _ensure_no_reply_identity(store)
    store.upsert_template(
        {
            "id": "template-account-password-reset",
            "key": "account.password_reset",
            "message_class": "account",
            "locale": "en",
            "subject_template": "Reset your Fluctara password",
            "text_template": (
                "Reset your Fluctara password at {reset_url}. "
                "If you did not request this, ignore this message."
            ),
            "html_template": None,
            "required_variables": ["reset_url"],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_purchase_access_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the required passwordless purchase-access message idempotently."""
    _ensure_no_reply_identity(store)
    store.upsert_template(
        {
            "id": "template-purchase-passwordless-access",
            "key": "purchase.passwordless_access",
            "message_class": "product_notice",
            "locale": "en",
            "subject_template": "Access your Fluctara purchase",
            "text_template": (
                "Open your private Fluctara purchase vault at {access_url}. "
                "The link is time-limited; request a new link if it expires.\n\n"
                "Your contract: you asked for delivery immediately after payment and "
                "confirmed that your right to withdraw within fourteen days ends when you "
                "download a file. Until then you can withdraw at {withdrawal_url}. "
                "You bought under the terms of sale of {terms_version}: "
                "https://fluctara.com/terms-of-sale/. "
                "Questions: {support_email}"
            ),
            "html_template": None,
            "required_variables": [
                "access_url",
                "withdrawal_url",
                "terms_version",
                "support_email",
            ],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 2,
        }
    )


def ensure_withdrawal_mail_contracts(store: SQLiteMailStore) -> None:
    """Seed the confirmation of a withdrawal and the notice to the support address."""
    _ensure_no_reply_identity(store)
    statement = (
        "Statement number: {statement_id}\n"
        "Received: {received_at}\n"
        "Name: {name}\n"
        "Contract: {contract}\n"
        "Address for this confirmation: {email}\n"
    )
    facts = ["statement_id", "received_at", "name", "contract", "email"]
    store.upsert_template(
        {
            "id": "template-purchase-withdrawal-receipt",
            "key": "purchase.withdrawal_receipt",
            "message_class": "product_notice",
            "locale": "en",
            "subject_template": "We received your withdrawal {statement_id}",
            "text_template": (
                "This confirms that your withdrawal from a contract reached us.\n\n"
                + statement
                + "\nWe check it and write to you about the result. If the withdrawal is valid, "
                "you get your money back within fourteen days of the time above, by the means "
                "of payment you used. Keep this message. Questions: {support_email}"
            ),
            "html_template": None,
            "required_variables": [*facts, "support_email"],
            "legal_basis": "legal_obligation",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )
    store.upsert_template(
        {
            "id": "template-purchase-withdrawal-notice",
            "key": "purchase.withdrawal_notice",
            "message_class": "operational",
            "locale": "en",
            "subject_template": "Withdrawal {statement_id} to decide within fourteen days",
            "text_template": (
                "A consumer withdrew from a contract. Check the right to withdraw, refund a "
                "valid one at Polar within fourteen days of the time below, and answer the "
                "consumer. {confirmation}\n\n" + statement + "\nStored purchases of this address:\n"
                "{purchases}\n\nDownloads are recorded since version 0.5.0. Look up older "
                "purchases, purchases made in an account, and memberships at Polar."
            ),
            "html_template": None,
            "required_variables": [*facts, "confirmation", "purchases"],
            "legal_basis": "legal_obligation",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_passkey_recovery_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the verified-email passkey recovery sender and template idempotently.

    Passkey recovery is transactional account mail carrying only a single-use
    recovery link to enrol a replacement passkey.
    """
    _ensure_no_reply_identity(store)
    store.upsert_template(
        {
            "id": "template-account-passkey-recovery",
            "key": "account.passkey_recovery",
            "message_class": "account",
            "locale": "en",
            "subject_template": "Recover your Fluctara passkey",
            "text_template": (
                "Enrol a replacement Fluctara passkey at {recovery_url}. "
                "If you did not request this, ignore this message."
            ),
            "html_template": None,
            "required_variables": ["recovery_url"],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )


def ensure_security_passkey_recovered_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the mandatory security alert sent after passkey recovery completes."""
    _ensure_security_identity(store)
    store.upsert_template(
        {
            "id": "template-security-passkey-recovered",
            "key": "security.passkey_recovered",
            "message_class": "security",
            "locale": "en",
            "subject_template": "A replacement Fluctara passkey was added",
            "text_template": (
                "A replacement passkey was registered for your Fluctara account "
                "and earlier sessions were signed out. "
                "If this was not you, contact {support_email} immediately."
            ),
            "html_template": None,
            "required_variables": ["support_email"],
            "legal_basis": "account_security",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )
