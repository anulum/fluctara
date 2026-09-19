# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sent outbox records for mail tests
"""Record outbound mail through the real outbox so bounce tests start from mail that was sent."""

from __future__ import annotations

from fluctara.mail.sqlite_store import SQLiteMailStore


def record_sent_mail(store: SQLiteMailStore, email: str, *, key: str) -> None:
    """Queue one account message to ``email`` in ``store`` and mark it sent."""
    store.enqueue_message(
        {
            "id": f"outbox-{key}",
            "user_id": None,
            "to_email": email,
            "sender_role": "no-reply",
            "from_email": "no-reply@fluctara.com",
            "reply_to_email": "support@fluctara.com",
            "template_key": "account.notice",
            "template_version": 1,
            "class": "account",
            "locale": "en",
            "subject": "Notice",
            "body_hash": "hash",
            "metadata": {},
            "idempotency_key": key,
        }
    )
    store.mark_sent(f"outbox-{key}", f"<{key}@fluctara.com>", "sent")
