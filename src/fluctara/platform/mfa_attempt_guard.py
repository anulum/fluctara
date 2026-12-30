# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — MFA attempt guard
"""SQLite-backed throttling for MFA code attempts.

Each account has a count of its own for each action, so a lock on one action leaves the
others open. :mod:`fluctara.platform.attempt_guard` counts the attempts.
"""

from __future__ import annotations

from pathlib import Path

from fluctara.platform.attempt_guard import BASE_LOCKOUT_S as BASE_LOCKOUT_S
from fluctara.platform.attempt_guard import MAX_FAILURES as MAX_FAILURES
from fluctara.platform.attempt_guard import MAX_LOCKOUT_S as MAX_LOCKOUT_S
from fluctara.platform.attempt_guard import AttemptGuard, AttemptTable

_ATTEMPTS = AttemptTable(
    create="""
CREATE TABLE IF NOT EXISTS mfa_attempts (
    user_id TEXT NOT NULL,
    action TEXT NOT NULL,
    failures INTEGER NOT NULL DEFAULT 0,
    lockouts INTEGER NOT NULL DEFAULT 0,
    locked_until REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, action)
)
""",
    read=(
        "SELECT failures, lockouts, locked_until FROM mfa_attempts WHERE user_id = ? AND action = ?"
    ),
    write="""
INSERT INTO mfa_attempts (user_id, action, failures, lockouts, locked_until)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(user_id, action) DO UPDATE SET
    failures = excluded.failures,
    lockouts = excluded.lockouts,
    locked_until = excluded.locked_until
""",
    clear="DELETE FROM mfa_attempts WHERE user_id = ? AND action = ?",
)


class MFAAttemptGuard(AttemptGuard):
    """Per-user, per-action MFA failed-code tracker."""

    def __init__(self, db_path: str | Path = ":memory:"):
        """Open the store at ``db_path`` (one shared connection for ``":memory:"``)."""
        super().__init__(_ATTEMPTS, db_path)

    def retry_after(self, user_id: str, action: str) -> int:
        """Return seconds until the MFA action may be retried, or 0."""
        return self._wait(user_id, action)

    def claim(self, user_id: str, action: str) -> int:
        """Count a code before it is checked, and say whether it may be checked.

        Returns 0 when it may, otherwise the Retry-After in seconds. A refused code changes
        nothing. After a right code, :meth:`record_success` clears the count; after a wrong
        one, :meth:`retry_after` tells whether this attempt was the last.
        """
        return self._count(user_id, action)[0]

    def record_success(self, user_id: str, action: str) -> None:
        """Clear a user's failure record for a successful MFA action."""
        self._clear(user_id, action)
