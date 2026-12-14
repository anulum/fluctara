# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authentication audit store tests
"""Persistent integrity, privacy, query, and client-correlation contracts."""

from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.platform.auth_audit_store import (
    AuthAuditConfigurationError,
    AuthAuditEvent,
    AuthAuditStore,
    derive_auth_audit_key,
)

_KEY = derive_auth_audit_key("stable-test-auth-secret")


def _store(path: Path) -> AuthAuditStore:
    return AuthAuditStore(path, _KEY)


def test_file_store_persists_only_pseudonymous_context_and_verifies_chain(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "security" / "auth.db"
    store = _store(db_path)

    written = store.append(
        "login_failed",
        "failure",
        subject="Person@Example.Test",
        source_ip="203.0.113.41",
        user_agent="AuditBrowser/1.0",
        request_id="request-1",
        metadata={"reason": "invalid_credentials"},
    )

    reopened = _store(db_path)
    event = reopened.list_events(limit=1)[0]
    assert event == written
    assert event.to_dict()["event_id"] == written.event_id
    assert event.subject_hash is not None
    assert event.client_hash is not None
    assert event.subject_hash != "person@example.test"
    assert event.client_hash != "203.0.113.41"
    assert reopened.verify_integrity().valid is True
    raw_database = db_path.read_bytes()
    for raw_value in (
        b"Person@Example.Test",
        b"person@example.test",
        b"203.0.113.41",
        b"AuditBrowser/1.0",
        b"stable-test-auth-secret",
    ):
        assert raw_value not in raw_database


def test_in_memory_store_uses_the_same_append_query_and_integrity_contract() -> None:
    store = AuthAuditStore(":memory:", _KEY)

    written = store.append("login_failed", "failure", subject="memory@example.test")

    assert store.list_events(limit=1) == [written]
    assert store.verify_integrity().verified_events == 1


def test_empty_store_has_a_valid_chain_without_a_checkpoint_head(tmp_path: Path) -> None:
    integrity = _store(tmp_path / "auth.db").verify_integrity()

    assert integrity.valid is True
    assert integrity.verified_events == 0
    assert integrity.head_sequence is None
    assert integrity.head_event_mac is None


def test_mutating_a_persisted_event_is_detected_at_the_exact_sequence(tmp_path: Path) -> None:
    db_path = tmp_path / "auth.db"
    store = _store(db_path)
    store.append("login_failed", "failure", subject="one@example.test")
    second = store.append("password_reset_requested", "accepted", subject="one@example.test")
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            "UPDATE auth_audit_events SET outcome = 'success' WHERE sequence = ?",
            (second.sequence,),
        )
        conn.commit()

    integrity = store.verify_integrity()

    assert integrity.valid is False
    assert integrity.verified_events == 1
    assert integrity.first_invalid_sequence == second.sequence
    assert integrity.head_sequence == 1
    assert integrity.head_event_mac is not None


def test_deleting_an_event_breaks_the_next_chain_link(tmp_path: Path) -> None:
    db_path = tmp_path / "auth.db"
    store = _store(db_path)
    first = store.append("login_failed", "failure")
    second = store.append("login_failed", "locked")
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("DELETE FROM auth_audit_events WHERE sequence = ?", (first.sequence,))
        conn.commit()

    integrity = store.verify_integrity()

    assert integrity.valid is False
    assert integrity.first_invalid_sequence == second.sequence


def test_negative_sequence_renumbering_is_detected(tmp_path: Path) -> None:
    db_path = tmp_path / "auth.db"
    store = _store(db_path)
    store.append("login_failed", "failure")
    store.append("login_failed", "locked")
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("UPDATE auth_audit_events SET sequence = sequence - 3")
        conn.commit()

    integrity = store.verify_integrity()

    assert integrity.valid is False
    assert integrity.verified_events == 0
    assert integrity.first_invalid_sequence == -2


def test_sequence_gap_is_detected_and_blocks_further_appends(tmp_path: Path) -> None:
    db_path = tmp_path / "auth.db"
    store = _store(db_path)
    store.append("login_failed", "failure")
    store.append("login_failed", "locked")
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("UPDATE auth_audit_events SET sequence = 4 WHERE sequence = 2")
        conn.commit()

    integrity = store.verify_integrity()

    assert integrity.valid is False
    assert integrity.verified_events == 1
    assert integrity.first_invalid_sequence == 4
    with pytest.raises(RuntimeError, match="positive and contiguous"):
        store.append("login_failed", "failure")


