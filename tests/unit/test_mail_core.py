# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Mail Core
"""Real-path tests for the durable mail store, policy layer, and sink transport."""

from __future__ import annotations

import os
import smtplib
import sqlite3
import ssl
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pytest

from fluctara.mail.delivery import MailDeliveryWorker
from fluctara.mail.policy import MailPolicy, MailPolicyViolation
from fluctara.mail.provider import (
    get_inbound_mail_service,
    get_inbound_mail_store,
    get_mail_service,
    get_mail_store,
    get_mail_transport,
    reset_mail_provider,
    service_mail_cleanup,
)
from fluctara.mail.retry import MailRetryPolicy
from fluctara.mail.service import MailQueueRequest, MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.mail.transport import (
    MailTransportResult,
    PermanentMailDeliveryError,
    SinkMailTransport,
    SMTPCredentials,
    SMTPMailTransport,
    SMTPMailTransportConfig,
    TransientMailDeliveryError,
    build_mail_transport,
)


class FailingTransport:
    """Transport that raises a transient failure to exercise retry scheduling."""

    def deliver(self, message: Mapping[str, Any]) -> MailTransportResult:
        """Raise a transient delivery error after receiving the real outbox row."""
        raise TransientMailDeliveryError(f"provider unavailable for {message['id']}")


class PermanentlyFailingTransport:
    """Transport that raises a permanent failure to exercise dead-lettering."""

    def deliver(self, message: Mapping[str, Any]) -> MailTransportResult:
        """Raise a permanent delivery error after receiving the real outbox row."""
        raise PermanentMailDeliveryError(f"mailbox rejected {message['id']}")


class UnexpectedlyFailingTransport:
    """Transport that raises a non-delivery error to exercise poison-row safety."""

    def deliver(self, message: Mapping[str, Any]) -> MailTransportResult:
        """Raise an unexpected, non-classified error (e.g. a malformed row)."""
        raise ValueError(f"malformed outbox row {message['id']}")


class RecordingSMTPClient:
    """Protocol-compatible SMTP client that records STARTTLS/send behaviour."""

    instances: list[RecordingSMTPClient] = []

    def __init__(self, host: str, port: int, *, timeout: float) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.calls: list[str] = []
        self.messages: list[EmailMessage] = []
        self.starttls_context: ssl.SSLContext | None = None
        RecordingSMTPClient.instances.append(self)

    def __enter__(self) -> RecordingSMTPClient:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.calls.append("quit")

    def ehlo(self) -> tuple[int, bytes]:
        self.calls.append("ehlo")
        return 250, b"mail.webhouse.sk"

    def starttls(self, *, context: ssl.SSLContext) -> tuple[int, bytes]:
        self.calls.append("starttls")
        self.starttls_context = context
        return 220, b"ready"

    def login(self, username: str, password: str) -> tuple[int, bytes]:
        self.calls.append(f"login:{username}:{password}")
        return 235, b"authenticated"

    def send_message(self, message: EmailMessage) -> dict[str, tuple[int, bytes]]:
        self.calls.append("send_message")
        self.messages.append(message)
        return {}


class FailingSMTPClient(RecordingSMTPClient):
    """SMTP client that raises an authentication error with sensitive detail."""

    def login(self, username: str, password: str) -> tuple[int, bytes]:
        self.calls.append(f"login:{username}:{password}")
        detail = (f"bad credentials for {username} with {password} ".encode()) * 20
        raise smtplib.SMTPAuthenticationError(535, detail)


class RefusingSMTPClient(RecordingSMTPClient):
    """SMTP client that refuses one recipient after authentication."""

    def send_message(self, message: EmailMessage) -> dict[str, tuple[int, bytes]]:
        self.calls.append("send_message")
        self.messages.append(message)
        return {str(message["To"]): (550, b"mailbox unavailable")}


class DisconnectingSMTPClient(RecordingSMTPClient):
    """SMTP client that drops the connection — a transient, retryable failure."""

    def send_message(self, message: EmailMessage) -> dict[str, tuple[int, bytes]]:
        self.calls.append("send_message")
        raise smtplib.SMTPServerDisconnected("connection dropped mid-delivery")


class AllRecipientsRefusedSMTPClient(RecordingSMTPClient):
    """SMTP client that hard-rejects every recipient, as real smtplib does.

    Unlike ``RefusingSMTPClient`` (which returns a refused dict), real smtplib
    raises ``SMTPRecipientsRefused`` — which carries no ``smtp_code`` — when all
    recipients are refused. This exercises the permanent-classification path.
    """

    def send_message(self, message: EmailMessage) -> dict[str, tuple[int, bytes]]:
        self.calls.append("send_message")
        raise smtplib.SMTPRecipientsRefused({str(message["To"]): (550, b"mailbox unavailable")})


