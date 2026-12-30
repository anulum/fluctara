# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Login attempt guard (per-account lockout)
"""Per-account brute-force lockout.

The per-IP rate limiter does not stop an attacker who spreads guesses for one
account across many IPs. This tracks consecutive failed logins per email and, once
a threshold is crossed, locks that account for a cooldown (which lengthens with
repeated lockouts). A successful login clears the record. The lock is reported with
a generic message + Retry-After so it neither aids account enumeration nor leaks the
remaining time beyond what the client needs.

:mod:`fluctara.platform.attempt_guard` counts the attempts.
"""

from __future__ import annotations

from pathlib import Path

from fluctara.platform.attempt_guard import BASE_LOCKOUT_S as BASE_LOCKOUT_S
from fluctara.platform.attempt_guard import MAX_FAILURES as MAX_FAILURES
from fluctara.platform.attempt_guard import MAX_LOCKOUT_S as MAX_LOCKOUT_S
from fluctara.platform.attempt_guard import AttemptGuard, AttemptTable

_ATTEMPTS = AttemptTable(
    create="""
CREATE TABLE IF NOT EXISTS login_attempts (
    email TEXT PRIMARY KEY,
    failures INTEGER NOT NULL DEFAULT 0,
    lockouts INTEGER NOT NULL DEFAULT 0,
    locked_until REAL NOT NULL DEFAULT 0
)
""",
    read="SELECT failures, lockouts, locked_until FROM login_attempts WHERE email = ?",
    write="""
INSERT INTO login_attempts (email, failures, lockouts, locked_until)
VALUES (?, ?, ?, ?)
ON CONFLICT(email) DO UPDATE SET
    failures = excluded.failures,
    lockouts = excluded.lockouts,
    locked_until = excluded.locked_until
""",
    clear="DELETE FROM login_attempts WHERE email = ?",
)


class LoginGuard(AttemptGuard):
    """SQLite-backed per-account failed-login tracker (shares the auth database)."""

    def __init__(self, db_path: str | Path = ":memory:"):
        """Open the store at ``db_path`` (one shared connection for ``":memory:"``)."""
        super().__init__(_ATTEMPTS, db_path)

    def retry_after(self, email: str) -> int:
        """Seconds until `email` may try again, or 0 if it is not locked."""
        return self._wait(email)

    def claim(self, email: str) -> int:
        """Count an attempt before its password is checked, and say whether it may go ahead.

        Returns 0 when it may, otherwise the Retry-After in seconds. A refused attempt
        changes nothing. After a right password, :meth:`record_success` clears the count;
        after a wrong one, :meth:`retry_after` tells whether this attempt was the last.
        """
        return self._count(email)[0]

    def record_failure(self, email: str) -> int:
        """Register a failed attempt; lock the account if the threshold is hit.

        For a proof that cannot be guessed, such as a passkey assertion; an attempt that
        passed :meth:`claim` is counted already. Returns the Retry-After in seconds of the
        lock that this failure set or found (0 if not locked).
        """
        return self._count(email)[1]

    def record_success(self, email: str) -> None:
        """Clear the record after a successful login."""
        self._clear(email)
