# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test User Store

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from fluctara.platform.passkey_store import PasskeyStore
from fluctara.platform.store import UserStore, _ensure_users_schema


def _store() -> Any:
    return UserStore(":memory:")


def test_create_user() -> None:
    s = _store()
    u = s.create_user("a@b.com", "Alice", "password123")
    assert u.email == "a@b.com"
    assert u.display_name == "Alice"
    assert len(u.id) == 16


def test_get_by_id() -> None:
    s = _store()
    u = s.create_user("a@b.com", "Alice", "pw")
    found = s.get_user(u.id)
    assert found is not None
    assert found.id == u.id


def test_get_by_email() -> None:
    s = _store()
    s.create_user("a@b.com", "Alice", "pw")
    found = s.get_by_email("a@b.com")
    assert found is not None
    assert found.email == "a@b.com"


def test_duplicate_email_fails() -> None:
    s = _store()
    s.create_user("a@b.com", "Alice", "pw")
    with pytest.raises(ValueError, match="already exists"):
        s.create_user("a@b.com", "Bob", "pw2")


def test_update_preferences() -> None:
    s = _store()
    u = s.create_user("a@b.com", "Alice", "pw")
    updated = s.update_preferences(u.id, {"theme": "dark"})
    assert updated.preferences == {"theme": "dark"}


def test_delete_user() -> None:
    s = _store()
    u = s.create_user("a@b.com", "Alice", "pw")
    assert s.delete_user(u.id) is True
    assert s.get_user(u.id) is None


def test_verify_password_correct() -> None:
    s = _store()
    s.create_user("a@b.com", "Alice", "secret")
    user = s.verify_password("a@b.com", "secret")
    assert user is not None
    assert user.email == "a@b.com"


def test_verify_password_incorrect() -> None:
    s = _store()
    s.create_user("a@b.com", "Alice", "secret")
    assert s.verify_password("a@b.com", "wrong") is None


def test_list_users() -> None:
    s = _store()
    s.create_user("a@b.com", "Alice", "pw")
    s.create_user("b@c.com", "Bob", "pw")
    users = s.list_users()
    assert len(users) == 2


# --- Email normalisation (case-folding identity) ---


def test_create_user_stores_canonical_email() -> None:
    """The stored email is trimmed and case-folded so identity is canonical."""
    s = _store()
    u = s.create_user("  Bob@Example.COM  ", "Bob", "pw123456")
    assert u.email == "bob@example.com"


def test_login_succeeds_regardless_of_email_case() -> None:
    """A correct password with a different email case still authenticates.

    Regression: the store looked up email case-sensitively, so ``bob@…`` could
    not verify against an account registered as ``Bob@…`` even with the right
    password.
    """
    s = _store()
    s.create_user("Bob@Example.com", "Bob", "secret-pw")
    assert s.verify_password("bob@example.com", "secret-pw") is not None
    assert s.verify_password("BOB@EXAMPLE.COM", "secret-pw") is not None
    assert s.verify_password("bob@example.com", "wrong") is None


def test_get_by_email_is_case_insensitive() -> None:
    s = _store()
    s.create_user("Bob@Example.com", "Bob", "pw")
    found = s.get_by_email("  BOB@example.com ")
    assert found is not None
    assert found.email == "bob@example.com"


def test_case_variant_is_the_same_account_not_a_duplicate() -> None:
    """Registering a case variant collides on the canonical unique email.

    Regression: a case-sensitive unique index let ``bob@…`` and ``Bob@…``
    become two accounts.
    """
    s = _store()
    s.create_user("Bob@Example.com", "Bob", "pw")
    with pytest.raises(ValueError, match="already exists"):
        s.create_user("bob@example.com", "Bob2", "pw2")


def test_casefold_collapses_non_ascii_case() -> None:
    """Case folding (not str.lower) collapses non-ASCII case such as ß/ss."""
    s = _store()
    s.create_user("straße@x.com", "S", "pw")
    with pytest.raises(ValueError, match="already exists"):
        s.create_user("STRASSE@x.com", "S2", "pw")


def test_schema_migration_folds_legacy_mixed_case_rows(tmp_path: Path) -> None:
    """A pre-normalisation row is folded to canonical form exactly once.

    A legacy database written before normalisation is simulated by inserting a
    mixed-case email directly and resetting ``user_version``; opening a store
    over it must make the account reachable by its canonical email.
    """
    db_path = tmp_path / "auth.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    _ensure_users_schema(raw)
    raw.execute(
        "INSERT INTO users (id, email, display_name, password_hash, created_at) "
        "VALUES ('u1', 'Legacy@Example.com', 'Legacy', 'x:y', '2026-01-01T00:00:00+00:00')"
    )
    raw.execute("PRAGMA user_version = 0")  # pretend this predates the migration
    raw.commit()
    raw.close()

    store = UserStore(db_path=db_path)
    try:
        found = store.get_by_email("legacy@example.com")
        assert found is not None
        assert found.email == "legacy@example.com"
    finally:
        store.close()


