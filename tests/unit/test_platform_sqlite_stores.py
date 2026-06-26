# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite-backed platform store tests
"""Regression tests for file-backed platform stores."""

from __future__ import annotations

from pathlib import Path

from fluctara.platform.email_verification_store import EmailVerificationStore
from fluctara.platform.login_guard import LoginGuard
from fluctara.platform.mfa_store import MFAStore
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.store import UserStore


def test_file_backed_auth_stores_create_their_configured_parent(tmp_path: Path) -> None:
    """Auth stores create a missing parent directory before opening SQLite."""
    db_path = tmp_path / "missing" / "auth.db"

    user_store = UserStore(db_path=db_path)
    user = user_store.create_user("new@example.com", "New User", "correct horse battery staple")
    assert user_store.verify_password("new@example.com", "correct horse battery staple") == user

    guard = LoginGuard(db_path=db_path)
    assert guard.record_failure("new@example.com") == 0
    assert guard.retry_after("new@example.com") == 0

    refresh = RefreshTokenStore(db_path=db_path)
    family = refresh.issue(user.id, "raw-refresh-token")
    assert family
    assert refresh.is_active("raw-refresh-token") is True

    mfa = MFAStore(db_path=db_path)
    mfa.start_enrollment(user.id, "JBSWY3DPEHPK3PXP")
    assert mfa.pending_secret(user.id) == "JBSWY3DPEHPK3PXP"

    email_verification = EmailVerificationStore(db_path=db_path)
    issued = email_verification.issue(
        user_id=user.id,
        email=user.email,
        purpose="registration",
    )
    assert issued.raw_token

    assert db_path.exists()