def test_positive_sequence_shift_is_detected(tmp_path: Path) -> None:
    db_path = tmp_path / "auth.db"
    store = _store(db_path)
    store.append("login_failed", "failure")
    store.append("login_failed", "locked")
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("UPDATE auth_audit_events SET sequence = sequence + 10")
        conn.commit()

    integrity = store.verify_integrity()

    assert integrity.valid is False
    assert integrity.verified_events == 0
    assert integrity.first_invalid_sequence == 11


def test_login_record_atomically_marks_only_first_seen_clients(tmp_path: Path) -> None:
    store = _store(tmp_path / "auth.db")

    def record_login_success(user_agent: str) -> tuple[AuthAuditEvent, ...]:
        return store.record_login_success(
            user_id="user-1",
            subject="user@example.test",
            source_ip="192.0.2.4",
            user_agent=user_agent,
            request_id="request-login",
            mfa_satisfied=False,
        )

    first = record_login_success("Browser/A")
    repeat = record_login_success("Browser/A")
    changed = record_login_success("Browser/B")

    assert [event.event_type for event in first] == [
        "new_client_fingerprint",
        "login_succeeded",
    ]
    assert first[-1].metadata == {"first_seen_client": True, "mfa_satisfied": False}
    assert [event.event_type for event in repeat] == ["login_succeeded"]
    assert repeat[0].metadata["first_seen_client"] is False
    assert [event.event_type for event in changed] == [
        "new_client_fingerprint",
        "login_succeeded",
    ]
    assert store.verify_integrity().verified_events == 5


def test_login_without_source_context_does_not_claim_a_new_client(tmp_path: Path) -> None:
    store = _store(tmp_path / "auth.db")

    events = store.record_login_success(
        user_id="user-1",
        subject="user@example.test",
        source_ip=None,
        user_agent=None,
        request_id=None,
        mfa_satisfied=True,
    )

    assert len(events) == 1
    assert events[0].event_type == "login_succeeded"
    assert events[0].client_hash is None
    assert events[0].metadata == {"first_seen_client": False, "mfa_satisfied": True}


