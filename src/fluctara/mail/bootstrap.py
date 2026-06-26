# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail bootstrap
"""Reviewed default mail identities and templates for account verification."""

from __future__ import annotations

import os

from fluctara.mail.sqlite_store import SQLiteMailStore


def ensure_account_verification_mail_contract(store: SQLiteMailStore) -> None:
    """Seed the required account-verification sender and template idempotently.

    The seeded template is transactional account mail, approved by code review,
    and intentionally contains no marketing variables or promotional blocks.
    Deployment can override sender addresses through environment variables while
    preserving the same policy-gated outbox contract.
    """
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
