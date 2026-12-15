# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test ORM User Store
"""Tests for the ORM-backed user store.

Covers user creation, lookup by id and email, password verification across
correct, wrong and unknown-email cases, preference updates, deletion, the
user listing, the duplicate-email ValueError, and the not-found returns. Each
test runs against a fresh in-memory SQLite database.
"""

from __future__ import annotations

import time

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.db.models import Base
from fluctara.platform.orm_store import ORMUserStore
from tests.orm_session_support import owned_session
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


def _store() -> ORMUserStore:
    return ORMUserStore(db=_db())


class TestORMUserStore:
    def test_create_and_lookup(self) -> None:
        store = _store()
        u = store.create_user("a@b.com", "Alice", "pass")
        assert u.email == "a@b.com"
        assert must(store.get_user(u.id)).display_name == "Alice"
        assert must(store.get_by_email("a@b.com")).id == u.id
        assert len(store.list_users()) == 1

    def test_verify_password(self) -> None:
        store = _store()
        store.create_user("a@b.com", "Alice", "pass")
        assert store.verify_password("a@b.com", "pass") is not None
        assert store.verify_password("a@b.com", "wrong") is None
        assert store.verify_password("none@b.com", "x") is None

    def test_update_preferences(self) -> None:
        """Preference updates return and persist the requested theme for the same account."""
        store = _store()
        u = store.create_user("a@b.com", "Alice", "pass")
        updated = store.update_preferences(u.id, {"theme": "dark"})
        assert updated is not None
        assert updated.id == u.id
        assert updated.preferences == {"theme": "dark"}
        assert must(store.get_user(u.id)).preferences == {"theme": "dark"}

    def test_update_preferences_persists_and_merges(self) -> None:
        store = _store()
        u = store.create_user("p@b.com", "Pat", "pass")
        assert must(store.get_user(u.id)).preferences == {}
        store.update_preferences(u.id, {"theme": "dark", "volume": 0.8})
        # A fresh read returns the saved prefs (the old code discarded them).
        assert must(store.get_user(u.id)).preferences == {"theme": "dark", "volume": 0.8}
        # A second update merges rather than replacing.
        store.update_preferences(u.id, {"volume": 0.5})
        assert must(store.get_user(u.id)).preferences == {"theme": "dark", "volume": 0.5}

    def test_delete_user(self) -> None:
        store = _store()
        u = store.create_user("a@b.com", "Alice", "pass")
        assert store.delete_user(u.id) is True
        assert store.get_user(u.id) is None

    def test_duplicate_email_raises(self) -> None:
        store = _store()
        store.create_user("a@b.com", "Alice", "pass")
        with pytest.raises(ValueError, match="Email already exists"):
            store.create_user("a@b.com", "Bob", "pass")

    def test_not_found_paths(self) -> None:
        store = _store()
        assert store.get_user("bad") is None
        assert store.get_by_email("bad@b.com") is None
        assert store.update_preferences("bad", {}) is None
        assert store.delete_user("bad") is False


class TestORMUserStoreEmailNormalisation:
    """The ORM store folds email identity like the raw SQLite store."""

    def test_lookup_and_verify_are_case_insensitive(self) -> None:
        store = _store()
        store.create_user("Bob@Example.com", "Bob", "secret-pw")
        assert store.get_by_email("bob@example.com") is not None
        assert store.verify_password("BOB@EXAMPLE.COM", "secret-pw") is not None
        assert store.verify_password("bob@example.com", "wrong") is None

    def test_case_variant_is_a_duplicate(self) -> None:
        store = _store()
        store.create_user("Bob@Example.com", "Bob", "pw")
        with pytest.raises(ValueError, match="already exists"):
            store.create_user("bob@example.com", "Bob2", "pw2")


class TestORMUserStorePerformance:
    """User lookup runs on every authenticated request (create is bcrypt-bound)."""

    def test_lookup_budget(self) -> None:
        store = _store()
        users = [store.create_user(f"u{i}@b.com", f"User{i}", "pass") for i in range(20)]
        start = time.perf_counter()
        for _ in range(2_000):
            store.get_user(users[0].id)
            store.get_by_email("u0@b.com")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"orm user store lookup too slow: {elapsed:.3f}s"
