# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Login guard tests
"""Per-account lockout: thresholds, escalating cooldown and reset."""

from __future__ import annotations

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
