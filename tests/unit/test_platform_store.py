# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Platform Store
"""Tests for the SQLite-backed user store.

Covers the salted PBKDF2 password hash round-trip and the legacy unsalted
SHA-256 verification path, user creation, lookup by id and email, preference
update with the not-found return, password verification across correct,
wrong and unknown-email cases, deletion, listing, the duplicate-email
ValueError, the file-backed store with its per-thread connection and close,
and a lookup timing budget.
"""

from __future__ import annotations

import hashlib
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.platform.store import UserStore, _verify_hash, hash_password
from tests.sqlite_connection_observer import assert_connections_closed, observe_connections
from tests.unit._perf_budget import perf_budget


class TestPasswordHashing:
    def test_pbkdf2_round_trip(self) -> None:
        stored = hash_password("secret")
        assert ":" in stored
        assert _verify_hash("secret", stored) is True
        assert _verify_hash("wrong", stored) is False

    def test_unsalted_hash_is_rejected(self) -> None:
        # A stored value without the "salt:dk" separator must NOT verify against a
        # weak unsalted SHA-256 — even when the password "matches" that digest.
        stored = hashlib.sha256(b"secret").hexdigest()
        assert _verify_hash("secret", stored) is False
        assert _verify_hash("wrong", stored) is False

    def test_malformed_salt_is_rejected(self) -> None:
        # A non-hex salt does not raise; it is simply rejected.
        assert _verify_hash("secret", "nothex:deadbeef") is False


class TestUserStore:
    def test_create_and_lookup(self) -> None:
        store = UserStore()
        u = store.create_user("a@b.com", "Alice", "pass")
        loaded = store.get_user(u.id)
        by_email = store.get_by_email("a@b.com")

        assert loaded is not None
        assert by_email is not None
        assert u.email == "a@b.com"
        assert u.email_verified_at is not None
        assert loaded.display_name == "Alice"
        assert by_email.id == u.id
        assert len(store.list_users()) == 1

    def test_create_unverified_user_and_mark_verified(self) -> None:
        store = UserStore()
        user = store.create_user("pending@b.com", "Pending", "pass", email_verified=False)

        assert user.email_verified_at is None
        assert store.is_email_verified(user.id) is False

        verified = store.mark_email_verified(user.id, "2026-06-27T00:00:00+00:00")

        assert verified is not None
        assert verified.email_verified_at == "2026-06-27T00:00:00+00:00"
        assert store.is_email_verified(user.id) is True
        assert store.mark_email_verified("missing") is None

    def test_verify_password(self) -> None:
        store = UserStore()
        store.create_user("a@b.com", "Alice", "pass")
        assert store.verify_password("a@b.com", "pass") is not None
        assert store.verify_password("a@b.com", "wrong") is None
        assert store.verify_password("none@b.com", "x") is None

    def test_update_preferences(self) -> None:
        store = UserStore()
        u = store.create_user("a@b.com", "Alice", "pass")
        updated = store.update_preferences(u.id, {"theme": "dark"})
        assert updated is not None
        assert updated.preferences == {"theme": "dark"}
        assert store.update_preferences("bad", {}) is None

    def test_delete_user(self) -> None:
        store = UserStore()
        u = store.create_user("a@b.com", "Alice", "pass")
        assert store.delete_user(u.id) is True
        assert store.delete_user(u.id) is False
        assert store.get_user(u.id) is None

    def test_duplicate_email_raises(self) -> None:
        store = UserStore()
        store.create_user("a@b.com", "Alice", "pass")
        with pytest.raises(ValueError, match="Email already exists"):
            store.create_user("a@b.com", "Bob", "pass")

    def test_not_found_lookups(self) -> None:
        store = UserStore()
        assert store.get_user("bad") is None
        assert store.get_by_email("bad@b.com") is None

    def test_in_memory_session_reads_are_safe_across_request_threads(self) -> None:
        """Concurrent requests read the same in-memory account without sharing a cursor."""
        store = UserStore()
        user = store.create_user("threaded@b.com", "Threaded", "pass")

        def read_epoch(_: int) -> tuple[int, tuple[str, int] | None]:
            return store.session_epoch(user.id), store.session_identity_snapshot(user.id)

        with ThreadPoolExecutor(max_workers=8) as pool:
            snapshots = list(pool.map(read_epoch, range(200)))
        assert snapshots == [(0, (user.email, 0))] * 200


class TestFileBackedStore:
    def test_file_store_lifecycle(self, tmp_path: Path) -> None:
        store = UserStore(db_path=tmp_path / "users.db")
        u = store.create_user("a@b.com", "Alice", "pass")
        by_email = store.get_by_email("a@b.com")

        assert by_email is not None
        assert store.get_user(u.id) is not None
        assert by_email.id == u.id
        store.close()
        store.close()

    def test_close_in_memory_store_does_not_raise(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Public close releases both actual request-thread and in-memory keeper connections."""
        with observe_connections(monkeypatch) as connections:
            store = UserStore()
            store.create_user("a@b.com", "Alice", "pass")
            assert len(connections) == 2
            for connection in connections:
                assert connection.execute("SELECT 1").fetchone()[0] == 1
            store.close()
            assert_connections_closed(connections)
            store.close()
            assert_connections_closed(connections)

    def test_legacy_users_are_backfilled_as_verified(self, tmp_path: Path) -> None:
        db_path = tmp_path / "legacy-auth.db"
        created_at = "2026-06-20T10:00:00+00:00"
        password_hash = hash_password("pass")
        with closing(sqlite3.connect(db_path)) as conn, conn:
            conn.execute(
                """
                CREATE TABLE users (
                    id TEXT PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    preferences_json TEXT DEFAULT '{}'
                )
                """
            )
            conn.execute(
                """
                INSERT INTO users (
                    id, email, display_name, password_hash, created_at, preferences_json
                )
                VALUES (?, ?, ?, ?, ?, '{}')
                """,
                ("legacy-user", "legacy@example.test", "Legacy", password_hash, created_at),
            )
            conn.commit()

        store = UserStore(db_path=db_path)
        legacy = store.verify_password("legacy@example.test", "pass")

        assert legacy is not None
        assert legacy.email_verified_at == created_at
        assert store.is_email_verified("legacy-user") is True
        store.close()


class TestPlatformStorePerformance:
    """User lookup runs on every request (create is PBKDF2-bound)."""

    def test_lookup_budget(self) -> None:
        store = UserStore()
        users = [store.create_user(f"u{i}@b.com", f"U{i}", "pass") for i in range(10)]
        start = time.perf_counter()
        for _ in range(5_000):
            store.get_user(users[0].id)
            store.get_by_email("u0@b.com")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"platform store lookup too slow: {elapsed:.3f}s"
