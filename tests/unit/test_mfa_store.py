# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — MFA store tests
"""Sealed-at-rest TOTP secrets, enrollment promotion and recovery codes."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

import fluctara.platform.user_store_provider as provider
from fluctara.platform.mfa_store import (
    MFAStore,
    _legacy_hash_code,
    _seal,
    _seal_legacy,
    _unseal,
)
from fluctara.platform.store import UserStore


def _store() -> MFAStore:
    """Create an isolated in-memory MFA store."""
    return MFAStore(db_path=":memory:")


def test_seal_roundtrips_and_does_not_store_plaintext() -> None:
    """Sealing a TOTP secret hides the plaintext and round-trips through unsealing."""
    sealed = _seal("JBSWY3DPEHPK3PXP")
    assert _unseal(sealed) == "JBSWY3DPEHPK3PXP"
    assert "JBSWY3DPEHPK3PXP" not in sealed  # the plaintext is never in the blob


def test_unseal_rejects_malformed() -> None:
    """Malformed sealed strings fail closed and return None."""
    assert _unseal("not-sealed") is None
    assert _unseal("zz:zz") is None


def test_enrollment_is_pending_until_confirmed() -> None:
    """Pending enrollments remain inactive, expose enrollment ids, and support tx hooks."""
    s = _store()
    assert s.pending_enrollment("missing") is None
    eid = s.start_enrollment("u1", "JBSWY3DPEHPK3PXP")
    assert s.pending_secret("u1") == "JBSWY3DPEHPK3PXP"
    assert s.pending_enrollment("u1") == ("JBSWY3DPEHPK3PXP", eid)
    assert not s.is_enabled("u1")  # not active yet
    assert s.active_secret("u1") is None

    hook_calls: list[bool] = []

    def _recording_hook(conn: sqlite3.Connection) -> None:
        """Verify the enrollment hook executes inside an open SQLite transaction."""
        hook_calls.append(conn.in_transaction)

    def _failing_hook(_conn: sqlite3.Connection) -> None:
        """Abort enrollment inside the transaction before commit."""
        raise RuntimeError("enroll-hook-abort")

    eid2 = s.start_enrollment("u2", "JBSWY3DPEHPK3PXP", in_tx_hook=_recording_hook)
    assert hook_calls == [True]
    assert s.pending_enrollment("u2") == ("JBSWY3DPEHPK3PXP", eid2)

    with pytest.raises(RuntimeError, match="enroll-hook-abort"):
        s.start_enrollment("u2", "NBSWY3DPFQQHO33SNRSCC", in_tx_hook=_failing_hook)
    assert s.pending_enrollment("u2") == ("JBSWY3DPEHPK3PXP", eid2)


def test_confirm_promotes_pending_to_active() -> None:
    """Confirming promotes a bound pending enrollment, enforces guards, and supports handoff."""
    s = _store()
    eid = s.start_enrollment("u1", "JBSWY3DPEHPK3PXP")
    s.confirm_enrollment("u1", ["aaaa-bbbb", "cccc-dddd"], expected_enrollment_id=eid)
    assert s.is_enabled("u1")
    assert s.active_secret("u1") == "JBSWY3DPEHPK3PXP"
    assert s.pending_secret("u1") is None  # the pending slot was cleared

    with pytest.raises(ValueError, match="MFA is already enabled"):
        s.start_enrollment("u1", "JBSWY3DPEHPK3PXP")
    with pytest.raises(ValueError, match="enrollment_id is required"):
        s.confirm_enrollment("u1", [], expected_enrollment_id="")
    with pytest.raises(ValueError, match="MFA is already enabled"):
        s.confirm_enrollment("u1", [], expected_enrollment_id=eid)

    eid2 = s.start_enrollment("u2", "JBSWY3DPEHPK3PXP")
    with pytest.raises(ValueError, match="MFA enrollment state changed"):
        s.confirm_enrollment("u2", ["aaaa-bbbb"], expected_enrollment_id="wrong-eid")

    s._conn().execute(
        "CREATE TRIGGER ignore_mfa_promote BEFORE UPDATE ON mfa BEGIN SELECT RAISE(IGNORE); END"
    )
    s._conn().commit()
    try:
        with pytest.raises(ValueError, match="MFA enrollment state changed"):
            s.confirm_enrollment("u2", ["aaaa-bbbb"], expected_enrollment_id=eid2)
    finally:
        s._conn().execute("DROP TRIGGER ignore_mfa_promote")
        s._conn().commit()

    def _failing_confirm_hook(_conn: sqlite3.Connection, _epoch: int | None) -> None:
        """Fail after promotion so the transaction must roll back."""
        raise RuntimeError("confirm-hook-abort")

    seen_epochs: list[int | None] = []

    def _recording_confirm_hook(conn: sqlite3.Connection, epoch: int | None) -> None:
        """Record the transaction state and rotated epoch during confirmation."""
        assert conn.in_transaction
        seen_epochs.append(epoch)

    with pytest.raises(RuntimeError, match="confirm-hook-abort"):
        s.confirm_enrollment(
            "u2",
            ["aaaa-bbbb"],
            expected_enrollment_id=eid2,
            in_tx_hook=_failing_confirm_hook,
        )
    assert not s.is_enabled("u2")

    assert (
        s.confirm_enrollment(
            "u2",
            ["aaaa-bbbb"],
            expected_enrollment_id=eid2,
            rotate_sessions=True,
            in_tx_hook=_recording_confirm_hook,
        )
        is None
    )
    assert seen_epochs == [None]

    assert s.recover_confirmed_enrollment("u2", "") is None
    assert s.recover_confirmed_enrollment("u2", "wrong-eid") is None
    assert s.recover_confirmed_enrollment("u2", eid2) == ("JBSWY3DPEHPK3PXP", ["aaaa-bbbb"], 0)

    s_users = _store()
    s_users._conn().execute(
        "CREATE TABLE users (id TEXT PRIMARY KEY, security_epoch INTEGER NOT NULL)"
    )
    s_users._conn().execute("INSERT INTO users (id, security_epoch) VALUES ('u_ep', 4)")
    s_users._conn().commit()
    eid_ep = s_users.start_enrollment("u_ep", "JBSWY3DPEHPK3PXP")
    s_users.confirm_enrollment("u_ep", ["1111-2222"], expected_enrollment_id=eid_ep)
    eid_orphan = s_users.start_enrollment("u_orphan", "JBSWY3DPEHPK3PXP")
    s_users.confirm_enrollment("u_orphan", ["3333-4444"], expected_enrollment_id=eid_orphan)

    assert s_users.recover_confirmed_enrollment("u_ep", eid_ep) == (
        "JBSWY3DPEHPK3PXP",
        ["1111-2222"],
        4,
    )
    assert s_users.recover_confirmed_enrollment("u_orphan", eid_orphan) == (
        "JBSWY3DPEHPK3PXP",
        ["3333-4444"],
        0,
    )

    s_users._conn().execute(
        "UPDATE mfa SET recovery_handoff_sealed = 'v2:A' WHERE user_id = 'u_orphan'"
    )
    s_users._conn().commit()
    assert s_users.recover_confirmed_enrollment("u_orphan", eid_orphan) is None

    s_users._conn().execute(
        "UPDATE mfa SET recovery_handoff_expires_at = 'not-int' WHERE user_id = 'u_ep'"
    )
    s_users._conn().commit()
    with pytest.raises(ValueError):
        s_users.recover_confirmed_enrollment("u_ep", eid_ep)

    s_users._conn().execute(
        "UPDATE mfa SET recovery_handoff_expires_at = ?, recovery_handoff_sealed = ? "
        "WHERE user_id = 'u_ep'",
        (int(time.time()) + 300, _seal("not-json")),
    )
    s_users._conn().commit()
    with pytest.raises(ValueError):
        s_users.recover_confirmed_enrollment("u_ep", eid_ep)


def test_secret_is_sealed_in_the_database() -> None:
    """Persisted TOTP secrets are stored sealed rather than in plaintext."""
    s = _store()
    eid = s.start_enrollment("u1", "SECRETSECRET")
    s.confirm_enrollment("u1", [], expected_enrollment_id=eid)
    row = s._conn().execute("SELECT secret_sealed FROM mfa WHERE user_id = 'u1'").fetchone()
    assert "SECRETSECRET" not in row["secret_sealed"]  # stored sealed, not raw


def test_recovery_codes_are_one_time() -> None:
    """Recovery codes are single-use, accept legacy digests, regenerate, and roll back cleanly."""
    s = _store()
    eid = s.start_enrollment("u1", "SECRETSECRET")
    s.confirm_enrollment("u1", ["aaaa-bbbb", "cccc-dddd"], expected_enrollment_id=eid)
    assert s.consume_recovery("u1", "aaaa-bbbb") is True
    assert s.consume_recovery("u1", "aaaa-bbbb") is False  # already spent
    assert s.consume_recovery("u1", "nope-nope") is False  # unknown code

    legacy_hashes = json.dumps([_legacy_hash_code("first-old"), _legacy_hash_code("second-old")])
    s._conn().execute(
        "INSERT INTO mfa (user_id, secret_sealed, secret_version, enabled, recovery_json) "
        "VALUES ('u_legacy', ?, 2, 1, ?)",
        (_seal("JBSWY3DPEHPK3PXP"), legacy_hashes),
    )
    s._conn().commit()
    assert s.consume_recovery("u_legacy", "second-old") is True
    assert s.consume_recovery("u_legacy", "missing-old") is False

    with pytest.raises(ValueError, match="MFA is not enabled"):
        s.regenerate_recovery_codes("no-such-user", ["new1-code"])

    def _failing_regen_hook(_conn: sqlite3.Connection, _epoch: int | None) -> None:
        """Fail regeneration inside the transaction before commit."""
        raise RuntimeError("regen-hook-abort")

    seen_epochs: list[int | None] = []

    def _recording_regen_hook(conn: sqlite3.Connection, epoch: int | None) -> None:
        """Record the transaction state and rotated epoch during regeneration."""
        assert conn.in_transaction
        seen_epochs.append(epoch)

    with pytest.raises(RuntimeError, match="regen-hook-abort"):
        s.regenerate_recovery_codes("u1", ["never-committed"], in_tx_hook=_failing_regen_hook)

    assert (
        s.regenerate_recovery_codes(
            "u1",
            ["regen-1"],
            rotate_sessions=True,
            in_tx_hook=_recording_regen_hook,
        )
        is None
    )
    assert seen_epochs == [None]
    assert s.consume_recovery("u1", "cccc-dddd") is False
    assert s.regenerate_recovery_codes("u1", ["regen-2", "regen-3"]) is None

    s._conn().execute(
        "CREATE TRIGGER abort_consume BEFORE UPDATE ON mfa "
        "BEGIN SELECT RAISE(ABORT, 'abort-consume'); END"
    )
    s._conn().commit()
    try:
        with pytest.raises(sqlite3.IntegrityError, match="abort-consume"):
            s.consume_recovery("u1", "regen-2")
    finally:
        s._conn().execute("DROP TRIGGER abort_consume")
        s._conn().commit()

    s._conn().execute(
        "CREATE TRIGGER rb_consume BEFORE UPDATE ON mfa "
        "BEGIN SELECT RAISE(ROLLBACK, 'rb-consume'); END"
    )
    s._conn().commit()
    try:
        with pytest.raises(sqlite3.IntegrityError, match="rb-consume"):
            s.consume_recovery("u1", "regen-2")
    finally:
        s._conn().execute("DROP TRIGGER rb_consume")
        s._conn().commit()

    assert s.consume_recovery("u1", "regen-2") is True


def test_every_change_ends_the_sessions_before_any_passkey_was_used(tmp_path: Path) -> None:
    """On a new installation nothing but this store has opened the tables of the passkeys yet."""
    path = tmp_path / "auth.db"
    users = UserStore(db_path=path)
    user = users.create_user("new@fluctara.test", "New", "a password of a new account")
    s = MFAStore(db_path=path)
    enrollment = s.start_enrollment(user.id, "SECRETSECRET")
    first = s.confirm_enrollment(
        user.id, ["aaaa-bbbb"], expected_enrollment_id=enrollment, rotate_sessions=True
    )
    second = s.regenerate_recovery_codes(user.id, ["cccc-dddd"], rotate_sessions=True)
    third = s.disable(user.id, rotate_sessions=True)
    assert [first, second, third] == [1, 2, 3]
    assert users.session_epoch(user.id) == 3
    assert not s.is_enabled(user.id)
    s.close()
    users.close()


def test_disable_wipes_everything(tmp_path: Path) -> None:
    """Disabling MFA wipes secrets, supports hooks and rollback guards, and close releases DBs."""
    s = _store()
    eid = s.start_enrollment("u1", "SECRETSECRET")
    s.confirm_enrollment("u1", ["aaaa-bbbb"], expected_enrollment_id=eid)
    s.disable("u1")
    assert not s.is_enabled("u1")
    assert s.active_secret("u1") is None
    assert s.consume_recovery("u1", "aaaa-bbbb") is False

    eid2 = s.start_enrollment("u2", "SECRETSECRET")
    s.confirm_enrollment("u2", ["bbbb-cccc"], expected_enrollment_id=eid2)

    def _failing_disable_hook(_conn: sqlite3.Connection, _epoch: int | None) -> None:
        """Fail after delete so disable rolls back its transaction."""
        raise RuntimeError("disable-hook-abort")

    seen_epochs: list[int | None] = []

    def _recording_disable_hook(conn: sqlite3.Connection, epoch: int | None) -> None:
        """Record the transaction state and rotated epoch during disable."""
        assert conn.in_transaction
        seen_epochs.append(epoch)

    with pytest.raises(RuntimeError, match="disable-hook-abort"):
        s.disable("u2", in_tx_hook=_failing_disable_hook)
    assert s.is_enabled("u2")

    s._conn().execute(
        "CREATE TRIGGER rb_disable BEFORE DELETE ON mfa "
        "BEGIN SELECT RAISE(ROLLBACK, 'rb-disable'); END"
    )
    s._conn().commit()
    try:
        with pytest.raises(sqlite3.IntegrityError, match="rb-disable"):
            s.disable("u2")
    finally:
        s._conn().execute("DROP TRIGGER rb_disable")
        s._conn().commit()
    assert s.is_enabled("u2")

    assert s.disable("u2", rotate_sessions=True, in_tx_hook=_recording_disable_hook) is None
    assert seen_epochs == [None]
    assert not s.is_enabled("u2")

    s.close()
    file_store = MFAStore(db_path=tmp_path / "mfa-close.db")
    file_store.close()
    file_store.close()


def test_a_totp_step_is_accepted_once_and_only_forward() -> None:
    """Each step passes once; challenge jtis and complete_mfa_challenge enforce atomicity."""
    store = _store()
    store.start_enrollment("u", "JBSWY3DPEHPK3PXP")
    assert store.accept_totp_step("u", 100) is True
    assert store.accept_totp_step("u", 100) is False
    assert store.accept_totp_step("u", 99) is False
    assert store.accept_totp_step("u", 101) is True
    assert store.accept_totp_step("nobody", 5) is False

    future_exp = int(time.time()) + 300
    assert store.consume_mfa_challenge("jti-a", "u", future_exp) is True
    assert store.consume_mfa_challenge("jti-a", "u", future_exp) is False

    store._conn().execute(
        "CREATE TRIGGER abort_jti BEFORE INSERT ON mfa_used_challenges "
        "BEGIN SELECT RAISE(ABORT, 'abort-jti'); END"
    )
    store._conn().commit()
    try:
        with pytest.raises(sqlite3.IntegrityError, match="abort-jti"):
            store.consume_mfa_challenge("jti-b", "u", future_exp)
    finally:
        store._conn().execute("DROP TRIGGER abort_jti")
        store._conn().commit()

    store._conn().execute(
        "CREATE TRIGGER rb_jti BEFORE INSERT ON mfa_used_challenges "
        "BEGIN SELECT RAISE(ROLLBACK, 'rb-jti'); END"
    )
    store._conn().commit()
    try:
        with pytest.raises(sqlite3.IntegrityError, match="rb-jti"):
            store.consume_mfa_challenge("jti-c", "u", future_exp)
    finally:
        store._conn().execute("DROP TRIGGER rb_jti")
        store._conn().commit()

    c_store = _store()
    eid = c_store.start_enrollment("u_mfa", "JBSWY3DPEHPK3PXP")
    c_store.confirm_enrollment("u_mfa", ["rec-alpha"], expected_enrollment_id=eid)

    assert c_store.complete_mfa_challenge(
        "u_mfa",
        expected_security_epoch=0,
        challenge_jti="jti-exp",
        challenge_exp=int(time.time()) - 1,
        totp_step=10,
    ) == (False, "challenge_expired")

    assert c_store.complete_mfa_challenge(
        "u_mfa",
        expected_security_epoch=0,
        challenge_jti="jti-keep",
        challenge_exp=future_exp,
    ) == (False, "invalid_code")

    assert c_store.complete_mfa_challenge(
        "u_mfa",
        expected_security_epoch=0,
        challenge_jti="jti-keep",
        challenge_exp=future_exp,
        totp_step=10,
    ) == (True, "ok")

    assert c_store.complete_mfa_challenge(
        "u_mfa",
        expected_security_epoch=0,
        challenge_jti="jti-keep",
        challenge_exp=future_exp,
        totp_step=11,
    ) == (False, "challenge_already_used")

    assert c_store.complete_mfa_challenge(
        "u_mfa",
        expected_security_epoch=0,
        challenge_jti="jti-step-dup",
        challenge_exp=future_exp,
        totp_step=10,
    ) == (False, "invalid_code")

    assert c_store.complete_mfa_challenge(
        "u_mfa",
        expected_security_epoch=0,
        challenge_jti=None,
        challenge_exp=future_exp,
        totp_step=11,
    ) == (True, "ok")

    assert c_store.complete_mfa_challenge(
        "nobody",
        expected_security_epoch=0,
        challenge_jti="jti-nobody",
        challenge_exp=future_exp,
        recovery_code="rec-alpha",
    ) == (False, "invalid_code")

    assert c_store.complete_mfa_challenge(
        "u_mfa",
        expected_security_epoch=0,
        challenge_jti="jti-wrong-rec",
        challenge_exp=future_exp,
        recovery_code="wrong-code",
    ) == (False, "invalid_code")

    assert c_store.complete_mfa_challenge(
        "u_mfa",
        expected_security_epoch=0,
        challenge_jti="jti-ok-rec",
        challenge_exp=future_exp,
        recovery_code="rec-alpha",
    ) == (True, "ok")

    c_store._conn().execute(
        "CREATE TABLE users (id TEXT PRIMARY KEY, security_epoch INTEGER NOT NULL)"
    )
    c_store._conn().execute("INSERT INTO users (id, security_epoch) VALUES ('u_mfa', 2)")
    c_store._conn().commit()

    assert c_store.complete_mfa_challenge(
        "ghost",
        expected_security_epoch=2,
        challenge_jti="jti-ghost",
        challenge_exp=future_exp,
        totp_step=12,
    ) == (False, "epoch_mismatch")

    assert c_store.complete_mfa_challenge(
        "u_mfa",
        expected_security_epoch=1,
        challenge_jti="jti-stale",
        challenge_exp=future_exp,
        totp_step=12,
    ) == (False, "epoch_mismatch")

    assert c_store.complete_mfa_challenge(
        "u_mfa",
        expected_security_epoch=2,
        challenge_jti="jti-ep2",
        challenge_exp=future_exp,
        totp_step=12,
    ) == (True, "ok")

    c_store._conn().execute(
        "CREATE TRIGGER abort_complete BEFORE INSERT ON mfa_used_challenges "
        "BEGIN SELECT RAISE(ABORT, 'abort-complete'); END"
    )
    c_store._conn().commit()
    try:
        with pytest.raises(sqlite3.IntegrityError, match="abort-complete"):
            c_store.complete_mfa_challenge(
                "u_mfa",
                expected_security_epoch=2,
                challenge_jti="jti-abort",
                challenge_exp=future_exp,
                totp_step=13,
            )
    finally:
        c_store._conn().execute("DROP TRIGGER abort_complete")
        c_store._conn().commit()

    c_store._conn().execute(
        "CREATE TRIGGER rb_complete BEFORE INSERT ON mfa_used_challenges "
        "BEGIN SELECT RAISE(ROLLBACK, 'rb-complete'); END"
    )
    c_store._conn().commit()
    try:
        with pytest.raises(sqlite3.IntegrityError, match="rb-complete"):
            c_store.complete_mfa_challenge(
                "u_mfa",
                expected_security_epoch=2,
                challenge_jti="jti-rb",
                challenge_exp=future_exp,
                totp_step=14,
            )
    finally:
        c_store._conn().execute("DROP TRIGGER rb_complete")
        c_store._conn().commit()


def test_schema_upgrade_adds_the_step_column(tmp_path: Path) -> None:
    """A database created before the replay guard gains the column on open."""
    path = tmp_path / "auth.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "CREATE TABLE mfa (user_id TEXT PRIMARY KEY, secret_sealed TEXT, "
            "pending_sealed TEXT, enabled INTEGER NOT NULL DEFAULT 0, "
            "recovery_json TEXT NOT NULL DEFAULT '[]')"
        )
        conn.execute("INSERT INTO mfa (user_id, enabled) VALUES ('old', 1)")
        conn.commit()

    store = MFAStore(db_path=path)

    with closing(sqlite3.connect(path)) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(mfa)")}
    assert "last_totp_step" in columns
    assert store.accept_totp_step("old", 7) is True


def test_the_totp_clock_is_the_current_utc_time() -> None:
    """Codes are checked against aware UTC wall-clock time in production."""
    from fluctara.api.v1.auth import _totp_clock

    before = datetime.now(UTC)
    observed = _totp_clock()
    after = datetime.now(UTC)
    assert observed.tzinfo is UTC
    assert before <= observed <= after


_TOTP = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


def _rotate(monkeypatch: pytest.MonkeyPatch, current: str, previous: str | None) -> None:
    """Configure current and previous auth secrets in the test environment."""
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", current)
    if previous is None:
        monkeypatch.delenv("FLUCTARA_AUTH_SECRET_PREVIOUS", raising=False)
    else:
        monkeypatch.setenv("FLUCTARA_AUTH_SECRET_PREVIOUS", previous)


def test_a_rotated_auth_secret_still_opens_and_reseals_mfa_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rotated auth secret still opens stored MFA secrets and re-seals them."""
    _rotate(monkeypatch, "old-secret", None)
    s = _store()
    eid = s.start_enrollment("u1", _TOTP)
    s.confirm_enrollment("u1", ["aaaa-bbbb"], expected_enrollment_id=eid)
    _rotate(monkeypatch, "new-secret", None)
    assert s.active_secret("u1") is None  # without the previous secret: unreadable
    _rotate(monkeypatch, "new-secret", "older-secret, old-secret")
    assert s.active_secret("u1") == _TOTP
    _rotate(monkeypatch, "new-secret", None)
    assert s.active_secret("u1") == _TOTP  # re-sealed under the current secret on read


