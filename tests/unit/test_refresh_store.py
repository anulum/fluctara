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
from pathlib import Path

import pytest

from fluctara.platform.auth import hash_refresh, new_refresh_token
from fluctara.platform.refresh_store import RefreshTokenStore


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

    with sqlite3.connect(db_path) as conn:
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
    with sqlite3.connect(db_path) as conn:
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
    with sqlite3.connect(db_path) as conn:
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
