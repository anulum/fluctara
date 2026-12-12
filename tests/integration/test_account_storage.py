# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite account storage
"""Account upgrades, session invalidation and recovery across real SQLite connections."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.platform.email_change_records import ensure_email_change_schema
from fluctara.platform.passkey_records import passkey_security_epoch
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.store import UserStore


def test_reopening_preserves_unverified_address_and_tenant(tmp_path: Path) -> None:
    """Case-only differences in existing SQLite column names must preserve account state."""
    path = tmp_path / "accounts.db"
    with closing(UserStore(path)) as users:
        owner = users.create_passkey_user(
            "pending@example.test", "Pending", tenant_profile="Clinic"
        )
        assert not users.is_email_verified(owner.id)
    with closing(sqlite3.connect(path)) as db:
        db.execute("ALTER TABLE users RENAME COLUMN email_verified_at TO EMAIL_VERIFIED_AT")
        db.execute("ALTER TABLE users RENAME COLUMN tenant_profile TO Tenant_Profile")
        db.execute("ALTER TABLE users RENAME COLUMN security_epoch TO SECURITY_EPOCH")
    with closing(UserStore(path)) as reopened:
        assert not reopened.is_email_verified(owner.id)
        assert reopened.get_user(owner.id) == owner
        assert reopened.request_email_change(owner.id, "next@example.test") is None


@pytest.mark.parametrize(
    ("rotate", "revoked"),
    [(UserStore.bump_security_epoch, False), (UserStore.logout_all_atomic, True)],
)
def test_first_session_rotation_on_a_new_database(
    tmp_path: Path, rotate: Callable[[UserStore, str], int], revoked: bool
) -> None:
    """A user without an enrolled passkey can invalidate sessions on the first request."""
    path = tmp_path / "accounts.db"
    with closing(UserStore(path)) as users, closing(RefreshTokenStore(path)) as refresh:
        owner = users.create_user("owner@example.test", "Owner", "local-password")
        refresh.issue(owner.id, "original")
        assert rotate(users, owner.id) == 1
        assert users.session_epoch(owner.id) == 1
        assert refresh.is_active("original") is not revoked
        assert rotate(users, "absent") == 0
    with closing(sqlite3.connect(path)) as db:
        assert passkey_security_epoch(db, owner.id) == 1


def test_failed_upgrade_preserves_original_table_and_version(tmp_path: Path) -> None:
    """An incompatible request table must leave the entire legacy migration uncommitted."""
    path = tmp_path / "accounts.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT UNIQUE, created_at TEXT)")
        db.execute("INSERT INTO users VALUES ('one', 'Mixed@Example.test', '2026-01-01')")
        db.execute("CREATE TABLE email_change_requests (id TEXT PRIMARY KEY)")
    with pytest.raises(sqlite3.OperationalError, match="no such column"):
        UserStore(path)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (0,)
        assert db.execute("SELECT * FROM users").fetchone() == (
            "one",
            "Mixed@Example.test",
            "2026-01-01",
        )
        assert [r[1] for r in db.execute("PRAGMA table_info(users)")] == [
            "id",
            "email",
            "created_at",
        ]


def test_schema_participates_in_the_callers_transaction(tmp_path: Path) -> None:
    """A nested migration cannot commit another writer's changes or its own tables early."""
    with closing(sqlite3.connect(tmp_path / "accounts.db")) as db:
        db.execute("CREATE TABLE users (id TEXT PRIMARY KEY)")
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO users VALUES ('one')")
        ensure_email_change_schema(db)
        assert db.in_transaction
        assert db.execute("SELECT operator_suspended, grant_suspended FROM users").fetchone() == (
            0,
            0,
        )
        db.rollback()
        assert db.execute("SELECT * FROM users").fetchall() == []
        assert [r[1] for r in db.execute("PRAGMA table_info(users)")] == ["id"]
        ensure_email_change_schema(db)
        assert not db.in_transaction
        assert db.execute("SELECT count(*) FROM email_change_requests").fetchone() == (0,)


