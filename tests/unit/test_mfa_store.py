# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — MFA store tests
"""Sealed-at-rest TOTP secrets, enrollment promotion and recovery codes."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from fluctara.platform.mfa_store import MFAStore, _seal, _unseal


def _store() -> MFAStore:
    return MFAStore(db_path=":memory:")


def test_seal_roundtrips_and_does_not_store_plaintext() -> None:
    sealed = _seal("JBSWY3DPEHPK3PXP")
    assert _unseal(sealed) == "JBSWY3DPEHPK3PXP"
    assert "JBSWY3DPEHPK3PXP" not in sealed  # the plaintext is never in the blob


def test_unseal_rejects_malformed() -> None:
    assert _unseal("not-sealed") is None
    assert _unseal("zz:zz") is None


def test_enrollment_is_pending_until_confirmed() -> None:
    s = _store()
    s.start_enrollment("u1", "SECRETSECRET")
    assert s.pending_secret("u1") == "SECRETSECRET"
    assert not s.is_enabled("u1")  # not active yet
    assert s.active_secret("u1") is None


def test_confirm_promotes_pending_to_active() -> None:
    s = _store()
    s.start_enrollment("u1", "SECRETSECRET")
    s.confirm_enrollment("u1", ["aaaa-bbbb", "cccc-dddd"])
    assert s.is_enabled("u1")
    assert s.active_secret("u1") == "SECRETSECRET"
    assert s.pending_secret("u1") is None  # the pending slot was cleared


def test_secret_is_sealed_in_the_database() -> None:
    s = _store()
    s.start_enrollment("u1", "SECRETSECRET")
    s.confirm_enrollment("u1", [])
    row = s._conn().execute("SELECT secret_sealed FROM mfa WHERE user_id = 'u1'").fetchone()
    assert "SECRETSECRET" not in row["secret_sealed"]  # stored sealed, not raw


def test_recovery_codes_are_one_time() -> None:
    s = _store()
    s.start_enrollment("u1", "SECRETSECRET")
    s.confirm_enrollment("u1", ["aaaa-bbbb", "cccc-dddd"])
    assert s.consume_recovery("u1", "aaaa-bbbb") is True
    assert s.consume_recovery("u1", "aaaa-bbbb") is False  # already spent
    assert s.consume_recovery("u1", "nope-nope") is False  # unknown code


def test_disable_wipes_everything() -> None:
    s = _store()
    s.start_enrollment("u1", "SECRETSECRET")
    s.confirm_enrollment("u1", ["aaaa-bbbb"])
    s.disable("u1")
    assert not s.is_enabled("u1")
    assert s.active_secret("u1") is None
    assert s.consume_recovery("u1", "aaaa-bbbb") is False


def test_a_totp_step_is_accepted_once_and_only_forward() -> None:
    """Each step passes once; repeats and older steps are refused; later steps pass."""
    store = _store()
    store.start_enrollment("u", "JBSWY3DPEHPK3PXP")
    assert store.accept_totp_step("u", 100) is True
    assert store.accept_totp_step("u", 100) is False
    assert store.accept_totp_step("u", 99) is False
    assert store.accept_totp_step("u", 101) is True
    assert store.accept_totp_step("nobody", 5) is False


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