def _store_with_seeded_identity_and_templates(tmp_path: Path) -> SQLiteMailStore:
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    store.upsert_identity(
        {
            "id": "identity-noreply",
            "role": "no-reply",
            "from_email": "no-reply@fluctara.com",
            "reply_to_email": "support@fluctara.com",
            "display_name": "Fluctara",
            "transport": "sink",
            "active": True,
        }
    )
    store.upsert_identity(
        {
            "id": "identity-updates",
            "role": "updates",
            "from_email": "updates@fluctara.com",
            "reply_to_email": "support@fluctara.com",
            "display_name": "Fluctara Updates",
            "transport": "sink",
            "active": True,
        }
    )
    store.upsert_template(
        {
            "id": "tmpl-verify",
            "key": "account.email_verification",
            "message_class": "account",
            "locale": "en",
            "subject_template": "Confirm your Fluctara account",
            "text_template": "Confirm your account at {verification_url}",
            "html_template": None,
            "required_variables": ["verification_url"],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )
    store.upsert_template(
        {
            "id": "tmpl-marketing",
            "key": "marketing.product_update",
            "message_class": "marketing",
            "locale": "en",
            "subject_template": "Fluctara update",
            "text_template": "New feature: {feature}",
            "html_template": None,
            "required_variables": ["feature"],
            "legal_basis": "explicit_consent",
            "requires_consent": True,
            "requires_unsubscribe": True,
            "approved": True,
            "version": 1,
        }
    )
    return store


def test_service_queues_account_mail_idempotently_with_sendable_body_snapshot(
    tmp_path: Path,
) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    service = MailService(store)
    request = MailQueueRequest(
        template_key="account.email_verification",
        message_class="account",
        sender_role="no-reply",
        to_email="new-user@example.test",
        user_id="user-1",
        locale="en",
        variables={"verification_url": "https://app.fluctara.com/verify/token"},
        idempotency_key="verify:user-1:email",
        metadata={"flow": "registration"},
    )

    first = service.queue_template(request)
    second = service.queue_template(request)

    assert first["id"] == second["id"]
    assert first["status"] == "queued"
    assert first["body_hash"] == second["body_hash"]
    assert first["text_body"] == "Confirm your account at https://app.fluctara.com/verify/token"
    assert first["html_body"] is None
    assert store.list_outbox(status="queued") == [first]
    store.close()


def test_policy_rejects_unapproved_template_before_outbox_insert(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    store.set_template_approval("account.email_verification", approved=False)
    service = MailService(store)

    with pytest.raises(MailPolicyViolation, match="approved"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="account",
                sender_role="no-reply",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={"verification_url": "https://app.fluctara.com/verify/token"},
                idempotency_key="verify:user-1:email",
                metadata={},
            )
        )

    assert store.list_outbox(status="queued") == []
    store.close()


def test_policy_blocks_marketing_without_consent_or_when_suppressed(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    service = MailService(store)
    request = MailQueueRequest(
        template_key="marketing.product_update",
        message_class="marketing",
        sender_role="updates",
        to_email="user@example.test",
        user_id="user-2",
        locale="en",
        variables={
            "feature": "weekly summary controls",
            "unsubscribe_url": "https://app.fluctara.com/unsubscribe?token=tok",
        },
        idempotency_key="marketing:user-2:feature",
        metadata={"campaign": "feature-update"},
    )

    with pytest.raises(MailPolicyViolation, match="consent"):
        service.queue_template(request)

    store.record_consent(
        user_id="user-2",
        email="user@example.test",
        purpose="marketing",
        granted=True,
        source="settings",
    )
    queued = service.queue_template(request)
    assert queued["class"] == "marketing"

    store.add_suppression(
        email="user@example.test",
        scope="marketing",
        reason="unsubscribe",
        source="user",
    )
    with pytest.raises(MailPolicyViolation, match="suppressed"):
        service.queue_template(
            MailQueueRequest(
                template_key="marketing.product_update",
                message_class="marketing",
                sender_role="updates",
                to_email="user@example.test",
                user_id="user-2",
                locale="en",
                variables={
                    "feature": "another feature",
                    "unsubscribe_url": "https://app.fluctara.com/unsubscribe?token=tok",
                },
                idempotency_key="marketing:user-2:another",
                metadata={"campaign": "feature-update"},
            )
        )
    store.close()


def test_policy_rejects_class_mismatch_and_required_mail_from_updates_identity(
    tmp_path: Path,
) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    service = MailService(store)

    with pytest.raises(MailPolicyViolation, match="class"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="security",
                sender_role="no-reply",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={"verification_url": "https://app.fluctara.com/verify/token"},
                idempotency_key="verify:user-1:security",
                metadata={},
            )
        )

    with pytest.raises(MailPolicyViolation, match="sender"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="account",
                sender_role="updates",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={"verification_url": "https://app.fluctara.com/verify/token"},
                idempotency_key="verify:user-1:updates",
                metadata={},
            )
        )
    store.close()


def test_policy_blocks_optional_mail_that_requires_unsubscribe_without_link(
    tmp_path: Path,
) -> None:
    """Optional templates marked for unsubscribe must receive an unsubscribe URL."""
    store = _store_with_seeded_identity_and_templates(tmp_path)
    store.record_consent(
        user_id="user-2",
        email="user@example.test",
        purpose="marketing",
        granted=True,
        source="settings",
    )

    with pytest.raises(MailPolicyViolation, match="unsubscribe"):
        MailService(store).queue_template(
            MailQueueRequest(
                template_key="marketing.product_update",
                message_class="marketing",
                sender_role="updates",
                to_email="user@example.test",
                user_id="user-2",
                locale="en",
                variables={"feature": "weekly summary controls"},
                idempotency_key="marketing:user-2:missing-unsubscribe",
                metadata={"campaign": "feature-update"},
            )
        )
    store.close()