def test_legacy_addresses_and_password_state_survive_upgrade(tmp_path: Path) -> None:
    """Keep conflicting legacy addresses distinct, fold the rest and refuse malformed hashes."""
    path = tmp_path / "accounts.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE users (
            id TEXT PRIMARY KEY, email TEXT UNIQUE, display_name TEXT,
            created_at TEXT, password_hash TEXT, preferences_json TEXT)""")
        db.executemany(
            "INSERT INTO users VALUES (?, ?, 'Legacy', '2026-01-01', ?, ?)",
            [
                ("a", "a@example.test", "obsolete", None),
                ("b", "A@example.test", "obsolete", "{}"),
                ("c", "C@example.test", "invalid:hash", "[]"),
            ],
        )
    with closing(UserStore(path)) as users:
        assert {u.email for u in users.list_users()} == {
            "a@example.test",
            "A@example.test",
            "c@example.test",
        }
        assert users.verify_password("a@example.test", "irrelevant") is None
        assert users.verify_password("c@example.test", "irrelevant") is None
        for uid in ("a", "c"):
            updated = users.update_preferences(uid, {"lang": "sk"})
            assert updated is not None and updated.preferences == {"lang": "sk"}


def test_passkey_profile_and_preference_defaults(tmp_path: Path) -> None:
    """Profile changes stay independent of defaults, even across fresh connections."""
    path = tmp_path / "accounts.db"
    with closing(UserStore(path)) as users:
        owner = users.create_passkey_user(
            "a@example.test", "A", preferences={"lang": "sk", "zone": ""}
        )
        assert not users.has_password(owner.id)
        assert not users.is_email_available("A@example.test")
        assert users.is_email_available("b@example.test")
        with pytest.raises(ValueError, match="already exists"):
            users.create_passkey_user("A@example.test", "Duplicate")
        with pytest.raises(ValueError, match="Invalid user identifier"):
            users.create_passkey_user("b@example.test", "Invalid", user_id="")
        assert users.set_tenant_profile("absent", "clinic") is None
        assert users.update_password("absent", "unused") is None
        profile = users.set_tenant_profile(owner.id, " Clinic ")
        assert profile is not None and profile.tenant_profile == "clinic"
        defaults = {"lang": "de", "zone": "Europe/Zurich", "sound": True}
        updated = users.update_preferences(owner.id, defaults, set_if_missing=True)
        assert updated is not None and updated.preferences == {**defaults, "lang": "sk"}
        with pytest.raises(TypeError):
            users.update_preferences(owner.id, {"bad": object()})
        assert users.get_user(owner.id) == updated
        cleared = users.set_tenant_profile(owner.id, " ")
        assert cleared is not None and cleared.tenant_profile is None
    with closing(UserStore(path)) as reopened:
        assert reopened.get_user(owner.id) == cleared


def test_rejected_reissue_preserves_proof_and_reserves_old_address(tmp_path: Path) -> None:
    """A uniqueness conflict during reissue rolls back consumption of the first proof."""
    path = tmp_path / "accounts.db"
    with closing(UserStore(path)) as users:
        owner = users.create_passkey_user("old@example.test", "Owner", email_verified=True)
        original = users.request_email_change(owner.id, "new@example.test")
        assert original is not None
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE UNIQUE INDEX one_request_per_user ON email_change_requests(user_id)")
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            users.request_email_change(owner.id, "other@example.test")
        assert users.confirm_email_change(owner.id, original.new_email, original.token) is not None
        assert not users.is_email_available(owner.email)
        with pytest.raises(ValueError, match="unavailable"):
            users.create_passkey_user(owner.email, "Reserved")
        assert users.session_identity_snapshot(owner.id) == (original.new_email, 1)


def test_epoch_exhaustion_keeps_sessions_and_refresh_state(tmp_path: Path) -> None:
    """If the passkey epoch cannot advance, no session mutation may commit independently."""
    path = tmp_path / "accounts.db"
    with closing(UserStore(path)) as users, closing(RefreshTokenStore(path)) as refresh:
        owner = users.create_passkey_user("owner@example.test", "Owner")
        assert users.rotate_security_epoch("absent") is None
        assert users.rotate_security_epoch(owner.id) == owner
        refresh.issue(owner.id, "current")
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "UPDATE passkey_security_epochs SET security_epoch = ? WHERE user_id = ?",
                (2**63 - 1, owner.id),
            )
        for operation in (
            users.rotate_security_epoch,
            users.bump_security_epoch,
            users.logout_all_atomic,
        ):
            with pytest.raises(OverflowError, match="exhausted"):
                operation(owner.id)
            assert users.session_epoch(owner.id) == 1
            assert refresh.is_active("current")
        assert users.erasure_epoch(owner.id) is None
        assert users.delete_user(owner.id)
        assert users.erasure_epoch(owner.id) == 1
        assert users.session_epoch(owner.id) == -1
        assert users.session_epoch("absent") == 0


def test_in_memory_stores_keep_accounts_separate() -> None:
    """Independent in-memory stores keep account state isolated and close cleanly."""
    with closing(UserStore()) as first, closing(UserStore()) as second:
        owner = first.create_passkey_user("only@example.test", "Owner")
        assert second.get_user(owner.id) is None
        assert first.get_user(owner.id) == owner


def test_sqlite_rollback_preserves_account_and_allows_retry(tmp_path: Path) -> None:
    """Respect a database-enforced write freeze, even late in a logout transaction."""
    path = tmp_path / "accounts.db"
    with (
        closing(UserStore(path)) as users,
        closing(RefreshTokenStore(path)) as refresh,
        closing(sqlite3.connect(path)) as db,
    ):
        owner = users.create_passkey_user(
            "active@example.test", "Active", preferences={"lang": "sk"}
        )
        refresh.issue(owner.id, "previous")
        # ROLLBACK ends the whole transaction in SQLite. In contrast, a constraint
        # with ABORT leaves the transaction open for the application to roll back.
        db.execute("""CREATE TRIGGER freeze_preferences BEFORE UPDATE OF preferences_json ON users
                      BEGIN SELECT RAISE(ROLLBACK, 'preferences are read only'); END""")
        db.execute("""CREATE TRIGGER freeze_sessions BEFORE UPDATE OF revoked ON refresh_tokens
                      BEGIN SELECT RAISE(ROLLBACK, 'sessions are read only'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="preferences are read only"):
            users.update_preferences(owner.id, {"lang": "de"})
        with pytest.raises(sqlite3.IntegrityError, match="sessions are read only"):
            users.logout_all_atomic(owner.id)
        assert users.get_user(owner.id) == owner
        assert users.session_epoch(owner.id) == 0
        assert passkey_security_epoch(db, owner.id) == 0
        assert refresh.is_active("previous")

        db.execute("DROP TRIGGER freeze_preferences")
        db.execute("DROP TRIGGER freeze_sessions")
        updated = users.update_preferences(owner.id, {"lang": "de"})
        assert updated is not None and updated.preferences == {"lang": "de"}
        assert users.logout_all_atomic(owner.id) == 1
        assert passkey_security_epoch(db, owner.id) == 1
        assert not refresh.is_active("previous")


def test_concurrent_openers_preserve_account_verification(tmp_path: Path) -> None:
    """Independent workers racing to upgrade a legacy file agree on the account state."""
    path = tmp_path / "upgrade.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE users (
            id TEXT PRIMARY KEY, email TEXT UNIQUE, display_name TEXT,
            created_at TEXT, password_hash TEXT, preferences_json TEXT,
            Email_Verified_At TEXT)""")
        db.execute("""INSERT INTO users VALUES
                   ('one', 'Owner@Example.test', 'Owner', '2026-01-01', '', '{}', NULL)""")

    def read_account() -> tuple[tuple[str, int] | None, bool]:
        """Open an independent connection and read both sides of the migration."""
        with closing(UserStore(path)) as users:
            return users.session_identity_snapshot("one"), users.is_email_verified("one")

    with ThreadPoolExecutor(max_workers=4) as workers:
        readers = [workers.submit(read_account) for _ in range(4)]
        assert [r.result() for r in readers] == [(("owner@example.test", 0), False)] * 4
