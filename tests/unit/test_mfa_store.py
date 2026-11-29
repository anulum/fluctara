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

import pytest

import fluctara.platform.user_store_provider as provider
from fluctara.platform.mfa_store import MFAStore, _seal, _seal_legacy, _unseal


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
    eid = s.start_enrollment("u1", "SECRETSECRET")
    s.confirm_enrollment("u1", ["aaaa-bbbb", "cccc-dddd"], expected_enrollment_id=eid)
    assert s.is_enabled("u1")
    assert s.active_secret("u1") == "SECRETSECRET"
    assert s.pending_secret("u1") is None  # the pending slot was cleared


def test_secret_is_sealed_in_the_database() -> None:
    s = _store()
    eid = s.start_enrollment("u1", "SECRETSECRET")
    s.confirm_enrollment("u1", [], expected_enrollment_id=eid)
    row = s._conn().execute("SELECT secret_sealed FROM mfa WHERE user_id = 'u1'").fetchone()
    assert "SECRETSECRET" not in row["secret_sealed"]  # stored sealed, not raw


def test_recovery_codes_are_one_time() -> None:
    s = _store()
    eid = s.start_enrollment("u1", "SECRETSECRET")
    s.confirm_enrollment("u1", ["aaaa-bbbb", "cccc-dddd"], expected_enrollment_id=eid)
    assert s.consume_recovery("u1", "aaaa-bbbb") is True
    assert s.consume_recovery("u1", "aaaa-bbbb") is False  # already spent
    assert s.consume_recovery("u1", "nope-nope") is False  # unknown code


def test_disable_wipes_everything() -> None:
    s = _store()
    eid = s.start_enrollment("u1", "SECRETSECRET")
    s.confirm_enrollment("u1", ["aaaa-bbbb"], expected_enrollment_id=eid)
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


_TOTP = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


def _rotate(monkeypatch: pytest.MonkeyPatch, current: str, previous: str | None) -> None:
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
    _rotate(monkeypatch, "new-secret", "old-secret")
    assert s.pending_secret("u1") == _TOTP
    _rotate(monkeypatch, "new-secret", None)
    assert s.pending_secret("u1") == _TOTP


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
    with sqlite3.connect(database) as conn:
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
