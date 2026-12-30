# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of the shared count of attempts
"""The guards of one database file count with the same rules and keep their counts apart."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from fluctara.platform.attempt_guard import BASE_LOCKOUT_S, MAX_FAILURES, MAX_LOCKOUT_S
from fluctara.platform.login_guard import LoginGuard
from fluctara.platform.mfa_attempt_guard import MFAAttemptGuard


def test_guards_of_one_file_keep_their_own_counts(tmp_path: Path) -> None:
    """A locked sign-in, a locked action and an open action of one account stand side by side."""
    path = tmp_path / "auth.db"
    sign_in, codes = LoginGuard(path), MFAAttemptGuard(path)
    try:
        for _ in range(MAX_FAILURES):
            assert sign_in.claim("account") == 0
        assert codes.retry_after("account", "verify") == 0
        for _ in range(MAX_FAILURES):
            assert codes.claim("account", "verify") == 0
        assert 0 < codes.retry_after("account", "verify") <= BASE_LOCKOUT_S + 1
        assert codes.claim("account", "disable") == 0

        sign_in.record_success("account")
        assert sign_in.retry_after("account") == 0
        assert codes.retry_after("account", "verify") > 0
    finally:
        sign_in.close()
        codes.close()


def test_the_lock_grows_to_a_day_and_no_longer(tmp_path: Path) -> None:
    """Each lock in a row is twice as long as the one before, up to the longest."""
    path = tmp_path / "auth.db"
    guard = LoginGuard(path)
    waits = []
    try:
        for _ in range(9):
            waits.append(max(guard.record_failure("account") for _ in range(MAX_FAILURES)))
            # The time of the lock passes in the file, as another process would see it.
            with closing(sqlite3.connect(path)) as clock, clock:
                clock.execute("UPDATE login_attempts SET locked_until = 0")
    finally:
        guard.close()
    assert waits[:7] == [BASE_LOCKOUT_S * 2**n for n in range(7)]
    assert waits[7:] == [MAX_LOCKOUT_S] * 2
