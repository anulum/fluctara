# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — MFA store tests
"""Sealed-at-rest TOTP secrets, enrollment promotion and recovery codes."""

from __future__ import annotations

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