def test_schema_migration_runs_only_once_per_database(tmp_path: Path) -> None:
    """Reopening a store over a migrated database skips the fold (user_version)."""
    db_path = tmp_path / "auth.db"
    first = UserStore(db_path=db_path)
    first.create_user("Once@Example.com", "Once", "pw123456")
    first.close()
    # The stamp is set; a fresh connection over the same file returns early and
    # leaves the already-canonical row untouched.
    reopened = UserStore(db_path=db_path)
    try:
        conn = reopened._get_conn()
        assert int(conn.execute("PRAGMA user_version").fetchone()[0]) == 1
        assert reopened.get_by_email("once@example.com") is not None
    finally:
        reopened.close()


def test_update_password_folds_lookup_and_reverifies(tmp_path: Path) -> None:
    """update_password + a different-case verify still authenticate."""
    s = _store()
    u = s.create_user("Pwd@Example.com", "Pwd", "old-pass")
    assert s.update_password(u.id, "new-pass") is not None
    assert s.verify_password("PWD@example.com", "new-pass") is not None
    assert s.verify_password("pwd@example.com", "old-pass") is None


def test_update_password_atomically_rotates_passkey_epoch(tmp_path: Path) -> None:
    """Password mutation and registration revocation share one SQLite commit."""
    db_path = tmp_path / "auth.db"
    users = UserStore(db_path)
    passkeys = PasskeyStore(db_path)
    user = users.create_user("epoch@example.test", "Epoch", "old-pass")
    ceremony_token, _ = passkeys.begin_challenge("registration", user.id, now=100)

    assert users.update_password(user.id, "new-pass") is not None

    assert users.verify_password(user.email, "old-pass") is None
    assert users.verify_password(user.email, "new-pass") is not None
    assert users.session_epoch(user.id) == 1
    assert passkeys.security_epoch(user.id) == 1
    assert passkeys.consume_challenge(ceremony_token, "registration", now=101) is None


def test_epoch_write_failure_rolls_password_and_challenge_back(tmp_path: Path) -> None:
    """An epoch-store outage cannot leave a changed password with a live ceremony."""
    db_path = tmp_path / "auth.db"
    users = UserStore(db_path)
    passkeys = PasskeyStore(db_path)
    user = users.create_user("rollback@example.test", "Rollback", "old-pass")
    ceremony_token, _ = passkeys.begin_challenge("registration", user.id, now=100)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            "CREATE TRIGGER abort_epoch_insert BEFORE INSERT ON passkey_security_epochs "
            "BEGIN SELECT RAISE(ABORT, 'epoch unavailable'); END"
        )

    with pytest.raises(sqlite3.IntegrityError, match="epoch unavailable"):
        users.update_password(user.id, "new-pass")

    assert users.verify_password(user.email, "old-pass") is not None
    assert users.verify_password(user.email, "new-pass") is None
    assert users.session_epoch(user.id) == 0
    assert passkeys.security_epoch(user.id) == 0
    assert passkeys.consume_challenge(ceremony_token, "registration", now=101) is not None


def test_schema_migration_keeps_colliding_legacy_rows(tmp_path: Path) -> None:
    """A legacy duplicate that would collide on folding is preserved, not lost."""
    db_path = tmp_path / "auth.db"
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    _ensure_users_schema(raw)
    # 'dup@x.com' already canonical; 'Dup@x.com' folds onto it → collision.
    raw.execute(
        "INSERT INTO users (id, email, display_name, password_hash, created_at) "
        "VALUES ('keep', 'dup@x.com', 'A', 'x:y', '2026-01-01T00:00:00+00:00')"
    )
    raw.execute(
        "INSERT INTO users (id, email, display_name, password_hash, created_at) "
        "VALUES ('clash', 'Dup@x.com', 'B', 'x:y', '2026-01-02T00:00:00+00:00')"
    )
    raw.execute("PRAGMA user_version = 0")
    raw.commit()
    raw.close()

    store = UserStore(db_path=db_path)
    try:
        # Both rows survive: no account was destroyed by the fold.
        assert store.get_user("keep") is not None
        assert store.get_user("clash") is not None
    finally:
        store.close()


def test_session_epoch_and_snapshot_fail_closed_on_corrupt_epoch_and_unknown_authority(
    tmp_path: Path,
) -> None:
    """Missing snapshots return None; negative security_epoch raises; unknown authority raises."""
    db_path = tmp_path / "auth.db"
    users = UserStore(db_path)
    try:
        assert users.session_identity_snapshot("missing-user") is None
        owner = users.create_user("corrupt@example.test", "Owner", "valid-password")
        approver = users.create_user("approver@example.test", "Approver", "valid-password")
        # An invalid authority breaks the typed signature on purpose, so it is called untyped.
        approve_untyped: Callable[..., object] = users.approve_email_change_authority
        with pytest.raises(ValueError, match="Unknown email-change authority"):
            approve_untyped(
                user_id=owner.id,
                approver_user_id=approver.id,
                change_id="chg-1",
                authority="invalid",
            )
        with closing(sqlite3.connect(db_path)) as conn, conn:
            conn.execute("UPDATE users SET security_epoch = -1 WHERE id = ?", (owner.id,))
        with pytest.raises(RuntimeError, match="Account security epoch is invalid"):
            users.session_epoch(owner.id)
        with pytest.raises(RuntimeError, match="Account security epoch is invalid"):
            users.session_identity_snapshot(owner.id)
    finally:
        users.close()
