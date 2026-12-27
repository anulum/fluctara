# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Refresh-token store tests
"""Rotation, reuse detection and revocation for the refresh-token store."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.platform.auth import hash_refresh, new_refresh_token
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.store import UserStore


def _store() -> RefreshTokenStore:
    return RefreshTokenStore(db_path=":memory:")


def test_issue_then_active() -> None:
    s = _store()
    tok = new_refresh_token()
    s.issue("u1", tok)
    assert s.is_active(tok)
    assert not s.is_active(new_refresh_token())  # an unknown token


def test_only_the_hash_is_stored() -> None:
    s = _store()
    tok = new_refresh_token()
    s.issue("u1", tok)
    row = s._conn().execute("SELECT token_hash FROM refresh_tokens").fetchone()
    assert row["token_hash"] == hash_refresh(tok)
    assert tok not in row["token_hash"]  # raw token never persisted


def test_rotate_invalidates_the_old_and_activates_the_new() -> None:
    s = _store()
    old = new_refresh_token()
    s.issue("u1", old)
    new = new_refresh_token()
    assert s.rotate(old, new) == "u1"
    assert not s.is_active(old)  # the rotated token is dead
    assert s.is_active(new)  # the replacement is live


def test_reuse_of_a_rotated_token_revokes_the_whole_family() -> None:
    s = _store()
    t0 = new_refresh_token()
    s.issue("u1", t0)
    t1 = new_refresh_token()
    s.rotate(t0, t1)  # t0 → t1 (same family)
    t2 = new_refresh_token()
    s.rotate(t1, t2)  # t1 → t2 (same family); t2 is the live token

    # An attacker replays the already-rotated t0: theft is detected and the
    # entire family — including the currently-live t2 — is burned.
    assert s.rotate(t0, new_refresh_token()) is None
    assert not s.is_active(t2)


def test_rotate_unknown_token_returns_none() -> None:
    assert _store().rotate(new_refresh_token(), new_refresh_token()) is None


def test_expired_token_cannot_rotate(tmp_path: Path) -> None:
    db_path = tmp_path / "auth.db"
    store = RefreshTokenStore(db_path)
    old = new_refresh_token()
    replacement = new_refresh_token()
    store.issue("u1", old)

    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            "UPDATE refresh_tokens SET expires_at = 0 WHERE token_hash = ?",
            (hash_refresh(old),),
        )

    assert store.rotate(old, replacement) is None
    assert not store.is_active(replacement)


def test_revoke_single_session() -> None:
    s = _store()
    tok = new_refresh_token()
    s.issue("u1", tok)
    s.revoke(tok)
    assert not s.is_active(tok)
    assert s.rotate(tok, new_refresh_token()) is None  # revoked cannot rotate


def test_revoke_user_logs_out_all_sessions() -> None:
    s = _store()
    a, b = new_refresh_token(), new_refresh_token()
    s.issue("u1", a)
    s.issue("u1", b)
    other = new_refresh_token()
    s.issue("u2", other)
    s.revoke_user("u1")
    assert not s.is_active(a)
    assert not s.is_active(b)
    assert s.is_active(other)  # a different user is unaffected


def test_purge_expired_removes_dead_rows() -> None:
    s = _store()
    tok = new_refresh_token()
    s.issue("u1", tok)
    # Force the row to be expired.
    s._conn().execute("UPDATE refresh_tokens SET expires_at = 0")
    s._conn().commit()
    assert not s.is_active(tok)
    assert s.purge_expired() == 1
    assert s._conn().execute("SELECT COUNT(*) c FROM refresh_tokens").fetchone()["c"] == 0


def test_legacy_store_adds_security_epoch_before_issuing_tokens(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy-auth.db"
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            "CREATE TABLE refresh_tokens ("
            "token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, family_id TEXT NOT NULL, "
            "expires_at REAL NOT NULL, revoked INTEGER NOT NULL DEFAULT 0, "
            "created_at TEXT NOT NULL)"
        )

    store = RefreshTokenStore(db_path)
    old, new = new_refresh_token(), new_refresh_token()
    store.issue("u1", old)
    assert store.rotate_with_epoch(old, new) == ("u1", 0)
    assert store.is_active(new)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(refresh_tokens)")}
    assert "security_epoch" in columns


def test_issue_rejects_negative_security_epoch() -> None:
    store = _store()
    with pytest.raises(ValueError, match="security_epoch must not be negative"):
        store.issue("u1", new_refresh_token(), security_epoch=-1)
    assert store._conn().execute("SELECT COUNT(*) FROM refresh_tokens").fetchone()[0] == 0


def test_epoch_change_revokes_existing_refresh_token() -> None:
    epoch = {"value": 0}
    store = RefreshTokenStore(epoch_resolver=lambda _user_id: epoch["value"])
    old, replacement = new_refresh_token(), new_refresh_token()
    store.issue("u1", old)

    epoch["value"] = 1
    assert store.rotate_with_epoch(old, replacement) is None
    assert not store.is_active(old)
    assert not store.is_active(replacement)


def test_rotation_rolls_back_when_replacement_hash_already_exists() -> None:
    store = _store()
    old, collision = new_refresh_token(), new_refresh_token()
    store.issue("u1", old)
    store.issue("u2", collision)

    with pytest.raises(sqlite3.IntegrityError):
        store.rotate_with_epoch(old, collision)
    assert store.is_active(old)
    assert store.is_active(collision)


def test_closing_a_file_store_twice_is_harmless_and_the_next_call_reopens_it(
    tmp_path: Path,
) -> None:
    """A second ``close`` finds no connection; the next call reopens the same file."""
    store = RefreshTokenStore(tmp_path / "auth.db")
    tok = new_refresh_token()
    store.issue("u1", tok)

    store.close()
    store.close()

    assert store.is_active(tok)
    store.close()


def _rename_table(db_path: Path, old: str, new: str) -> None:
    """Rename one table through a separate connection, as another writer would."""
    with closing(sqlite3.connect(db_path, timeout=120)) as conn, conn:
        conn.execute(f"ALTER TABLE {old} RENAME TO {new}")


@pytest.mark.parametrize(
    "write",
    [
        lambda store: store.issue("u1", new_refresh_token()),
        lambda store: store.revoke(new_refresh_token()),
        lambda store: store.revoke_user("u1"),
        lambda store: store.purge_expired(),
    ],
    ids=["issue", "revoke", "revoke_user", "purge_expired"],
)
def test_a_failed_write_releases_the_database_and_the_store_keeps_working(
    tmp_path: Path, write: Callable[[RefreshTokenStore], object]
) -> None:
    """A write that fails in SQLite rolls back, so other writers and the same store carry on.

    The failure is real: the ``refresh_tokens`` table is renamed away by another
    connection, and the store's own statement raises. Another writer must then be
    able to rename it back at once, and the very same store, without reopening,
    must revoke the account's sessions.
    """
    db_path = tmp_path / "auth.db"
    store = RefreshTokenStore(db_path)
    token = new_refresh_token()
    store.issue("u1", token)
    _rename_table(db_path, "refresh_tokens", "refresh_tokens_parked")

    with pytest.raises(sqlite3.OperationalError, match="no such table: refresh_tokens"):
        write(store)

    _rename_table(db_path, "refresh_tokens_parked", "refresh_tokens")
    assert store.is_active(token)
    store.revoke_user("u1")
    assert not store.is_active(token)
    store.close()


def test_rotation_beside_the_user_store_never_waits_for_its_own_write_lock(tmp_path: Path) -> None:
    """Rotate on threads whose user-store connection first opens inside the epoch lookup.

    In the service the refresh tokens and the users share one database file. A new
    user-store connection runs its schema check under a write lock, so the account
    epoch has to be read before the rotation takes its own write lock. Otherwise the
    lookup waits for a lock that its own thread holds until SQLite gives up with
    "database is locked".
    """
    db_path = tmp_path / "auth.db"
    users = UserStore(db_path)
    user = users.create_user("rotate@example.test", "Rotate", "correct horse battery staple")
    tokens = RefreshTokenStore(db_path, epoch_resolver=users.session_epoch)
    first, second, third = new_refresh_token(), new_refresh_token(), new_refresh_token()
    tokens.issue(user.id, first)

    with ThreadPoolExecutor(max_workers=1) as pool:
        rotated = pool.submit(tokens.rotate_with_epoch, first, second).result(timeout=120)
    assert rotated == (user.id, 0)
    assert tokens.is_active(second)
    assert not tokens.is_active(first)

    # The epoch read before the lock still decides: after an epoch change the rotation is
    # refused and every session of the account ends.
    assert users.rotate_security_epoch(user.id) is not None
    with ThreadPoolExecutor(max_workers=1) as pool:
        refused = pool.submit(tokens.rotate_with_epoch, second, third).result(timeout=120)
    assert refused is None
    assert not tokens.is_active(second)
    assert not tokens.is_active(third)
    tokens.close()


def test_a_token_removed_before_the_write_lock_is_not_rotated(tmp_path: Path) -> None:
    """A token another worker deletes after the owner lookup and before the lock rotates nothing."""
    db_path = tmp_path / "tokens.db"
    old, new = new_refresh_token(), new_refresh_token()

    def remove_then_resolve(user_id: str) -> int:
        with closing(sqlite3.connect(db_path)) as other:
            other.execute("DELETE FROM refresh_tokens WHERE token_hash = ?", (hash_refresh(old),))
            other.commit()
        return 0

    tokens = RefreshTokenStore(db_path, epoch_resolver=remove_then_resolve)
    tokens.issue("u1", old)
    assert tokens.rotate_with_epoch(old, new) is None
    assert not tokens.is_active(new)
    assert not tokens.is_active(old)
    tokens.close()
