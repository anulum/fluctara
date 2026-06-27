# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account recovery service tests
"""Focused tests for account recovery service edge cases."""

from __future__ import annotations

from pathlib import Path

from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.platform.account_recovery_service import (
    PASSWORD_RESET_PURPOSE,
    AccountRecoveryFlow,
)
from fluctara.platform.email_verification_store import EmailVerificationStore
from fluctara.platform.models import User
from fluctara.platform.store import UserStore


class VanishingUserStore(UserStore):
    """User store that simulates account deletion during password replacement."""

    def update_password(self, user_id: str, password: str) -> User | None:
        """Delete the account before delegating to the production update path."""
        self.delete_user(user_id)
        return super().update_password(user_id, password)


def test_confirm_password_reset_handles_user_deletion_race(tmp_path: Path) -> None:
    """A consumed token must not crash if the user disappears before update."""
    auth_db = tmp_path / "auth.db"
    mail_db = tmp_path / "mail.db"
    user_store = VanishingUserStore(auth_db)
    token_store = EmailVerificationStore(auth_db)
    mail_store = SQLiteMailStore(str(mail_db))
    flow = AccountRecoveryFlow(
        user_store=user_store,
        token_store=token_store,
        mail_store=mail_store,
        mail_service=MailService(mail_store),
    )
    user = user_store.create_user(
        "race@example.test",
        "Race User",
        "oldsecret1",
        email_verified=True,
    )
    issued = token_store.issue(
        user_id=user.id,
        email=user.email,
        purpose=PASSWORD_RESET_PURPOSE,
    )

    result = flow.confirm_password_reset(
        email=user.email,
        raw_token=issued.raw_token,
        new_password="newsecret1",
    )

    assert result is None
    assert user_store.get_by_email(user.email) is None