def test_a_pending_enrollment_survives_a_rotation_and_is_resealed_on_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pending TOTP secret sealed under the previous secret is re-sealed when read."""
    _rotate(monkeypatch, "old-secret", None)
    s = _store()
    s.start_enrollment("u1", _TOTP)
    eid2 = s.start_enrollment("u2", _TOTP)
    _rotate(monkeypatch, "new-secret", None)
    assert s.pending_enrollment("u2") is None
    _rotate(monkeypatch, "new-secret", "old-secret")
    assert s.pending_secret("u1") == _TOTP
    assert s.pending_enrollment("u2") == (_TOTP, eid2)
    _rotate(monkeypatch, "new-secret", None)
    assert s.pending_secret("u1") == _TOTP
    assert s.pending_enrollment("u2") == (_TOTP, eid2)
    with pytest.raises(ValueError, match="unknown MFA secret column"):
        s._migrate_secret_column("u2", "invalid", _TOTP)


def test_reseal_all_moves_every_row_and_counts_unreadable_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """reseal_all moves every row and counts the ones no secret opens."""
    _rotate(monkeypatch, "old-secret", None)
    s = _store()
    eid = s.start_enrollment("active", _TOTP)
    s.confirm_enrollment("active", [], expected_enrollment_id=eid)
    s.start_enrollment("pending", _TOTP)
    _rotate(monkeypatch, "unknown-secret", None)
    s.start_enrollment("stranded", _TOTP)
    _rotate(monkeypatch, "new-secret", "old-secret")
    assert s.reseal_all() == (2, 1)
    assert s.reseal_all() == (0, 1)  # nothing left to move
    _rotate(monkeypatch, "new-secret", None)
    assert s.active_secret("active") == _TOTP
    assert s.pending_secret("pending") == _TOTP
    assert s.pending_secret("stranded") is None


def test_a_legacy_row_under_a_previous_secret_is_recovered_and_noise_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A legacy row under a previous secret is recovered and noise is refused."""
    _rotate(monkeypatch, "old-secret", None)
    legacy = _seal_legacy(_TOTP)
    s = _store()
    s._conn().execute(
        "INSERT INTO mfa (user_id, secret_sealed, secret_version, enabled, recovery_json) "
        "VALUES ('legacy', ?, 1, 1, '[]')",
        (legacy,),
    )
    _rotate(monkeypatch, "new-secret", "wrong-secret,old-secret")
    assert s.active_secret("legacy") == _TOTP  # the wrong key's noise was not taken
    row = s._conn().execute("SELECT secret_sealed FROM mfa WHERE user_id = 'legacy'").fetchone()
    assert row["secret_sealed"].startswith("v2:")


