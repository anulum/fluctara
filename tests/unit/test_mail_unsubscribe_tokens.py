# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test mail unsubscribe tokens
"""Tests for hash-only public optional-mail unsubscribe tokens."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fluctara.mail.preferences import MailPreferenceService, MailPreferenceUpdate
from fluctara.mail.schema import MAIL_SCHEMA_VERSION
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.mail.unsubscribe import MailUnsubscribeLinkService


def test_unsubscribe_token_creation_stores_hash_only_and_audit_event(
    tmp_path: Path,
) -> None:
    """Mail unsubscribe tokens persist only hashes and non-secret context."""
    db_path = tmp_path / "mail.db"
    store = SQLiteMailStore(str(db_path))

    issued = store.issue_unsubscribe_token(
        user_id="user-1",
        email="User@Example.Test",
        purpose="marketing",
    )

    assert len(issued.raw_token) >= 43
    with closing(sqlite3.connect(db_path)) as conn, conn:
        row = conn.execute(
            """
            SELECT user_id, email, purpose, token_hash, lookup_hash
            FROM mail_unsubscribe_tokens
            WHERE id = ?
            """,
            (issued.id,),
        ).fetchone()
        events = conn.execute(
            "SELECT event_type FROM mail_unsubscribe_events WHERE token_id = ?",
            (issued.id,),
        ).fetchall()
        version = conn.execute(
            "SELECT version FROM schema_version WHERE component = 'mail'"
        ).fetchone()

    assert row == (
        "user-1",
        "user@example.test",
        "marketing",
        issued.token_hash,
        issued.lookup_hash,
    )
    assert issued.raw_token not in issued.token_hash
    assert issued.raw_token not in issued.lookup_hash
    assert issued.raw_token not in str(row)
    assert [event[0] for event in events] == ["issued"]
    assert version == (MAIL_SCHEMA_VERSION,)
    store.close()


def test_public_unsubscribe_link_is_single_use_and_suppresses_optional_mail(
    tmp_path: Path,
) -> None:
    """Consuming a public token withdraws consent through the real mail store."""
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    preferences = MailPreferenceService(store)
    preferences.update_preferences(
        user_id="user-1",
        email="User@Example.Test",
        update=MailPreferenceUpdate(marketing_enabled=True),
    )
    issued = MailUnsubscribeLinkService(store).issue_token(
        user_id="user-1",
        email="User@Example.Test",
        purpose="marketing",
    )

    result = MailUnsubscribeLinkService(store).consume_token(issued.raw_token)

    assert result is not None
    assert result.purpose == "marketing"
    assert result.preferences["marketing_enabled"] is False
    assert result.preferences["consents"]["marketing"] is False
    assert store.is_suppressed(email="user@example.test", scope="marketing")
    assert MailUnsubscribeLinkService(store).consume_token(issued.raw_token) is None
    assert store.list_unsubscribe_token_events(issued.id)[-1]["event_type"] == "consumed"
    store.close()


def test_unsubscribe_token_expiry_unknown_and_sibling_invalidation(
    tmp_path: Path,
) -> None:
    """Expired and unknown tokens fail, while consuming one token invalidates siblings."""
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    first = store.issue_unsubscribe_token(
        user_id="user-1",
        email="user@example.test",
        purpose="digest",
    )
    sibling = store.issue_unsubscribe_token(
        user_id="user-1",
        email="USER@example.test",
        purpose="digest",
    )
    expired = store.issue_unsubscribe_token(
        user_id="user-2",
        email="expired@example.test",
        purpose="research",
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )

    assert store.consume_unsubscribe_token("unknown-token") is None
    assert store.consume_unsubscribe_token(expired.raw_token) is None
    assert store.consume_unsubscribe_token(first.raw_token) is not None
    assert store.consume_unsubscribe_token(sibling.raw_token) is None
    assert store.list_unsubscribe_token_events(expired.id)[-1]["event_type"] == "expired"
    assert store.list_unsubscribe_token_events(sibling.id)[-1]["event_type"] == "invalidated"
    store.close()


def test_unsubscribe_token_tamper_and_naive_expiry_paths_are_safe(
    tmp_path: Path,
) -> None:
    """Tampered token rows fail closed and naive expiry datetimes are normalized."""
    db_path = tmp_path / "mail.db"
    store = SQLiteMailStore(str(db_path))
    naive = store.issue_unsubscribe_token(
        user_id="user-1",
        email="naive@example.test",
        purpose="research",
        expires_at=datetime.now() + timedelta(seconds=30),
    )
    tampered = store.issue_unsubscribe_token(
        user_id="user-2",
        email="tampered@example.test",
        purpose="marketing",
    )
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            "UPDATE mail_unsubscribe_tokens SET token_hash = ? WHERE id = ?",
            ("tampered-hash", tampered.id),
        )
        conn.commit()

    assert store.consume_unsubscribe_token(naive.raw_token) is not None
    assert store.consume_unsubscribe_token(tampered.raw_token) is None
    assert store.list_unsubscribe_token_events(tampered.id)[-1]["event_type"] == (
        "context_mismatch"
    )
    store.close()