def test_failed_atomic_login_record_rolls_back_new_client_event(tmp_path: Path) -> None:
    db_path = tmp_path / "auth.db"
    store = _store(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            CREATE TRIGGER reject_login_audit
            BEFORE INSERT ON auth_audit_events
            WHEN NEW.event_type = 'login_succeeded'
            BEGIN
                SELECT RAISE(ABORT, 'forced login audit failure');
            END
            """
        )
        conn.commit()

    with pytest.raises(sqlite3.IntegrityError, match="forced login audit failure"):
        store.record_login_success(
            user_id="user-1",
            subject="user@example.test",
            source_ip="192.0.2.1",
            user_agent="Browser/A",
            request_id="request-1",
            mfa_satisfied=False,
        )

    assert store.list_events(limit=10) == []


def test_query_filters_and_cursor_pagination_are_stable(tmp_path: Path) -> None:
    store = _store(tmp_path / "auth.db")
    first = store.append("login_failed", "failure", user_id="user-1")
    second = store.append("mfa_enabled", "success", user_id="user-1")
    third = store.append("login_failed", "failure", user_id="user-2")

    assert [event.sequence for event in store.list_events(limit=2)] == [
        third.sequence,
        second.sequence,
    ]
    assert [
        event.sequence
        for event in store.list_events(user_id="user-1", before_sequence=second.sequence, limit=10)
    ] == [first.sequence]
    assert [event.sequence for event in store.list_events(event_type="login_failed", limit=10)] == [
        third.sequence,
        first.sequence,
    ]


def test_key_rotation_can_verify_history_when_previous_key_is_supplied(tmp_path: Path) -> None:
    db_path = tmp_path / "auth.db"
    old_key = derive_auth_audit_key("old-auth-secret")
    old_store = AuthAuditStore(db_path, old_key)
    old_event = old_store.append("login_failed", "failure")
    new_key = derive_auth_audit_key("new-auth-secret")

    without_history = AuthAuditStore(db_path, new_key)
    assert without_history.verify_integrity().first_invalid_sequence == old_event.sequence

    with_history = AuthAuditStore(
        db_path,
        new_key,
        verification_keys={old_event.integrity_key_id: old_key},
    )
    with_history.append("password_reset_requested", "accepted")
    assert with_history.verify_integrity().valid is True


def test_concurrent_file_appends_remain_complete_and_chain_valid(tmp_path: Path) -> None:
    store = _store(tmp_path / "auth.db")

    def append(index: int) -> None:
        store.append(
            "login_failed",
            "failure",
            subject=f"user-{index}@example.test",
            metadata={"attempt": index},
        )

    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(append, range(20)))

    assert len(store.list_events(limit=200)) == 20
    assert store.verify_integrity().verified_events == 20


@pytest.mark.parametrize(
    ("event_type", "outcome"),
    (("Bad Event", "success"), ("login_failed", "unknown")),
)
def test_event_names_and_outcomes_are_bounded(
    tmp_path: Path,
    event_type: str,
    outcome: str,
) -> None:
    with pytest.raises(ValueError):
        _store(tmp_path / "auth.db").append(event_type, outcome)


def test_secret_bearing_or_unbounded_metadata_is_rejected(tmp_path: Path) -> None:
    store = _store(tmp_path / "auth.db")
    with pytest.raises(ValueError, match="secret-bearing"):
        store.append("login_failed", "failure", metadata={"access_token": "never-store"})
    with pytest.raises(ValueError, match="too long"):
        store.append("login_failed", "failure", metadata={"reason": "x" * 257})
    with pytest.raises(ValueError, match="at most"):
        store.append(
            "login_failed",
            "failure",
            metadata={f"field_{index}": index for index in range(17)},
        )
    with pytest.raises(ValueError, match="metadata key"):
        store.append("login_failed", "failure", metadata={"Invalid-Key": "value"})
    with pytest.raises(TypeError, match="strings, integers, or booleans"):
        # Metadata parsed from a request is untyped until the store checks it.
        store.append("login_failed", "failure", metadata=json.loads('{"reason": 1.5}'))


@pytest.mark.parametrize("metadata_json", ("[]", '{"nested":[]}'))
def test_query_rejects_corrupted_metadata_shapes(
    tmp_path: Path,
    metadata_json: str,
) -> None:
    db_path = tmp_path / "auth.db"
    store = _store(db_path)
    event = store.append("login_failed", "failure")
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            "UPDATE auth_audit_events SET metadata_json = ? WHERE sequence = ?",
            (metadata_json, event.sequence),
        )
        conn.commit()

    with pytest.raises(ValueError, match="metadata"):
        store.list_events(limit=1)


def test_query_bounds_and_identifier_bounds_fail_closed(tmp_path: Path) -> None:
    store = _store(tmp_path / "auth.db")
    with pytest.raises(ValueError, match="between 1 and 200"):
        store.list_events(limit=0)
    with pytest.raises(ValueError, match="before_sequence"):
        store.list_events(before_sequence=0)
    with pytest.raises(ValueError, match="event type"):
        store.list_events(event_type="INVALID")
    with pytest.raises(ValueError, match="user_id"):
        store.append("login_failed", "failure", user_id="")
    with pytest.raises(ValueError, match="request_id"):
        store.append("login_failed", "failure", request_id="x" * 129)
    with pytest.raises(ValueError, match="subject"):
        store.subject_fingerprint(" ")


def test_integrity_key_configuration_rejects_empty_or_short_keys(tmp_path: Path) -> None:
    with pytest.raises(AuthAuditConfigurationError, match="non-empty"):
        derive_auth_audit_key("")
    with pytest.raises(AuthAuditConfigurationError, match="at least 32 bytes"):
        AuthAuditStore(tmp_path / "auth.db", b"short")
    with pytest.raises(AuthAuditConfigurationError, match="verification keys"):
        AuthAuditStore(tmp_path / "auth.db", _KEY, verification_keys={"old": b"short"})