def test_sink_worker_delivers_queued_mail_without_real_network_send(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    queued = MailService(store).queue_template(
        MailQueueRequest(
            template_key="account.email_verification",
            message_class="account",
            sender_role="no-reply",
            to_email="new-user@example.test",
            user_id="user-1",
            locale="en",
            variables={"verification_url": "https://app.fluctara.com/verify/token"},
            idempotency_key="verify:user-1:email",
            metadata={},
        )
    )
    worker = MailDeliveryWorker(store, SinkMailTransport())

    delivered = worker.deliver_next()

    assert delivered is not None
    assert delivered.outbox_id == queued["id"]
    assert delivered.status == "delivered"
    persisted = store.get_outbox(queued["id"])
    assert persisted is not None
    assert persisted["status"] == "sent"
    assert str(persisted["provider_message_id"]).startswith("sink:")
    events = store.list_events(queued["id"])
    assert [event["event_type"] for event in events] == ["queued", "sink_delivered"]
    store.close()


def test_transport_factory_defaults_to_sink_and_blocks_smtp_without_real_send_flag() -> None:
    assert isinstance(build_mail_transport("sink", allow_real_send=False), SinkMailTransport)
    assert isinstance(build_mail_transport("", allow_real_send=False), SinkMailTransport)

    with pytest.raises(RuntimeError, match="real-send"):
        build_mail_transport("smtp", allow_real_send=False)

    with pytest.raises(RuntimeError, match="readiness"):
        build_mail_transport("smtp", allow_real_send=True)

    with pytest.raises(ValueError, match="unknown"):
        build_mail_transport("webhouse", allow_real_send=False)


def test_transport_factory_builds_smtp_only_with_readiness_report_and_credentials(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    report = tmp_path / "mail-readiness.json"
    report.write_text(
        '{"deployment_safe": true, "real_send_ready": true}',
        encoding="utf-8",
    )
    monkeypatch.setenv("FLUCTARA_MAIL_READINESS_REPORT_PATH", str(report))
    monkeypatch.setenv("FLUCTARA_SMTP_USERNAME", "no-reply@fluctara.com")
    monkeypatch.setenv("FLUCTARA_SMTP_PASSWORD", "provider-password")
    monkeypatch.setenv("FLUCTARA_SMTP_HOST", "mail.webhouse.sk")
    monkeypatch.setenv("FLUCTARA_SMTP_PORT", "587")
    monkeypatch.setenv("FLUCTARA_SMTP_TIMEOUT_SECONDS", "7.5")
    monkeypatch.setenv("FLUCTARA_SMTP_STARTTLS", "true")

    transport = build_mail_transport("smtp", allow_real_send=True)

    assert isinstance(transport, SMTPMailTransport)


def test_transport_factory_rejects_malformed_smtp_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    report = tmp_path / "mail-readiness.json"
    report.write_text(
        '{"deployment_safe": true, "real_send_ready": true}',
        encoding="utf-8",
    )
    monkeypatch.setenv("FLUCTARA_MAIL_READINESS_REPORT_PATH", str(report))
    monkeypatch.setenv("FLUCTARA_SMTP_USERNAME", "no-reply@fluctara.com")
    monkeypatch.setenv("FLUCTARA_SMTP_PASSWORD", "provider-password")

    broken_report = tmp_path / "broken-readiness.json"
    broken_report.write_text("[]", encoding="utf-8")
    monkeypatch.setenv("FLUCTARA_MAIL_READINESS_REPORT_PATH", str(broken_report))
    with pytest.raises(RuntimeError, match="malformed"):
        build_mail_transport("smtp", allow_real_send=True)

    monkeypatch.setenv("FLUCTARA_MAIL_READINESS_REPORT_PATH", str(tmp_path / "missing.json"))
    with pytest.raises(RuntimeError, match="readable"):
        build_mail_transport("smtp", allow_real_send=True)

    report.write_text(
        '{"deployment_safe": true, "real_send_ready": false}',
        encoding="utf-8",
    )
    monkeypatch.setenv("FLUCTARA_MAIL_READINESS_REPORT_PATH", str(report))
    with pytest.raises(RuntimeError, match="readiness success"):
        build_mail_transport("smtp", allow_real_send=True)

    report.write_text(
        '{"deployment_safe": true, "real_send_ready": true}',
        encoding="utf-8",
    )
    monkeypatch.delenv("FLUCTARA_SMTP_PASSWORD")
    with pytest.raises(RuntimeError, match="FLUCTARA_SMTP_PASSWORD"):
        build_mail_transport("smtp", allow_real_send=True)

    monkeypatch.setenv("FLUCTARA_SMTP_PASSWORD", "provider-password")
    monkeypatch.setenv("FLUCTARA_SMTP_STARTTLS", "false")
    with pytest.raises(RuntimeError, match="STARTTLS"):
        build_mail_transport("smtp", allow_real_send=True)

    monkeypatch.setenv("FLUCTARA_SMTP_STARTTLS", "true")
    monkeypatch.setenv("FLUCTARA_SMTP_PORT", "not-a-port")
    with pytest.raises(RuntimeError, match="integer"):
        build_mail_transport("smtp", allow_real_send=True)

    monkeypatch.setenv("FLUCTARA_SMTP_PORT", "587")
    monkeypatch.setenv("FLUCTARA_SMTP_TIMEOUT_SECONDS", "0")
    with pytest.raises(RuntimeError, match="positive"):
        build_mail_transport("smtp", allow_real_send=True)

    monkeypatch.setenv("FLUCTARA_SMTP_TIMEOUT_SECONDS", "not-a-timeout")
    with pytest.raises(RuntimeError, match="numeric"):
        build_mail_transport("smtp", allow_real_send=True)

    monkeypatch.setenv("FLUCTARA_SMTP_TIMEOUT_SECONDS", "10")
    monkeypatch.setenv("FLUCTARA_SMTP_BILLING_USERNAME", "billing@fluctara.com")
    monkeypatch.delenv("FLUCTARA_SMTP_BILLING_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="complete billing credentials"):
        build_mail_transport("smtp", allow_real_send=True)

    monkeypatch.setenv("FLUCTARA_SMTP_BILLING_PASSWORD", "billing-password")
    monkeypatch.delenv("FLUCTARA_SMTP_PORT", raising=False)
    monkeypatch.delenv("FLUCTARA_SMTP_TIMEOUT_SECONDS", raising=False)
    assert isinstance(build_mail_transport("smtp", allow_real_send=True), SMTPMailTransport)


def test_smtp_worker_delivers_durable_outbox_with_starttls_and_identity_match(
    tmp_path: Path,
) -> None:
    RecordingSMTPClient.instances.clear()
    store = _store_with_seeded_identity_and_templates(tmp_path)
    queued = MailService(store).queue_template(
        MailQueueRequest(
            template_key="account.email_verification",
            message_class="account",
            sender_role="no-reply",
            to_email="new-user@example.test",
            user_id="user-1",
            locale="en",
            variables={"verification_url": "https://app.fluctara.com/verify/token"},
            idempotency_key="verify:user-1:smtp",
            metadata={"flow": "registration"},
        )
    )
    transport = SMTPMailTransport(
        SMTPMailTransportConfig(
            host="mail.webhouse.sk",
            port=587,
            username="no-reply@fluctara.com",
            password="provider-password",
            timeout_seconds=7.5,
        ),
        smtp_factory=RecordingSMTPClient,
    )

    delivered = MailDeliveryWorker(store, transport).deliver_next()

    assert delivered is not None
    assert delivered.outbox_id == queued["id"]
    assert delivered.status == "delivered"
    smtp = RecordingSMTPClient.instances[0]
    assert smtp.host == "mail.webhouse.sk"
    assert smtp.port == 587
    assert smtp.timeout == 7.5
    assert smtp.calls == [
        "ehlo",
        "starttls",
        "ehlo",
        "login:no-reply@fluctara.com:provider-password",
        "send_message",
        "quit",
    ]
    assert smtp.starttls_context is not None
    assert smtp.starttls_context.verify_mode == ssl.CERT_REQUIRED
    assert smtp.starttls_context.check_hostname
    sent_message = smtp.messages[0]
    assert sent_message["From"] == "no-reply@fluctara.com"
    assert sent_message["To"] == "new-user@example.test"
    assert sent_message["Message-ID"]
    assert "https://app.fluctara.com/verify/token" in sent_message.get_content()
    persisted = store.get_outbox(queued["id"])
    assert persisted is not None
    assert persisted["status"] == "sent"
    assert str(persisted["provider_message_id"]).startswith("smtp:")
    assert persisted["text_body"] is None
    assert [event["event_type"] for event in store.list_events(queued["id"])] == [
        "queued",
        "smtp_delivered",
    ]
    store.close()


def test_smtp_transport_rejects_missing_starttls_missing_body_and_refused_recipient() -> None:
    RecordingSMTPClient.instances.clear()
    insecure_transport = SMTPMailTransport(
        SMTPMailTransportConfig(
            host="mail.webhouse.sk",
            port=587,
            username="no-reply@fluctara.com",
            password="provider-password",
            starttls_required=False,
        ),
        smtp_factory=RecordingSMTPClient,
    )
    message = {
        "id": "mail-guard",
        "sender_role": "no-reply",
        "from_email": "no-reply@fluctara.com",
        "to_email": "user@example.test",
        "subject": "Confirm",
        "text_body": "Confirm",
    }

    with pytest.raises(RuntimeError, match="STARTTLS"):
        insecure_transport.deliver(message)

    bodyless_transport = SMTPMailTransport(
        SMTPMailTransportConfig(
            host="mail.webhouse.sk",
            port=587,
            username="no-reply@fluctara.com",
            password="provider-password",
        ),
        smtp_factory=RecordingSMTPClient,
    )
    with pytest.raises(RuntimeError, match="rendered durable text body"):
        bodyless_transport.deliver({**message, "text_body": ""})

    refusing_transport = SMTPMailTransport(
        SMTPMailTransportConfig(
            host="mail.webhouse.sk",
            port=587,
            username="no-reply@fluctara.com",
            password="provider-password",
        ),
        smtp_factory=RefusingSMTPClient,
    )
    with pytest.raises(RuntimeError, match="refused_recipients=1"):
        refusing_transport.deliver(message)


def test_smtp_transport_uses_role_specific_credentials_for_sender_role() -> None:
    RecordingSMTPClient.instances.clear()
    transport = SMTPMailTransport(
        SMTPMailTransportConfig(
            host="mail.webhouse.sk",
            port=587,
            username="no-reply@fluctara.com",
            password="noreply-password",
            role_credentials={
                "billing": SMTPCredentials("billing@fluctara.com", "billing-password")
            },
        ),
        smtp_factory=RecordingSMTPClient,
    )

    transport.deliver(
        {
            "id": "mail-billing",
            "sender_role": "billing",
            "from_email": "billing@fluctara.com",
            "reply_to_email": "support@fluctara.com",
            "to_email": "user@example.test",
            "subject": "Invoice available",
            "text_body": "Your invoice is available.",
            "html_body": "<p>Your invoice is available.</p>",
        }
    )

    assert RecordingSMTPClient.instances[0].calls == [
        "ehlo",
        "starttls",
        "ehlo",
        "login:billing@fluctara.com:billing-password",
        "send_message",
        "quit",
    ]
    message = RecordingSMTPClient.instances[0].messages[0]
    assert "text/html" in str(message)


def test_smtp_transport_rejects_sender_identity_mismatch_before_network() -> None:
    RecordingSMTPClient.instances.clear()
    transport = SMTPMailTransport(
        SMTPMailTransportConfig(
            host="mail.webhouse.sk",
            port=587,
            username="support@fluctara.com",
            password="provider-password",
        ),
        smtp_factory=RecordingSMTPClient,
    )

    with pytest.raises(RuntimeError, match="sender identity"):
        transport.deliver(
            {
                "id": "mail-mismatch",
                "from_email": "no-reply@fluctara.com",
                "reply_to_email": "support@fluctara.com",
                "to_email": "user@example.test",
                "subject": "Confirm",
                "text_body": "Confirm",
            }
        )

    assert RecordingSMTPClient.instances == []


def test_smtp_auth_failure_records_bounded_redacted_failure(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    queued = MailService(store).queue_template(
        MailQueueRequest(
            template_key="account.email_verification",
            message_class="account",
            sender_role="no-reply",
            to_email="new-user@example.test",
            user_id="user-1",
            locale="en",
            variables={"verification_url": "https://app.fluctara.com/verify/token"},
            idempotency_key="verify:user-1:smtp-auth-failure",
            metadata={},
        )
    )
    transport = SMTPMailTransport(
        SMTPMailTransportConfig(
            host="mail.webhouse.sk",
            port=587,
            username="no-reply@fluctara.com",
            password="super-secret-password",
        ),
        smtp_factory=FailingSMTPClient,
    )

    attempt = MailDeliveryWorker(store, transport).deliver_next()

    assert attempt is not None
    assert attempt.status == "dead_letter"
    assert "SMTP delivery failed" in str(attempt.error)
    failed = store.get_outbox(queued["id"])
    assert failed is not None
    assert failed["status"] == "failed"
    assert failed["attempts"] == 1
    assert len(str(failed["last_error"])) <= 260
    assert "super-secret-password" not in str(failed["last_error"])
    store.close()


def test_provider_uses_configured_mail_db_and_sink_transport(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    reset_mail_provider(close_store=True)
    mail_db = tmp_path / "configured-mail.db"
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))
    monkeypatch.setenv("FLUCTARA_MAIL_TRANSPORT", "sink")
    monkeypatch.delenv("FLUCTARA_MAIL_ALLOW_REAL_SEND", raising=False)

    store = get_mail_store()
    service = get_mail_service()
    transport = get_mail_transport()

    assert store.path == str(mail_db)
    assert isinstance(service, MailService)
    assert isinstance(transport, SinkMailTransport)
    assert get_mail_store() is store
    assert get_mail_service() is service
    assert get_mail_transport() is transport
    reset_mail_provider(close_store=True)


def test_policy_blocks_unknown_sender_unknown_template_missing_variables_and_marketing_marker(
    tmp_path: Path,
) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    service = MailService(store)

    with pytest.raises(MailPolicyViolation, match="sender"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="account",
                sender_role="missing",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={"verification_url": "https://app.fluctara.com/verify/token"},
                idempotency_key="verify:user-1:missing-sender",
                metadata={},
            )
        )

    with pytest.raises(MailPolicyViolation, match="template"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.missing",
                message_class="account",
                sender_role="no-reply",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={},
                idempotency_key="verify:user-1:missing-template",
                metadata={},
            )
        )

    with pytest.raises(MailPolicyViolation, match="variables"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="account",
                sender_role="no-reply",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={},
                idempotency_key="verify:user-1:missing-variable",
                metadata={},
            )
        )

    with pytest.raises(MailPolicyViolation, match="marketing content"):
        service.queue_template(
            MailQueueRequest(
                template_key="account.email_verification",
                message_class="account",
                sender_role="no-reply",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="en",
                variables={
                    "verification_url": "https://app.fluctara.com/verify/token",
                    "contains_marketing": True,
                },
                idempotency_key="verify:user-1:marketing-marker",
                metadata={},
            )
        )
    store.close()


