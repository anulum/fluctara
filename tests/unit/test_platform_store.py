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
import time

import pytest

from fluctara.platform.store import UserStore, _verify_hash, hash_password


class TestPasswordHashing:
    def test_pbkdf2_round_trip(self):
        stored = hash_password("secret")
        assert ":" in stored
        assert _verify_hash("secret", stored) is True
        assert _verify_hash("wrong", stored) is False

    def test_unsalted_hash_is_rejected(self):
        # A stored value without the "salt:dk" separator must NOT verify against a
        # weak unsalted SHA-256 — even when the password "matches" that digest.
        stored = hashlib.sha256(b"secret").hexdigest()
        assert _verify_hash("secret", stored) is False
        assert _verify_hash("wrong", stored) is False

    def test_malformed_salt_is_rejected(self):
        # A non-hex salt does not raise; it is simply rejected.
        assert _verify_hash("secret", "nothex:deadbeef") is False


class TestUserStore:
    def test_create_and_lookup(self):
        store = UserStore()
        u = store.create_user("a@b.com", "Alice", "pass")
        assert u.email == "a@b.com"
        assert store.get_user(u.id).display_name == "Alice"
        assert store.get_by_email("a@b.com").id == u.id
        assert len(store.list_users()) == 1

    def test_verify_password(self):
        store = UserStore()
        store.create_user("a@b.com", "Alice", "pass")
        assert store.verify_password("a@b.com", "pass") is not None
        assert store.verify_password("a@b.com", "wrong") is None
        assert store.verify_password("none@b.com", "x") is None

    def test_update_preferences(self):
        store = UserStore()
        u = store.create_user("a@b.com", "Alice", "pass")
        updated = store.update_preferences(u.id, {"theme": "dark"})
        assert updated.preferences == {"theme": "dark"}
        assert store.update_preferences("bad", {}) is None

    def test_delete_user(self):
        store = UserStore()
        u = store.create_user("a@b.com", "Alice", "pass")
        assert store.delete_user(u.id) is True
        assert store.delete_user(u.id) is False
        assert store.get_user(u.id) is None

    def test_duplicate_email_raises(self):
        store = UserStore()
        store.create_user("a@b.com", "Alice", "pass")
        with pytest.raises(ValueError, match="Email already exists"):
            store.create_user("a@b.com", "Bob", "pass")

    def test_not_found_lookups(self):
        store = UserStore()
        assert store.get_user("bad") is None
        assert store.get_by_email("bad@b.com") is None


class TestFileBackedStore:
    def test_file_store_lifecycle(self, tmp_path):
        store = UserStore(db_path=tmp_path / "users.db")
        u = store.create_user("a@b.com", "Alice", "pass")
        assert store.get_user(u.id) is not None
        assert store.get_by_email("a@b.com").id == u.id
        store.close()

    def test_close_in_memory_store_does_not_raise(self):
        # In-memory stores have no thread-local; close() used to AttributeError.
        store = UserStore()  # :memory:
        store.create_user("a@b.com", "Alice", "pass")
        store.close()


class TestPlatformStorePerformance:
    """User lookup runs on every request (create is PBKDF2-bound)."""

    def test_lookup_budget(self):
        store = UserStore()
        users = [store.create_user(f"u{i}@b.com", f"U{i}", "pass") for i in range(10)]
        start = time.perf_counter()
        for _ in range(5_000):
            store.get_user(users[0].id)
            store.get_by_email("u0@b.com")
        elapsed = time.perf_counter() - start
        assert elapsed < 6.0, f"platform store lookup too slow: {elapsed:.3f}s"
