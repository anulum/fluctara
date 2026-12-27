# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Login guard tests
"""Per-account lockout: thresholds, escalating cooldown and reset."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

import pytest

from fluctara.platform.login_guard import BASE_LOCKOUT_S, MAX_FAILURES, LoginGuard


def _guard() -> LoginGuard:
    return LoginGuard(db_path=":memory:")


def test_below_threshold_is_not_locked() -> None:
    g = _guard()
    for _ in range(MAX_FAILURES - 1):
        assert g.record_failure("a@b.c") == 0
    assert g.retry_after("a@b.c") == 0


def test_locks_at_the_threshold() -> None:
    g = _guard()
    retry = 0
    for _ in range(MAX_FAILURES):
        retry = g.record_failure("a@b.c")
    assert retry >= BASE_LOCKOUT_S - 1
    assert g.retry_after("a@b.c") > 0


def test_unknown_account_has_no_retry() -> None:
    assert _guard().retry_after("nobody@b.c") == 0


def test_success_clears_the_record() -> None:
    g = _guard()
    for _ in range(MAX_FAILURES - 1):
        g.record_failure("a@b.c")
    g.record_success("a@b.c")
    # The streak is gone — a fresh failure does not immediately re-lock.
    assert g.record_failure("a@b.c") == 0
    assert g.retry_after("a@b.c") == 0


def test_cooldown_escalates_on_repeated_lockouts() -> None:
    g = _guard()

    def lock() -> int:
        retry = 0
        for _ in range(MAX_FAILURES):
            retry = g.record_failure("a@b.c")
        # Clear the lock window so the next streak can lock again.
        g._conn().execute("UPDATE login_attempts SET locked_until = 0")
        g._conn().commit()
        return retry

    first = lock()
    second = lock()
    assert second > first  # the second lock-out is longer than the first


def test_accounts_are_independent() -> None:
    g = _guard()
    for _ in range(MAX_FAILURES):
        g.record_failure("victim@b.c")
    assert g.retry_after("victim@b.c") > 0
    assert g.retry_after("other@b.c") == 0


def _record(path: Path) -> tuple[int, int, float]:
    """Read the stored failures, lock-outs and end of the lock of the one account."""
    with closing(sqlite3.connect(path)) as conn:
        row = conn.execute("SELECT failures, lockouts, locked_until FROM login_attempts").fetchone()
    return int(row[0]), int(row[1]), float(row[2])


def test_the_limit_admits_no_attempt_after_the_last() -> None:
    """Attempts are counted before the password is known to be wrong."""
    g = _guard()
    assert [g.claim("a@b.c") for _ in range(MAX_FAILURES)] == [0] * MAX_FAILURES
    assert 0 < g.claim("a@b.c") <= BASE_LOCKOUT_S + 1


def test_a_right_password_clears_the_attempt_that_would_have_locked() -> None:
    g = _guard()
    for _ in range(MAX_FAILURES):
        g.claim("a@b.c")
    g.record_success("a@b.c")
    assert g.retry_after("a@b.c") == 0
    assert g.claim("a@b.c") == 0


def test_a_failure_that_arrives_during_a_lock_leaves_it_as_it_is(tmp_path: Path) -> None:
    """A request that was under way when the lock began must not end it."""
    path = tmp_path / "auth.db"
    g = LoginGuard(path)
    for _ in range(MAX_FAILURES):
        g.record_failure("a@b.c")
    locked = _record(path)
    assert g.record_failure("a@b.c") > 0
    assert g.claim("a@b.c") > 0
    assert _record(path) == locked
    assert g.retry_after("a@b.c") > 0
    g.close()


@pytest.mark.parametrize("stored", [True, False], ids=["file", "memory"])
def test_attempts_that_arrive_together_share_one_limit(tmp_path: Path, stored: bool) -> None:
    g = LoginGuard(tmp_path / "auth.db" if stored else ":memory:")
    start = Barrier(4 * MAX_FAILURES)

    def attempt(_: int) -> int:
        start.wait(120)
        return g.claim("a@b.c")

    with ThreadPoolExecutor(start.parties) as pool:
        waits = list(pool.map(attempt, range(start.parties)))
    assert waits.count(0) == MAX_FAILURES
    assert g.retry_after("a@b.c") > 0
    g.close()
