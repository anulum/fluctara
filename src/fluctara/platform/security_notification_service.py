# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Security notification service
"""Security notification orchestration through the durable mail outbox."""

from __future__ import annotations

import os
from typing import Any

from fluctara.mail.bootstrap import (
    ensure_security_login_alert_mail_contract,
    ensure_security_mfa_mail_contracts,
    ensure_security_passkey_recovered_mail_contract,
    ensure_security_passkey_removed_mail_contract,
    ensure_security_password_changed_mail_contract,
)
from fluctara.mail.models import MailQueueRequest
from fluctara.mail.service import MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.platform.models import User


class SecurityNotificationFlow:
    """Queue mandatory security notices without direct transport access."""

    def __init__(
        self,
        *,
        mail_store: SQLiteMailStore,
        mail_service: MailService,
    ) -> None:
        """Wire the flow to the mail store and the mail service."""
        self._mail_store = mail_store
        self._mail_service = mail_service

    def queue_password_changed(
        self,
        *,
        user: User,
        event_id: str,
        reason: str,
    ) -> dict[str, Any]:
        """Queue a password-changed notice for a completed credential change.

        Parameters
        ----------
        user : User
            Account whose password was changed.
        event_id : str
            Stable domain event identifier used for outbox idempotency.
        reason : str
            Machine-readable reason, for example ``"password_reset"``.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row.
        """
        ensure_security_password_changed_mail_contract(self._mail_store)
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="security.password_changed",
                message_class="security",
                sender_role="security",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={"support_email": _support_email()},
                idempotency_key=f"security.password_changed:{event_id}",
                metadata={
                    "flow": "account_security",
                    "reason": reason,
                    "event_id": event_id,
                    "contains_marketing": False,
                },
            )
        )

    def queue_mfa_enabled(
        self,
        *,
        user: User,
        event_id: str,
    ) -> dict[str, Any]:
        """Queue a mandatory notice after MFA is enabled for an account.

        Parameters
        ----------
        user : User
            Account whose MFA requirement was enabled.
        event_id : str
            Stable transition identifier used for outbox idempotency.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row.
        """
        return self._queue_mfa_transition(
            user=user,
            template_key="security.mfa_enabled",
            event_id=event_id,
            transition="enabled",
        )

    def queue_mfa_disabled(
        self,
        *,
        user: User,
        event_id: str,
    ) -> dict[str, Any]:
        """Queue a mandatory notice after MFA is disabled for an account.

        Parameters
        ----------
        user : User
            Account whose MFA requirement was disabled.
        event_id : str
            Stable transition identifier used for outbox idempotency.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row.
        """
        return self._queue_mfa_transition(
            user=user,
            template_key="security.mfa_disabled",
            event_id=event_id,
            transition="disabled",
        )

    def queue_mfa_recovery_codes_regenerated(
        self,
        *,
        user: User,
        event_id: str,
    ) -> dict[str, Any]:
        """Queue a mandatory notice after MFA recovery codes are regenerated.

        Parameters
        ----------
        user : User
            Account whose MFA recovery codes were replaced.
        event_id : str
            Stable transition identifier used for outbox idempotency.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row.
        """
        return self._queue_mfa_transition(
            user=user,
            template_key="security.mfa_recovery_codes_regenerated",
            event_id=event_id,
            transition="recovery_codes_regenerated",
        )

    def queue_passkey_removed(
        self,
        *,
        user: User,
        event_id: str,
    ) -> dict[str, Any]:
        """Queue a mandatory security notice after a passkey is removed.

        Parameters
        ----------
        user : User
            Account whose passkey was removed.
        event_id : str
            Stable domain event identifier used for outbox idempotency.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row.
        """
        ensure_security_passkey_removed_mail_contract(self._mail_store)
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="security.passkey_removed",
                message_class="security",
                sender_role="security",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={"support_email": _support_email()},
                idempotency_key=f"security.passkey_removed:{event_id}",
                metadata={
                    "flow": "account_security",
                    "transition": "passkey_removed",
                    "event_id": event_id,
                    "contains_marketing": False,
                },
            )
        )

    def queue_login_alert(
        self,
        *,
        user: User,
        event_id: str,
        mfa_satisfied: bool,
    ) -> dict[str, Any]:
        """Queue a mandatory notice after a real login session is issued.

        Parameters
        ----------
        user : User
            Account that received a new authenticated session.
        event_id : str
            Stable login event identifier used for outbox idempotency.
        mfa_satisfied : bool
            Whether the issued session followed successful MFA verification.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row.
        """
        ensure_security_login_alert_mail_contract(self._mail_store)
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="security.login_alert",
                message_class="security",
                sender_role="security",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={"support_email": _support_email()},
                idempotency_key=f"security.login_alert:{event_id}",
                metadata={
                    "flow": "account_security",
                    "event": "login_session_issued",
                    "event_id": event_id,
                    "mfa_satisfied": mfa_satisfied,
                    "contains_marketing": False,
                },
            )
        )

    def _queue_mfa_transition(
        self,
        *,
        user: User,
        template_key: str,
        event_id: str,
        transition: str,
    ) -> dict[str, Any]:
        ensure_security_mfa_mail_contracts(self._mail_store)
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key=template_key,
                message_class="security",
                sender_role="security",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={"support_email": _support_email()},
                idempotency_key=f"{template_key}:{event_id}",
                metadata={
                    "flow": "account_security",
                    "event": "mfa_transition",
                    "transition": transition,
                    "event_id": event_id,
                    "contains_marketing": False,
                },
            )
        )

    def queue_passkey_recovered(
        self,
        *,
        user: User,
        event_id: str,
    ) -> dict[str, Any]:
        """Queue a mandatory security alert after verified-email passkey recovery.

        Parameters
        ----------
        user : User
            Account whose passkey recovery succeeded.
        event_id : str
            Stable recovery event identifier used for outbox idempotency.

        Returns
        -------
        dict[str, Any]
            Persisted outbox row.
        """
        ensure_security_passkey_recovered_mail_contract(self._mail_store)
        return self._mail_service.queue_template(
            MailQueueRequest(
                template_key="security.passkey_recovered",
                message_class="security",
                sender_role="security",
                to_email=user.email,
                user_id=user.id,
                locale="en",
                variables={"support_email": _support_email()},
                idempotency_key=f"security.passkey_recovered:{event_id}",
                metadata={
                    "flow": "account_security",
                    "reason": "passkey_recovery",
                    "event_id": event_id,
                    "contains_marketing": False,
                },
            )
        )


def _support_email() -> str:
    return os.environ.get("FLUCTARA_MAIL_SUPPORT", "support@fluctara.com")
