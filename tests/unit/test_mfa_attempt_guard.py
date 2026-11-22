# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — MFA Attempt Guard Tests
"""Real SQLite throttling tests for both in-memory and file-backed MFA attempt guards."""

from __future__ import annotations

from pathlib import Path

from fluctara.platform.mfa_attempt_guard import BASE_LOCKOUT_S, MAX_FAILURES, MFAAttemptGuard


def test_in_memory_guard_throttles_escalates_and_clears_failures() -> None:
    """In-memory MFAAttemptGuard tracks failures, locks after MAX_FAILURES and clears on success."""
    guard = MFAAttemptGuard(":memory:")
    assert guard.retry_after("user-1", "login") == 0

    for _ in range(MAX_FAILURES - 1):
        assert guard.record_failure("user-1", "login") == 0
        assert guard.retry_after("user-1", "login") == 0

    lockout = guard.record_failure("user-1", "login")
    assert lockout == BASE_LOCKOUT_S
    assert guard.retry_after("user-1", "login") > 0
    assert guard.retry_after("user-1", "disable") == 0

    guard.record_success("user-1", "login")
    assert guard.retry_after("user-1", "login") == 0


def test_file_backed_guard_persists_lockout_across_reopen(tmp_path: Path) -> None:
    """File-backed MFAAttemptGuard persists an active lockout across store instances."""
    db_path = tmp_path / "mfa-attempts.db"
    first = MFAAttemptGuard(db_path)
    for _ in range(MAX_FAILURES):
        first.record_failure("user-2", "login")
    assert first.retry_after("user-2", "login") > 0

    reopened = MFAAttemptGuard(db_path)
    assert reopened.retry_after("user-2", "login") > 0
    reopened.record_success("user-2", "login")
    assert reopened.retry_after("user-2", "login") == 0