def test_the_process_store_reseals_after_a_rotation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The process MFA store re-seals every row after a rotation."""
    database = tmp_path / "auth.db"
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(database))
    _rotate(monkeypatch, "old-secret", None)
    s = MFAStore(db_path=database)
    eid = s.start_enrollment("u1", _TOTP)
    s.confirm_enrollment("u1", [], expected_enrollment_id=eid)
    _rotate(monkeypatch, "new-secret", "old-secret")
    provider.reset_user_store()
    try:
        provider.get_mfa_store()
    finally:
        provider.reset_user_store()
    _rotate(monkeypatch, "new-secret", None)
    assert MFAStore(db_path=database).active_secret("u1") == _TOTP


def test_mfa_store_refuses_missing_pending_and_corrupt_v2_payloads(tmp_path: Path) -> None:
    """Confirming without enrollment raises; malformed or short v2 sealed rows return None."""
    import base64
    import sqlite3

    database = tmp_path / "auth.db"
    store = MFAStore(db_path=database)
    with pytest.raises(ValueError, match="no pending enrollment"):
        store.confirm_enrollment("no-such-user", ["CODE-1"], expected_enrollment_id="any-eid")

    short_v2 = "v2:" + base64.urlsafe_b64encode(b"short").decode("ascii")
    with closing(sqlite3.connect(database)) as conn, conn:
        conn.execute(
            "INSERT INTO mfa (user_id, pending_sealed, pending_version, enabled) "
            "VALUES ('bad-b64', 'v2:A', 2, 0)"
        )
        conn.execute(
            "INSERT INTO mfa (user_id, pending_sealed, pending_version, enabled) "
            "VALUES ('short-v2', ?, 2, 0)",
            (short_v2,),
        )
    assert store.pending_secret("bad-b64") is None
    assert store.pending_secret("short-v2") is None
