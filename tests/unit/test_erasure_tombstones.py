# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Erased-account Tombstones
"""An erased account's epoch-bound credentials stop at erasure, not when they expire."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.platform.erasure_tombstones import (
    ERASED_EPOCH,
    ERASURE_TOMBSTONE_RETENTION_S,
    account_epoch,
    ensure_tombstone_schema,
    erasure_epoch,
    record_erasure,
)
from fluctara.platform.store import UserStore
from fluctara.privacy.adapters import SQLiteAuthRightsAdapter
from fluctara.privacy.rights import RightsOperation


def test_the_first_tombstone_stands_and_old_ones_are_pruned() -> None:
    """The first tombstone stands and old ones are pruned."""
    with closing(sqlite3.connect(":memory:")) as conn:
        ensure_tombstone_schema(conn)
        record_erasure(conn, "old", 2, now=1_000.0)
        assert erasure_epoch(conn, "old") == 2
        # A later pass (the row is already gone) keeps the first time and epoch.
        record_erasure(conn, "old", 0, now=2_000.0)
        rows = conn.execute(
            "SELECT user_id, erased_at, prior_epoch FROM erased_accounts"
        ).fetchall()
        assert rows == [("old", 1_000.0, 2)]
        # An erasure past the retention prunes the earlier tombstone.
        record_erasure(conn, "new", 0, now=1_000.0 + ERASURE_TOMBSTONE_RETENTION_S + 1.0)
        assert erasure_epoch(conn, "old") is None
        assert erasure_epoch(conn, "new") == 0


def test_a_negative_prior_epoch_is_refused() -> None:
    """A negative prior epoch is refused."""
    with (
        closing(sqlite3.connect(":memory:")) as conn,
        pytest.raises(ValueError, match="non-negative"),
    ):
        record_erasure(conn, "user", ERASED_EPOCH)


def test_a_users_table_without_epochs_reads_as_epoch_zero() -> None:
    """A users table from before account epochs gives 0 instead of failing the erasure."""
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT)")
        conn.execute("INSERT INTO users VALUES ('legacy', 'legacy@example.test')")
        assert account_epoch(conn, "legacy") == 0


def test_account_epoch_reads_the_row_or_zero() -> None:
    """Account epoch reads the row or zero."""
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE TABLE users (id TEXT PRIMARY KEY, security_epoch INTEGER NOT NULL)")
        conn.execute("INSERT INTO users VALUES ('present', 3)")
        assert account_epoch(conn, "present") == 3
        assert account_epoch(conn, "absent") == 0


def test_store_epoch_of_an_erased_account_matches_no_token(tmp_path: Path) -> None:
    """Store epoch of an erased account matches no token."""
    path = tmp_path / "auth.db"
    store = UserStore(db_path=path)
    user = store.create_user("erase@fluctara.test", "Erase", "supersecret1")
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("UPDATE users SET security_epoch = 2 WHERE id = ?", (user.id,))
    assert store.session_epoch(user.id) == 2
    assert store.erasure_epoch(user.id) is None
    assert store.session_epoch("never-registered") == 0  # phantom ids keep epoch 0
    assert store.delete_user(user.id) is True
    assert store.session_epoch(user.id) == ERASED_EPOCH
    assert store.erasure_epoch(user.id) == 2
    assert store.delete_user("never-registered") is False
    assert store.session_epoch("never-registered") == 0
    assert store.erasure_epoch("never-registered") is None


def test_privacy_erasure_tombstones_the_account(tmp_path: Path) -> None:
    """The rights adapter erases the row and leaves the tombstone in the same commit."""
    path = tmp_path / "auth.db"
    store = UserStore(db_path=path)
    user = store.create_user("rights@fluctara.test", "Rights", "supersecret1")
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("UPDATE users SET security_epoch = 4 WHERE id = ?", (user.id,))
    result = SQLiteAuthRightsAdapter(str(path)).process(RightsOperation.ERASURE, user.id, "job-1")
    assert result.action_code == "auth.erased"
    assert store.session_epoch(user.id) == ERASED_EPOCH
    assert store.erasure_epoch(user.id) == 4
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
        assert conn.execute("SELECT user_id, prior_epoch FROM erased_accounts").fetchall() == [
            (user.id, 4)
        ]


def test_privacy_erasure_of_an_id_without_an_auth_row_records_epoch_zero(tmp_path: Path) -> None:
    """Privacy erasure of an id without an auth row records epoch zero."""
    path = tmp_path / "auth.db"
    store = UserStore(db_path=path)
    SQLiteAuthRightsAdapter(str(path)).process(RightsOperation.ERASURE, "orm-only", "job-2")
    assert store.session_epoch("orm-only") == ERASED_EPOCH
    assert store.erasure_epoch("orm-only") == 0
