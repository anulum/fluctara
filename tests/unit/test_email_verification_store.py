# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Email Verification Store
"""Real SQLite tests for hash-only email verification token storage."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fluctara.platform.email_verification_store import EmailVerificationStore


def test_token_creation_stores_hash_only_and_audit_event(tmp_path: Path) -> None:
    db_path = tmp_path / "auth.db"
    store = EmailVerificationStore(db_path=db_path)

    issued = store.issue(
        user_id="user-1",
        email="User@Example.Test",
        purpose="registration",
        requested_ip_hash="ip-hash",
        user_agent_hash="ua-hash",
    )

    assert len(issued.raw_token) >= 43
    with closing(sqlite3.connect(db_path)) as conn, conn:
        row = conn.execute(
            """
            SELECT user_id, email, purpose, token_hash, requested_ip_hash, user_agent_hash
            FROM email_verification_tokens
            WHERE id = ?
            """,
            (issued.id,),
        ).fetchone()
        events = conn.execute(
            "SELECT event_type FROM email_verification_events WHERE token_id = ?",
            (issued.id,),
        ).fetchall()

    assert row == (
        "user-1",
        "user@example.test",
        "registration",
        issued.token_hash,
        "ip-hash",
        "ua-hash",
    )
    assert issued.raw_token not in issued.token_hash
    assert issued.raw_token not in str(row)
    assert [event[0] for event in events] == ["issued"]
    store.close()


def test_consume_token_is_single_use_and_invalidates_siblings(tmp_path: Path) -> None:
    store = EmailVerificationStore(db_path=tmp_path / "auth.db")
    first = store.issue(user_id="user-1", email="user@example.test", purpose="registration")
    second = store.issue(user_id="user-1", email="USER@example.test", purpose="registration")

    consumed = store.consume(
        raw_token=first.raw_token,
        user_id="user-1",
        email="user@example.test",
        purpose="registration",
    )

    assert consumed is not None
    assert consumed.id == first.id
    assert (
        store.consume(
            raw_token=first.raw_token,
            user_id="user-1",
            email="user@example.test",
            purpose="registration",
        )
        is None
    )
    assert (
        store.consume(
            raw_token=second.raw_token,
            user_id="user-1",
            email="user@example.test",
            purpose="registration",
        )
        is None
    )
    events = store.list_events(first.id)
    assert [event["event_type"] for event in events] == ["issued", "consumed"]
    assert store.list_events(second.id)[-1]["event_type"] == "invalidated"
    store.close()


def test_wrong_context_and_expired_tokens_do_not_consume(tmp_path: Path) -> None:
    store = EmailVerificationStore(db_path=tmp_path / "auth.db")
    issued = store.issue(user_id="user-1", email="user@example.test", purpose="registration")
    expired = store.issue(
        user_id="user-2",
        email="expired@example.test",
        purpose="registration",
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )

    assert (
        store.consume(
            raw_token=issued.raw_token,
            user_id="user-1",
            email="other@example.test",
            purpose="registration",
        )
        is None
    )
    assert (
        store.consume(
            raw_token=issued.raw_token,
            user_id="user-1",
            email="user@example.test",
            purpose="password_reset",
        )
        is None
    )
    assert (
        store.consume(
            raw_token=expired.raw_token,
            user_id="user-2",
            email="expired@example.test",
            purpose="registration",
        )
        is None
    )
    assert store.list_events(issued.id)[-1]["event_type"] == "context_mismatch"
    assert store.list_events(expired.id)[-1]["event_type"] == "expired"
    store.close()


def test_unknown_token_and_wrong_user_do_not_consume(tmp_path: Path) -> None:
    store = EmailVerificationStore(db_path=tmp_path / "auth.db")
    issued = store.issue(user_id="user-1", email="user@example.test", purpose="registration")

    assert (
        store.consume(
            raw_token="unknown-token",
            user_id="user-1",
            email="user@example.test",
            purpose="registration",
        )
        is None
    )
    assert (
        store.consume(
            raw_token=issued.raw_token,
            user_id="user-2",
            email="user@example.test",
            purpose="registration",
        )
        is None
    )
    assert store.list_events(issued.id)[-1]["event_type"] == "context_mismatch"
    store.close()


def test_in_memory_store_and_naive_expiry_are_supported() -> None:
    store = EmailVerificationStore()
    expires_at = datetime.now() + timedelta(seconds=30)
    issued = store.issue(
        user_id="user-1",
        email="user@example.test",
        purpose="registration",
        expires_at=expires_at,
    )

    consumed = store.consume(
        raw_token=issued.raw_token,
        user_id="user-1",
        email="user@example.test",
        purpose="registration",
    )

    assert consumed is not None
    assert consumed.id == issued.id
    store.close()


def test_recent_issue_and_issue_count_support_resend_throttling(tmp_path: Path) -> None:
    store = EmailVerificationStore(db_path=tmp_path / "auth.db")
    issued = store.issue(user_id="user-1", email="USER@example.test", purpose="registration")
    since_before = datetime.fromisoformat(issued.created_at) - timedelta(seconds=1)
    since_after = datetime.fromisoformat(issued.created_at) + timedelta(seconds=1)

    assert (
        store.has_recent_issue(
            user_id="user-1",
            email="user@example.test",
            purpose="registration",
            since=since_before,
        )
        is True
    )
    assert (
        store.has_recent_issue(
            user_id="user-1",
            email="user@example.test",
            purpose="registration",
            since=since_after,
        )
        is False
    )
    assert (
        store.issue_count_since(
            user_id="user-1",
            email="user@example.test",
            purpose="registration",
            since=since_before,
        )
        == 1
    )
    store.close()


def test_file_backed_store_creates_parent_and_exposes_schema_version(tmp_path: Path) -> None:
    db_path = tmp_path / "missing" / "auth.db"
    store = EmailVerificationStore(db_path=db_path)

    with closing(sqlite3.connect(db_path)) as conn, conn:
        tables = {
            str(row[0])
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        version = conn.execute(
            "SELECT version FROM schema_version WHERE component = 'email_verification'"
        ).fetchone()

    assert {"email_verification_tokens", "email_verification_events"} <= tables
    assert version == (1,)
    store.close()


def test_file_backed_close_without_open_connection_is_safe(tmp_path: Path) -> None:
    store = EmailVerificationStore(db_path=tmp_path / "auth.db")
    store.close()
    store.close()