def test_service_rejects_undeclared_render_variable_and_uses_locale_fallback(
    tmp_path: Path,
) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    store.upsert_template(
        {
            "id": "tmpl-fallback",
            "key": "account.render_guard",
            "message_class": "account",
            "locale": "en",
            "subject_template": "Confirm",
            "text_template": "Confirm {undeclared_variable}",
            "html_template": None,
            "required_variables": [],
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )

    with pytest.raises(MailPolicyViolation, match="render variables"):
        MailService(store).queue_template(
            MailQueueRequest(
                template_key="account.render_guard",
                message_class="account",
                sender_role="no-reply",
                to_email="new-user@example.test",
                user_id="user-1",
                locale="sk",
                variables={},
                idempotency_key="verify:user-1:render-guard",
                metadata={},
            )
        )
    assert store.get_template("missing", "sk") is None
    store.close()


def test_policy_ignores_non_boolean_marketing_marker_on_required_mail(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)

    queued = MailService(store).queue_template(
        MailQueueRequest(
            template_key="account.email_verification",
            message_class="account",
            sender_role="no-reply",
            to_email="new-user@example.test",
            user_id="user-1",
            locale="en",
            variables={
                "verification_url": "https://app.fluctara.com/verify/token",
                "contains_marketing": "false",
            },
            idempotency_key="verify:user-1:non-bool-marker",
            metadata={},
        )
    )

    assert queued["status"] == "queued"
    store.close()


def test_policy_treats_malformed_required_variable_metadata_as_empty() -> None:
    MailPolicy().validate(
        request=MailQueueRequest(
            template_key="account.metadata_guard",
            message_class="account",
            sender_role="no-reply",
            to_email="new-user@example.test",
            user_id="user-1",
            locale="en",
            variables={},
            idempotency_key="metadata-guard",
            metadata={},
        ),
        identity={"role": "no-reply", "active": True},
        template={
            "key": "account.metadata_guard",
            "class": "account",
            "approved": True,
            "required_variables": object(),
            "requires_consent": False,
        },
        consent_granted=False,
        suppressed=False,
    )


def test_store_exposes_path_memory_store_and_preference_tables(tmp_path: Path) -> None:
    file_store = _store_with_seeded_identity_and_templates(tmp_path)
    assert file_store.path == str(tmp_path / "mail.db")
    assert file_store.get_outbox("missing") is None
    assert file_store.list_outbox() == []
    file_store.record_consent(
        user_id="user-3",
        email="User@Example.Test",
        purpose="marketing",
        granted=False,
        source="settings",
    )
    assert not file_store.has_consent(
        user_id="user-3",
        email="user@example.test",
        purpose="marketing",
    )
    file_store.close()

    memory_store = SQLiteMailStore(":memory:")
    assert memory_store.path == ":memory:"
    memory_store.close()


def test_store_accepts_single_variable_names_and_falls_back_on_invalid_priority(
    tmp_path: Path,
) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    store.upsert_template(
        {
            "id": "tmpl-single-variable",
            "key": "account.single_variable",
            "message_class": "account",
            "locale": "en",
            "subject_template": "Confirm",
            "text_template": "Confirm {verification_url}",
            "html_template": None,
            "required_variables": "verification_url",
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )
    store.upsert_template(
        {
            "id": "tmpl-malformed-variable-list",
            "key": "account.malformed_variables",
            "message_class": "account",
            "locale": "en",
            "subject_template": "Confirm",
            "text_template": "Confirm",
            "html_template": None,
            "required_variables": object(),
            "legal_basis": "contract",
            "requires_consent": False,
            "requires_unsubscribe": False,
            "approved": True,
            "version": 1,
        }
    )
    queued = store.enqueue_message(
        {
            "id": "mail-direct-priority",
            "user_id": "user-1",
            "to_email": "USER@EXAMPLE.TEST",
            "sender_role": "no-reply",
            "from_email": "no-reply@fluctara.com",
            "reply_to_email": "support@fluctara.com",
            "template_key": "account.single_variable",
            "template_version": 1,
            "class": "account",
            "locale": "en",
            "subject": "Confirm",
            "body_hash": "hash",
            "metadata": {},
            "idempotency_key": "direct:invalid-priority",
            "priority": object(),
        }
    )

    template = store.get_template("account.single_variable", "en")
    malformed = store.get_template("account.malformed_variables", "en")
    assert template is not None
    assert malformed is not None
    assert template["required_variables"] == ["verification_url"]
    assert malformed["required_variables"] == []
    assert queued["priority"] == 100
    assert queued["to_email"] == "user@example.test"
    store.close()


def test_worker_returns_none_for_empty_queue(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    worker = MailDeliveryWorker(store, SinkMailTransport())
    assert worker.deliver_next() is None
    store.close()


def test_worker_reschedules_transient_failure_with_backoff(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    queued = MailService(store).queue_template(
        MailQueueRequest(
            template_key="account.email_verification",
            message_class="account",
            sender_role="no-reply",
            to_email="new-user@example.test",
            user_id="user-1",
            locale="en",
            variables={"verification_url": "https://app.fluctara.com/verify/token"},
            idempotency_key="verify:user-1:failure-path",
            metadata={},
        )
    )
    failing_worker = MailDeliveryWorker(store, FailingTransport())

    attempt = failing_worker.deliver_next()

    assert attempt is not None
    assert attempt.status == "retry_scheduled"
    assert attempt.attempts == 1
    assert attempt.next_attempt_at is not None
    assert "provider unavailable" in str(attempt.error)
    rescheduled = store.get_outbox(queued["id"])
    assert rescheduled is not None
    assert rescheduled["status"] == "queued"
    assert rescheduled["attempts"] == 1
    assert rescheduled["next_attempt_at"] == attempt.next_attempt_at
    assert str(rescheduled["scheduled_at"]) > str(queued["scheduled_at"])
    assert "provider unavailable" in str(rescheduled["last_error"])
    store.close()


def _queue_verification(store: SQLiteMailStore, idempotency_key: str) -> dict[str, Any]:
    return MailService(store).queue_template(
        MailQueueRequest(
            template_key="account.email_verification",
            message_class="account",
            sender_role="no-reply",
            to_email="new-user@example.test",
            user_id="user-1",
            locale="en",
            variables={"verification_url": "https://app.fluctara.com/verify/token"},
            idempotency_key=idempotency_key,
            metadata={},
        )
    )


def test_worker_dead_letters_permanent_failure_without_retry(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    queued = _queue_verification(store, "verify:user-1:permanent")
    worker = MailDeliveryWorker(store, PermanentlyFailingTransport())

    attempt = worker.deliver_next()

    assert attempt is not None
    assert attempt.status == "dead_letter"
    assert attempt.attempts == 1
    dead = store.get_outbox(queued["id"])
    assert dead is not None
    assert dead["status"] == "failed"
    assert "mailbox rejected" in str(dead["last_error"])
    store.close()


def test_worker_dead_letters_after_retry_budget_exhausted(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    queued = _queue_verification(store, "verify:user-1:exhaust")
    base = datetime.fromisoformat(str(queued["scheduled_at"]))
    clock = [base]
    worker = MailDeliveryWorker(
        store,
        FailingTransport(),
        retry_policy=MailRetryPolicy(max_attempts=2, base_delay_seconds=1.0),
        clock=lambda: clock[0],
        jitter=lambda: 0.0,
    )

    first = worker.deliver_next()
    clock[0] = base + timedelta(seconds=2)  # advance past the first retry window
    second = worker.deliver_next()
    third = worker.deliver_next()

    assert first is not None and first.status == "retry_scheduled"
    assert second is not None and second.status == "dead_letter"
    assert second.attempts == 2
    assert third is None
    dead = store.get_outbox(queued["id"])
    assert dead is not None
    assert dead["status"] == "failed"
    assert dead["attempts"] == 2
    store.close()


def test_retry_row_not_redelivered_until_backoff_window_elapses(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    _queue_verification(store, "verify:user-1:window")
    queued = store.list_outbox(status="queued")[0]
    base = datetime.fromisoformat(str(queued["scheduled_at"]))
    clock = [base]
    worker = MailDeliveryWorker(
        store,
        FailingTransport(),
        retry_policy=MailRetryPolicy(base_delay_seconds=60.0),
        clock=lambda: clock[0],
        jitter=lambda: 0.0,
    )

    first = worker.deliver_next()
    assert first is not None and first.status == "retry_scheduled"
    # Still inside the 60s backoff window: the row must not be re-selected.
    assert worker.deliver_next() is None
    clock[0] = base + timedelta(seconds=61)
    second = worker.deliver_next()
    assert second is not None and second.status == "retry_scheduled"
    assert second.attempts == 2
    store.close()


def test_worker_dead_letters_unexpected_exception_without_poisoning_queue(
    tmp_path: Path,
) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    queued = _queue_verification(store, "verify:user-1:unexpected")
    worker = MailDeliveryWorker(store, UnexpectedlyFailingTransport())

    attempt = worker.deliver_next()

    assert attempt is not None
    assert attempt.status == "dead_letter"
    assert "unexpected delivery error" in str(attempt.error)
    dead = store.get_outbox(queued["id"])
    assert dead is not None
    assert dead["status"] == "failed"
    assert "malformed outbox row" in str(dead["last_error"])
    # The poison row left the queue instead of blocking every later pass.
    assert worker.deliver_next() is None
    store.close()


def test_smtp_all_recipients_refused_is_dead_lettered_not_retried(tmp_path: Path) -> None:
    RecordingSMTPClient.instances.clear()
    store = _store_with_seeded_identity_and_templates(tmp_path)
    queued = _queue_verification(store, "verify:user-1:recipients-refused")
    transport = SMTPMailTransport(
        SMTPMailTransportConfig(
            host="mail.webhouse.sk",
            port=587,
            username="no-reply@fluctara.com",
            password="provider-password",
        ),
        smtp_factory=AllRecipientsRefusedSMTPClient,
    )

    attempt = MailDeliveryWorker(store, transport).deliver_next()

    assert attempt is not None
    assert attempt.status == "dead_letter"
    dead = store.get_outbox(queued["id"])
    assert dead is not None
    assert dead["status"] == "failed"
    assert dead["attempts"] == 1
    store.close()


def test_drain_delivers_batch_and_stops_when_queue_empty(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    for index in range(3):
        _queue_verification(store, f"verify:user-1:drain-{index}")
    worker = MailDeliveryWorker(store, SinkMailTransport())

    summary = worker.drain(10)

    assert summary.delivered == 3
    assert summary.retried == 0
    assert summary.dead_lettered == 0
    assert summary.attempted == 3
    assert worker.deliver_next() is None
    assert [row["status"] for row in store.list_outbox(status="sent")].count("sent") == 3
    store.close()


def test_drain_respects_limit_and_leaves_remaining_rows_queued(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    for index in range(3):
        _queue_verification(store, f"verify:user-1:limit-{index}")
    worker = MailDeliveryWorker(store, SinkMailTransport())

    summary = worker.drain(2)

    assert summary.delivered == 2
    assert len(store.list_outbox(status="queued")) == 1
    store.close()


def test_drain_counts_dead_letters_for_permanent_failures(tmp_path: Path) -> None:
    store = _store_with_seeded_identity_and_templates(tmp_path)
    for index in range(2):
        _queue_verification(store, f"verify:user-1:dead-{index}")
    worker = MailDeliveryWorker(store, PermanentlyFailingTransport())

    summary = worker.drain(10)

    assert summary.delivered == 0
    assert summary.dead_lettered == 2
    store.close()


def test_drain_reschedules_transient_smtp_failure(tmp_path: Path) -> None:
    RecordingSMTPClient.instances.clear()
    store = _store_with_seeded_identity_and_templates(tmp_path)
    queued = _queue_verification(store, "verify:user-1:transient-smtp")
    transport = SMTPMailTransport(
        SMTPMailTransportConfig(
            host="mail.webhouse.sk",
            port=587,
            username="no-reply@fluctara.com",
            password="provider-password",
        ),
        smtp_factory=DisconnectingSMTPClient,
    )

    summary = MailDeliveryWorker(store, transport).drain(5)

    assert summary.retried == 1
    assert summary.delivered == 0
    assert summary.dead_lettered == 0
    rescheduled = store.get_outbox(queued["id"])
    assert rescheduled is not None
    assert rescheduled["status"] == "queued"
    assert rescheduled["attempts"] == 1
    store.close()


def test_smtp_transport_default_factory_builds_smtplib_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    RecordingSMTPClient.instances.clear()
    store = _store_with_seeded_identity_and_templates(tmp_path)
    _queue_verification(store, "verify:user-1:default-factory")
    captured: dict[str, RecordingSMTPClient] = {}

    def fake_smtp(host: str, port: int, timeout: float) -> RecordingSMTPClient:
        client = RecordingSMTPClient(host, port, timeout=timeout)
        captured["client"] = client
        return client

    monkeypatch.setattr(smtplib, "SMTP", fake_smtp)
    transport = SMTPMailTransport(
        SMTPMailTransportConfig(
            host="mail.webhouse.sk",
            port=587,
            username="no-reply@fluctara.com",
            password="provider-password",
        )
    )

    attempt = MailDeliveryWorker(store, transport).deliver_next()

    assert attempt is not None
    assert attempt.status == "delivered"
    assert captured["client"].host == "mail.webhouse.sk"
    store.close()


def test_store_enables_wal_and_busy_timeout_for_concurrent_processes(tmp_path: Path) -> None:
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    journal_mode = store._conn.execute("PRAGMA journal_mode").fetchone()[0]
    busy_timeout = store._conn.execute("PRAGMA busy_timeout").fetchone()[0]
    assert str(journal_mode).lower() == "wal"
    assert int(busy_timeout) == 5000
    store.close()


def test_memory_store_keeps_busy_timeout_without_wal() -> None:
    store = SQLiteMailStore(":memory:")
    journal_mode = store._conn.execute("PRAGMA journal_mode").fetchone()[0]
    busy_timeout = store._conn.execute("PRAGMA busy_timeout").fetchone()[0]
    assert str(journal_mode).lower() == "memory"
    assert int(busy_timeout) == 5000
    store.close()


_WAIT_TIMEOUT_S = 120.0


@contextmanager
def _mail_provider_env(mail_db: Path) -> Iterator[None]:
    """Configure a real temporary SQLite mail database and restore the environment."""
    keys = (
        "FLUCTARA_MAIL_DB_PATH",
        "FLUCTARA_MAIL_TRANSPORT",
        "FLUCTARA_MAIL_ALLOW_REAL_SEND",
    )
    previous = {key: os.environ.get(key) for key in keys}
    reset_mail_provider(close_store=True)
    os.environ["FLUCTARA_MAIL_DB_PATH"] = str(mail_db)
    os.environ["FLUCTARA_MAIL_TRANSPORT"] = "sink"
    os.environ.pop("FLUCTARA_MAIL_ALLOW_REAL_SEND", None)
    try:
        yield
    finally:
        reset_mail_provider(close_store=True)
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _wait_until_frame_active(thread: threading.Thread, qualname: str) -> None:
    """Wait until ``thread`` is executing inside ``qualname``."""
    deadline = time.monotonic() + _WAIT_TIMEOUT_S
    waiter = threading.Event()
    while time.monotonic() < deadline:
        ident = thread.ident
        if ident is not None:
            frame = sys._current_frames().get(ident)
            while frame is not None:
                if frame.f_code.co_qualname == qualname:
                    return
                frame = frame.f_back
        assert thread.is_alive(), f"thread exited before entering {qualname}"
        waiter.wait(0.002)
    raise AssertionError(f"thread did not enter {qualname} within {_WAIT_TIMEOUT_S}s")


def _assert_waits_behind_locked_store_open[T](mail_db: Path, action: Callable[[], T]) -> T:
    """Hold the provider lock via a real ``get_mail_store()`` waiting on SQLite."""
    opener_started = threading.Event()
    action_started = threading.Event()
    action_finished = threading.Event()
    result: list[T] = []
    errors: list[BaseException] = []

    def open_store() -> None:
        opener_started.set()
        try:
            get_mail_store()
        except BaseException as exc:
            errors.append(exc)

    def run_action() -> None:
        action_started.set()
        try:
            result.append(action())
        except BaseException as exc:
            errors.append(exc)
        finally:
            action_finished.set()

    writer = sqlite3.connect(str(mail_db), isolation_level=None)
    opener_thread = threading.Thread(target=open_store)
    action_thread = threading.Thread(target=run_action)
    try:
        writer.execute("BEGIN IMMEDIATE")
        opener_thread.start()
        assert opener_started.wait(timeout=_WAIT_TIMEOUT_S)
        # Wait until get_mail_store() holds the provider lock inside SQLiteMailStore.__init__.
        _wait_until_frame_active(opener_thread, "SQLiteMailStore.__init__")

        action_thread.start()
        assert action_started.wait(timeout=_WAIT_TIMEOUT_S)
        assert not action_finished.wait(timeout=0.05)
    finally:
        writer.execute("ROLLBACK")
        writer.close()

    opener_thread.join(timeout=_WAIT_TIMEOUT_S)
    action_thread.join(timeout=_WAIT_TIMEOUT_S)
    assert not opener_thread.is_alive()
    assert not action_thread.is_alive()
    assert errors == []
    assert action_finished.is_set()
    return result[0]


def test_mail_provider_teardown_and_transport_wait_for_store_open(tmp_path: Path) -> None:
    """Teardown, cleanup capture, and transport creation wait for an in-flight store open."""
    mail_db = tmp_path / "provider-lock.db"
    with _mail_provider_env(mail_db):
        # Prime the SQLite file in WAL mode, then clear cached providers.
        get_mail_store()
        reset_mail_provider(close_store=True)

        # Capture cleanup while get_mail_store() is blocked on a SQLite write lock.
        release_opened = _assert_waits_behind_locked_store_open(mail_db, service_mail_cleanup)
        # release_opened captured after get_mail_store() finished, so clear and verify empty span.
        release_opened()
        reset_mail_provider(close_store=True)

        release_unopened = service_mail_cleanup()
        release_unopened()

        # Open inbound store and capture an outer cleanup span while outbox is still unopened.
        release_outer = service_mail_cleanup()
        inbound = get_inbound_mail_store()
        _assert_waits_behind_locked_store_open(mail_db, release_outer)
        rebuilt = get_mail_store()
        assert get_inbound_mail_store() is not inbound
        assert rebuilt.list_outbox() == []

        # Owned providers stay intact across an inner cleanup span.
        get_mail_service()
        get_inbound_mail_service()
        keep_owned = service_mail_cleanup()
        keep_owned()
        assert get_mail_store() is rebuilt

        # Transport creation and reset also wait behind an in-flight get_mail_store().
        reset_mail_provider(close_store=True)
        transport = _assert_waits_behind_locked_store_open(mail_db, get_mail_transport)
        assert isinstance(transport, SinkMailTransport)

        reset_mail_provider(close_store=True)
        get_inbound_mail_store()
        _assert_waits_behind_locked_store_open(
            mail_db,
            lambda: reset_mail_provider(close_store=True),
        )
        assert get_mail_store().list_outbox() == []


def test_mail_provider_concurrent_access_and_resets_stay_consistent(tmp_path: Path) -> None:
    """Concurrent readers, cleanup releases, and resets leave a working provider."""
    with _mail_provider_env(tmp_path / "provider-concurrent.db"):
        barrier = threading.Barrier(6)
        errors: list[BaseException] = []

        def reader() -> None:
            try:
                barrier.wait(timeout=_WAIT_TIMEOUT_S)
                for _ in range(10):
                    get_mail_service()
                    get_inbound_mail_service()
                    assert isinstance(get_mail_transport(), SinkMailTransport)
            except BaseException as exc:
                errors.append(exc)

        def cleaner() -> None:
            try:
                barrier.wait(timeout=_WAIT_TIMEOUT_S)
                for _ in range(10):
                    release = service_mail_cleanup()
                    get_mail_store()
                    release()
            except BaseException as exc:
                errors.append(exc)

        def resetter() -> None:
            try:
                barrier.wait(timeout=_WAIT_TIMEOUT_S)
                for _ in range(10):
                    reset_mail_provider(close_store=True)
            except BaseException as exc:
                errors.append(exc)

        threads = [
            threading.Thread(target=reader),
            threading.Thread(target=reader),
            threading.Thread(target=reader),
            threading.Thread(target=cleaner),
            threading.Thread(target=cleaner),
            threading.Thread(target=resetter),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=_WAIT_TIMEOUT_S)
            assert not thread.is_alive()

        assert errors == []
        assert get_mail_store().list_outbox() == []
