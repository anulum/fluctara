# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account recovery service
"""Password reset orchestration across auth tokens and durable mail outbox."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from fluctara.mail.bootstrap import ensure_account_recovery_mail_contract
from fluctara.mail.models import MailQueueRequest
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.platform.email_verification_store import EmailVerificationStore
from fluctara.platform.models import User
from fluctara.platform.store import UserStore

PASSWORD_RESET_TTL_SECONDS = 60 * 60
# Token purpose label used in stored audit rows and API policy, not a secret.
PASSWORD_RESET_PURPOSE = "password_reset"  # nosec B105
_RECENT_RESET_WINDOW_SECONDS = 15 * 60
_MAX_RESETS_PER_HOUR = 3


@dataclass(frozen=True)
class PasswordResetConfirmation:
    """Result of a successful password reset confirmation."""

    user: User
    token_id: str


class AccountRecoveryFlow:
    """Coordinate non-enumerating password reset requests and confirmations."""

    def __init__(
        self,
        *,
        user_store: UserStore,
        token_store: EmailVerificationStore,
        mail_store: SQLiteMailStore,
        mail_service: MailService,
    ) -> None:
        """Wire the flow to the user, token and mail stores and the mail service."""
        self._user_store = user_store
        self._token_store = token_store
        self._mail_store = mail_store
        self._mail_service = mail_service

    def request_password_reset(self, *, email: str) -> None:
        """Queue password reset mail when safe without revealing accounts."""
        user = self._user_store.get_by_email(email)
        if user is None or user.email_verified_at is None:
            return
        now = datetime.now(UTC)
        if self._token_store.has_recent_issue(
            user_id=user.id,
            email=user.email,
            purpose=PASSWORD_RESET_PURPOSE,
            since=now - timedelta(seconds=_RECENT_RESET_WINDOW_SECONDS),
        ):
            return
        if (
            self._token_store.issue_count_since(
                user_id=user.id,
                email=user.email,
                purpose=PASSWORD_RESET_PURPOSE,
                since=now - timedelta(hours=1),
            )
            >= _MAX_RESETS_PER_HOUR
        ):
            return
        self._issue_and_queue(user)

    def confirm_password_reset(
        self,
        *,
        email: str,
        raw_token: str,
        new_password: str,
    ) -> PasswordResetConfirmation | None:
        """Consume a reset token once and replace the account password."""
        user = self._user_store.get_by_email(email)
        if user is None or user.email_verified_at is None:
            return None
        consumed = self._token_store.consume(
            raw_token=raw_token,
            user_id=user.id,
            email=user.email,
            purpose=PASSWORD_RESET_PURPOSE,
        )
        if consumed is None:
            return None
        updated = self._user_store.update_password(user.id, new_password)
        if updated is None:
            return None
        return PasswordResetConfirmation(user=updated, token_id=consumed.id)

    def _issue_and_queue(self, user: User) -> dict[str, Any]:
        ensure_account_recovery_mail_contract(self._mail_store)
        issued = self._token_store.issue(
            user_id=user.id,
            email=user.email,
            purpose=PASSWORD_RESET_PURPOSE,
            ttl_seconds=PASSWORD_RESET_TTL_SECONDS,
        )
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="account.password_reset",
                message_class="account",
                sender_role="no-reply",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={"reset_url": _reset_url(user.email, issued.raw_token)},
                idempotency_key=f"account.password_reset:{issued.id}",
                metadata={
                    "flow": "password_reset",
                    "token_id": issued.id,
                    "expires_at": issued.expires_at,
                    "contains_marketing": False,
                },
            )
        )


def _reset_url(email: str, raw_token: str) -> str:
    base_url = os.environ.get("FLUCTARA_APP_BASE_URL", "https://app.fluctara.com").rstrip("/")
    return f"{base_url}/reset-password?{urlencode({'email': email, 'token': raw_token})}"
