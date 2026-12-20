# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Email verification service
"""Registration email verification orchestration across auth and mail stores."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from fluctara.mail.bootstrap import ensure_account_verification_mail_contract
from fluctara.mail.models import MailQueueRequest
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.platform.email_verification_store import (
    DEFAULT_EMAIL_VERIFICATION_TTL_SECONDS,
    EmailVerificationStore,
)
from fluctara.platform.models import User
from fluctara.platform.store import UserStore

_REGISTRATION_PURPOSE = "registration"
_RECENT_RESEND_WINDOW_SECONDS = 15 * 60
_MAX_RESENDS_PER_HOUR = 3


@dataclass(frozen=True)
class RegistrationVerificationResult:
    """Result of creating an unverified user and queueing verification mail."""

    user: User
    queued_mail: dict[str, Any]


class EmailVerificationFlow:
    """Coordinate account verification state, tokens, and durable mail outbox."""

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

    def register_user(
        self,
        *,
        email: str,
        display_name: str,
        password: str,
    ) -> RegistrationVerificationResult:
        """Create an unverified user and queue the registration email."""
        user = self._user_store.create_user(
            email,
            display_name,
            password,
            email_verified=False,
        )
        queued = self._issue_and_queue(user)
        return RegistrationVerificationResult(user=user, queued_mail=queued)

    def register_passkey_user(
        self,
        *,
        user_id: str,
        email: str,
        display_name: str,
        preferences: dict[str, Any] | None = None,
        tenant_profile: str | None = None,
    ) -> RegistrationVerificationResult:
        """Create an unverified passkey-only user and queue registration mail.

        Parameters
        ----------
        user_id : str
            Pre-allocated user handle bound to the passkey attestation.
        email : str
            Account email address.
        display_name : str
            Account display name.
        preferences : dict[str, Any] | None
            Initial account preferences dictionary.
            Optional.
        tenant_profile : str | None
            Tenant details associated with passkey enrolment.

        Returns
        -------
        RegistrationVerificationResult
            Created passwordless user and queued verification mail row.
        """
        user = self._user_store.create_passkey_user(
            email,
            display_name,
            user_id=user_id,
            email_verified=False,
            preferences=preferences,
            tenant_profile=tenant_profile,
        )
        queued = self._issue_and_queue(user)
        return RegistrationVerificationResult(user=user, queued_mail=queued)

    def verify(self, *, email: str, raw_token: str) -> bool:
        """Consume a registration token and mark the account email verified."""
        user = self._user_store.get_by_email(email)
        if user is None:
            return False
        consumed = self._token_store.consume(
            raw_token=raw_token,
            user_id=user.id,
            email=user.email,
            purpose=_REGISTRATION_PURPOSE,
        )
        if consumed is None:
            return False
        return self._user_store.mark_email_verified(user.id) is not None

    def resend(self, *, email: str) -> None:
        """Queue a verification email when appropriate without revealing accounts."""
        user = self._user_store.get_by_email(email)
        if user is None or user.email_verified_at is not None:
            return
        now = datetime.now(UTC)
        if self._token_store.has_recent_issue(
            user_id=user.id,
            email=user.email,
            purpose=_REGISTRATION_PURPOSE,
            since=now - timedelta(seconds=_RECENT_RESEND_WINDOW_SECONDS),
        ):
            return
        if (
            self._token_store.issue_count_since(
                user_id=user.id,
                email=user.email,
                purpose=_REGISTRATION_PURPOSE,
                since=now - timedelta(hours=1),
            )
            >= _MAX_RESENDS_PER_HOUR
        ):
            return
        self._issue_and_queue(user)

    def _issue_and_queue(self, user: User) -> dict[str, Any]:
        ensure_account_verification_mail_contract(self._mail_store)
        issued = self._token_store.issue(
            user_id=user.id,
            email=user.email,
            purpose=_REGISTRATION_PURPOSE,
            ttl_seconds=DEFAULT_EMAIL_VERIFICATION_TTL_SECONDS,
        )
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="account",
                sender_role="no-reply",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={"verification_url": _verification_url(user.email, issued.raw_token)},
                idempotency_key=f"account.email_verification:{issued.id}",
                metadata={
                    "flow": "registration",
                    "token_id": issued.id,
                    "expires_at": issued.expires_at,
                    "contains_marketing": False,
                },
            )
        )


def _verification_url(email: str, raw_token: str) -> str:
    base_url = os.environ.get("FLUCTARA_APP_BASE_URL", "https://app.fluctara.com").rstrip("/")
    return f"{base_url}/verify-email?{urlencode({'email': email, 'token': raw_token})}"
