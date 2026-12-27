# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — MFA Attempt Guard Tests
"""Real SQLite throttling tests for both in-memory and file-backed MFA attempt guards."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from fluctara.platform.mfa_attempt_guard import BASE_LOCKOUT_S, MAX_FAILURES, MFAAttemptGuard


def test_in_memory_guard_throttles_escalates_and_clears_failures() -> None:
    """In-memory MFAAttemptGuard tracks failures, locks after MAX_FAILURES and clears on success."""
    guard = MFAAttemptGuard(":memory:")
    assert guard.retry_after("user-1", "login") == 0

    for _ in range(MAX_FAILURES - 1):
        assert guard.claim("user-1", "login") == 0
        assert guard.retry_after("user-1", "login") == 0

    assert guard.claim("user-1", "login") == 0  # the last one that is checked
    assert 0 < guard.retry_after("user-1", "login") <= BASE_LOCKOUT_S + 1
    assert 0 < guard.claim("user-1", "login") <= BASE_LOCKOUT_S + 1
    assert guard.retry_after("user-1", "disable") == 0

    guard.record_success("user-1", "login")
    assert guard.retry_after("user-1", "login") == 0


def test_file_backed_guard_persists_lockout_across_reopen(tmp_path: Path) -> None:
    """File-backed MFAAttemptGuard persists an active lockout across store instances."""
    db_path = tmp_path / "mfa-attempts.db"
    first = MFAAttemptGuard(db_path)
    for _ in range(MAX_FAILURES):
        first.claim("user-2", "login")
    assert first.retry_after("user-2", "login") > 0

    reopened = MFAAttemptGuard(db_path)
    assert reopened.retry_after("user-2", "login") > 0
    reopened.record_success("user-2", "login")
    assert reopened.retry_after("user-2", "login") == 0


@pytest.mark.parametrize("stored", [True, False], ids=["file", "memory"])
def test_codes_that_arrive_together_share_one_limit(tmp_path: Path, stored: bool) -> None:
    """Of many codes sent at once no more are checked than of codes sent one by one."""
    guard = MFAAttemptGuard(tmp_path / "mfa-attempts.db" if stored else ":memory:")
    start = Barrier(4 * MAX_FAILURES)

    def attempt(_: int) -> int:
        start.wait(120)
        return guard.claim("user-3", "verify")

    with ThreadPoolExecutor(start.parties) as pool:
        waits = list(pool.map(attempt, range(start.parties)))
    assert waits.count(0) == MAX_FAILURES
    assert guard.retry_after("user-3", "verify") > 0
    assert guard.claim("user-3", "disable") == 0
    guard.close()
