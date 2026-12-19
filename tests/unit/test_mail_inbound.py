# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Mail Inbound
"""Real-path tests for persistent inbound mail and disabled IMAP intake."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from fluctara.mail.inbound import (
    IMAPIntakeConfig,
    InboundMailIntakeService,
    InboundMailMessage,
    build_imap_intake,
)
from fluctara.mail.inbound_store import SQLiteInboundMailStore
from fluctara.mail.provider import (
    get_inbound_mail_service,
    get_inbound_mail_store,
    reset_mail_provider,
)
from fluctara.mail.sqlite_store import SQLiteMailStore
from tests.unit._mail_outbox import record_sent_mail


class FakeMailboxAdapter:
    """Protocol-compatible mailbox adapter for bounded IMAP intake tests."""

    def __init__(self, messages: list[InboundMailMessage]) -> None:
        """Serve ``messages`` in order and record each fetch."""
        self._messages = messages
        self.calls: list[dict[str, Any]] = []

    def fetch_messages(
        self,
        config: IMAPIntakeConfig,
        *,
        username: str,
        password: str,
        limit: int,
        is_ingested: Callable[[str], bool],
    ) -> list[InboundMailMessage]:
        """Return the oldest fake messages not yet ingested, at most ``limit``."""
        self.calls.append(
            {
                "role": config.mailbox_role,
                "username": username,
                "password_seen": bool(password),
                "limit": limit,
            }
        )
        fresh = [
            message
            for message in self._messages
            if message.provider_message_id is None or not is_ingested(message.provider_message_id)
        ]
        return fresh[:limit]


def _write_readiness_report(path: Path, *, deployment_safe: bool = True) -> None:
    """Write a mail readiness report that permits or refuses polling."""
    path.write_text(
        json.dumps(
            {
                "deployment_safe": deployment_safe,
                "dns_tls_ready": True,
                "real_send_ready": False,
                "imap_host": "mail.webhouse.sk",
                "imap_port": 993,
                "checks": [],
            }
        ),
        encoding="utf-8",
    )


def test_delivery_status_bounce_records_hash_metadata_and_suppresses_optional_mail(
    tmp_path: Path,
) -> None:
    """Delivery-status inbound mail persists metadata and suppresses optional mail."""
    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))
    service = InboundMailIntakeService(inbound_store, mail_store)
    record_sent_mail(mail_store, "user@example.test", key="sent-user")

    result = service.ingest(
        InboundMailMessage(
            mailbox_role="bounces",
            provider_message_id="<bounce-1@mx.webhouse.sk>",
            sender="mailer-daemon@webhouse.sk",
            recipients=("bounces@fluctara.com",),
            subject="Undelivered Mail Returned to Sender",
            headers={
                "Content-Type": "multipart/report; report-type=delivery-status",
                "X-Failed-Recipients": "USER@Example.Test",
            },
            text_body="Final-Recipient: rfc822; USER@Example.Test\nAction: failed",
        )
    )

    events = inbound_store.list_events()
    assert result.suppression_id is not None
    assert mail_store.is_suppressed(email="user@example.test", scope="marketing")
    assert events == [result.event]
    assert events[0]["classification"] == "bounce"
    assert events[0]["recipient_hash"]
    assert events[0]["subject_hash"]
    assert events[0]["payload_hash"]
    assert events[0]["suppression_scope"] == "optional"
    assert events[0]["suppression_reason"] == "hard_bounce"
    assert events[0]["action_required"] is True
    assert events[0]["auto_executed"] is False
    assert "USER@Example.Test" not in str(events[0])
    assert "Final-Recipient" not in str(events[0])
    inbound_store.close()
    mail_store.close()


def test_support_security_privacy_billing_intake_never_auto_executes_actions(
    tmp_path: Path,
) -> None:
    """Role mailbox messages create review events without automatic side effects."""
    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))
    service = InboundMailIntakeService(inbound_store, mail_store)

    for role in ("support", "security", "privacy", "billing"):
        result = service.ingest(
            InboundMailMessage(
                mailbox_role=role,
                provider_message_id=f"<{role}-request@example.test>",
                sender="customer@example.test",
                recipients=(f"{role}@fluctara.com",),
                subject=f"{role} request",
                headers={"Message-ID": f"<{role}-request@example.test>"},
                text_body="Please change my account state.",
            )
        )
        assert result.event["classification"] == role
        assert result.event["action_required"] is True
        assert result.event["auto_executed"] is False
        assert result.suppression_id is None

    assert [event["classification"] for event in inbound_store.list_events()] == [
        "support",
        "security",
        "privacy",
        "billing",
    ]
    inbound_store.close()
    mail_store.close()


def test_inbound_attachment_is_blocked_and_raw_body_is_not_stored(tmp_path: Path) -> None:
    """Attachments remain blocked until malware scanning and size gates exist."""
    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))

    result = InboundMailIntakeService(inbound_store, mail_store).ingest(
        InboundMailMessage(
            mailbox_role="support",
            provider_message_id="<attachment@example.test>",
            sender="customer@example.test",
            recipients=("support@fluctara.com",),
            subject="Attached private records",
            headers={"Message-ID": "<attachment@example.test>"},
            text_body="See attached medical files.",
            attachment_count=1,
        )
    )

    assert result.event["classification"] == "blocked_attachment"
    assert result.event["has_attachments"] is True
    assert result.event["attachment_count"] == 1
    assert result.event["action_required"] is True
    assert "See attached medical files" not in str(result.event)
    inbound_store.close()
    mail_store.close()


def test_inbound_store_is_idempotent_for_provider_message_id(tmp_path: Path) -> None:
    """Provider message IDs prevent duplicate inbound records on repeated polls."""
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))
    event = {
        "mailbox_role": "bounces",
        "provider_message_id": "<duplicate@example.test>",
        "classification": "unknown",
        "sender_domain": "example.test",
        "recipient_hash": "recipient-hash",
        "subject_hash": "subject-hash",
        "payload_hash": "payload-hash",
        "suppression_scope": None,
        "suppression_reason": None,
        "has_attachments": False,
        "attachment_count": 0,
        "action_required": True,
        "auto_executed": False,
        "metadata": {"source": "test"},
    }

    first = inbound_store.record_event(event)
    second = inbound_store.record_event(event)

    assert first["id"] == second["id"]
    assert inbound_store.list_events() == [first]
    assert inbound_store.list_events(classification="unknown") == [first]
    inbound_store.close()


def test_unknown_inbound_without_provider_id_uses_hashes_and_review_queue(
    tmp_path: Path,
) -> None:
    """Inbound messages without provider IDs still persist as separate review events."""
    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))
    service = InboundMailIntakeService(inbound_store, mail_store)

    first = service.ingest(
        InboundMailMessage(
            mailbox_role="inbox",
            provider_message_id=None,
            sender="local-daemon",
            recipients=(),
            subject="Manual review",
            headers={},
            text_body="Please review manually.",
            received_at=datetime(2026, 6, 27, 12, 0, 0),
        )
    )
    second = service.ingest(
        InboundMailMessage(
            mailbox_role="inbox",
            provider_message_id=None,
            sender="local-daemon",
            recipients=(),
            subject="Manual review",
            headers={},
            text_body="Please review manually.",
            received_at=datetime(2026, 6, 27, 12, 1, 0),
        )
    )

    assert first.event["id"] != second.event["id"]
    assert first.event["classification"] == "unknown"
    assert first.event["sender_domain"] is None
    assert first.event["metadata"]["received_at"].endswith("+00:00")
    assert inbound_store.list_events(classification="bounce") == []
    inbound_store.close()
    mail_store.close()


def test_body_only_bounces_record_review_events_and_optional_suppression(
    tmp_path: Path,
) -> None:
    """Body-only bounces are reviewed and suppress optional mail only with a recipient."""
    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))
    service = InboundMailIntakeService(inbound_store, mail_store)
    record_sent_mail(mail_store, "body@example.test", key="sent-body")

    without_recipient = service.ingest(
        InboundMailMessage(
            mailbox_role="bounces",
            provider_message_id="<bounce-no-recipient@example.test>",
            sender="mailer-daemon@webhouse.sk",
            recipients=("bounces@fluctara.com",),
            subject="Delivery Status Notification",
            headers={},
            text_body="Delivery failed, but provider omitted recipient metadata.",
        )
    )
    with_recipient = service.ingest(
        InboundMailMessage(
            mailbox_role="bounces",
            provider_message_id="<bounce-body-recipient@example.test>",
            sender="mailer-daemon@webhouse.sk",
            recipients=("bounces@fluctara.com",),
            subject="Delivery Status Notification",
            headers={},
            text_body="Final-Recipient: rfc822; BODY@Example.Test\nAction: failed",
        )
    )

    assert without_recipient.event["classification"] == "bounce"
    assert without_recipient.event["recipient_hash"] is None
    assert without_recipient.suppression_id is None
    assert with_recipient.event["recipient_hash"]
    assert with_recipient.suppression_id is not None
    assert mail_store.is_suppressed(email="body@example.test", scope="digest")
    inbound_store.close()
    mail_store.close()


def test_inbound_store_rejects_auto_executed_events_and_accepts_memory_store() -> None:
    """The persistence boundary refuses inbound records claiming side effects."""
    inbound_store = SQLiteInboundMailStore(":memory:")
    assert inbound_store.path == ":memory:"
    with pytest.raises(ValueError, match="auto-execute"):
        inbound_store.record_event(
            {
                "mailbox_role": "support",
                "provider_message_id": "<bad@example.test>",
                "classification": "support",
                "subject_hash": "subject",
                "payload_hash": "payload",
                "auto_executed": True,
            }
        )
    stored = inbound_store.record_event(
        {
            "mailbox_role": "support",
            "provider_message_id": "<typed@example.test>",
            "classification": "support",
            "subject_hash": "subject",
            "payload_hash": "payload",
            "has_attachments": "",
            "attachment_count": "2",
            "action_required": "",
            "metadata": {},
        }
    )
    fallback = inbound_store.record_event(
        {
            "mailbox_role": "support",
            "provider_message_id": "<fallback@example.test>",
            "classification": "support",
            "subject_hash": "subject",
            "payload_hash": "payload",
            "attachment_count": object(),
            "metadata": {},
        }
    )
    assert stored["attachment_count"] == 2
    assert stored["has_attachments"] is False
    assert stored["action_required"] is False
    assert fallback["attachment_count"] == 0
    inbound_store.close()


def test_imap_intake_gate_is_disabled_by_default_and_requires_credentials(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """IMAP polling remains unavailable until runtime readiness is explicit."""
    with pytest.raises(ValueError, match="at least 60 seconds"):
        IMAPIntakeConfig(poll_interval_seconds=30)

    disabled = build_imap_intake(IMAPIntakeConfig())

    with pytest.raises(RuntimeError, match="disabled"):
        disabled.poll()

    readiness = tmp_path / "mail-readiness.json"
    _write_readiness_report(readiness)
    monkeypatch.setenv("FLUCTARA_IMAP_ALLOW_REAL_POLL", "true")
    monkeypatch.delenv("FLUCTARA_IMAP_BOUNCES_USERNAME", raising=False)
    monkeypatch.delenv("FLUCTARA_IMAP_BOUNCES_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="credentials"):
        build_imap_intake(
            IMAPIntakeConfig(
                enabled=True,
                username_env="FLUCTARA_IMAP_BOUNCES_USERNAME",
                password_env="FLUCTARA_IMAP_BOUNCES_PASSWORD",
                readiness_report_path=readiness,
            )
        )

    monkeypatch.setenv("FLUCTARA_IMAP_BOUNCES_USERNAME", "bounces@fluctara.com")
    monkeypatch.setenv("FLUCTARA_IMAP_BOUNCES_PASSWORD", "secret")
    monkeypatch.delenv("FLUCTARA_IMAP_ALLOW_REAL_POLL", raising=False)
    with pytest.raises(RuntimeError, match="real polling flag"):
        build_imap_intake(
            IMAPIntakeConfig(
                enabled=True,
                username_env="FLUCTARA_IMAP_BOUNCES_USERNAME",
                password_env="FLUCTARA_IMAP_BOUNCES_PASSWORD",
                readiness_report_path=readiness,
            )
        )

    monkeypatch.setenv("FLUCTARA_IMAP_ALLOW_REAL_POLL", "true")
    enabled = build_imap_intake(
        IMAPIntakeConfig(
            enabled=True,
            username_env="FLUCTARA_IMAP_BOUNCES_USERNAME",
            password_env="FLUCTARA_IMAP_BOUNCES_PASSWORD",
            readiness_report_path=readiness,
        )
    )
    assert enabled is not disabled


def test_imap_intake_polls_bounded_adapter_and_records_review_events(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Enabled IMAP intake ingests only the configured max message count."""
    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))
    service = InboundMailIntakeService(inbound_store, mail_store)
    readiness = tmp_path / "mail-readiness.json"
    _write_readiness_report(readiness)
    monkeypatch.setenv("FLUCTARA_IMAP_ALLOW_REAL_POLL", "true")
    monkeypatch.setenv("FLUCTARA_IMAP_SUPPORT_USERNAME", "support@fluctara.com")
    monkeypatch.setenv("FLUCTARA_IMAP_SUPPORT_PASSWORD", "secret")
    adapter = FakeMailboxAdapter(
        [
            InboundMailMessage(
                mailbox_role="support",
                provider_message_id="<support-1@example.test>",
                sender="customer@example.test",
                recipients=("support@fluctara.com",),
                subject="Support request",
                headers={"Message-ID": "<support-1@example.test>"},
                text_body="Please review.",
            ),
            InboundMailMessage(
                mailbox_role="support",
                provider_message_id="<support-2@example.test>",
                sender="customer@example.test",
                recipients=("support@fluctara.com",),
                subject="Attached file",
                headers={"Message-ID": "<support-2@example.test>"},
                text_body="See attachment.",
                attachment_count=1,
            ),
            InboundMailMessage(
                mailbox_role="support",
                provider_message_id="<support-3@example.test>",
                sender="customer@example.test",
                recipients=("support@fluctara.com",),
                subject="Past cap",
                headers={"Message-ID": "<support-3@example.test>"},
                text_body="Do not ingest in this poll.",
            ),
        ]
    )
    intake = build_imap_intake(
        IMAPIntakeConfig(
            enabled=True,
            mailbox_role="support",
            username_env="FLUCTARA_IMAP_SUPPORT_USERNAME",
            password_env="FLUCTARA_IMAP_SUPPORT_PASSWORD",
            readiness_report_path=readiness,
            max_messages=2,
        ),
        service=service,
        mailbox_adapter=adapter,
    )

    results = intake.poll()

    assert len(results) == 2
    assert adapter.calls == [
        {
            "role": "support",
            "username": "support@fluctara.com",
            "password_seen": True,
            "limit": 2,
        }
    ]
    assert [event["classification"] for event in inbound_store.list_events()] == [
        "support",
        "blocked_attachment",
    ]
    assert all(result.event["auto_executed"] is False for result in results)
    later = intake.poll()
    assert [result.event["provider_message_id"] for result in later] == ["<support-3@example.test>"]
    assert intake.poll() == []
    assert len(inbound_store.list_events()) == 3
    inbound_store.close()
    mail_store.close()


def test_provider_exposes_inbound_store_and_service(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The inbound service is wired through the same configured mail DB path."""
    reset_mail_provider(close_store=True)
    mail_db = tmp_path / "configured-mail.db"
    monkeypatch.setenv("FLUCTARA_MAIL_DB_PATH", str(mail_db))

    inbound_store = get_inbound_mail_store()
    inbound_service = get_inbound_mail_service()

    assert inbound_store.path == str(mail_db)
    assert isinstance(inbound_service, InboundMailIntakeService)
    assert get_inbound_mail_store() is inbound_store
    assert get_inbound_mail_service() is inbound_service
    reset_mail_provider(close_store=True)


def _bounce(text_body: str, headers: dict[str, str] | None = None) -> InboundMailMessage:
    """Return a delivery report with the given body and headers."""
    return InboundMailMessage(
        mailbox_role="bounces",
        provider_message_id=f"<{hashlib.sha256(text_body.encode()).hexdigest()[:16]}@mx.example>",
        sender="mailer-daemon@mx.example",
        recipients=("bounces@fluctara.com",),
        subject="Delivery Status Notification (Failure)",
        headers=headers or {},
        text_body=text_body,
    )


def test_every_permanently_failed_recipient_is_suppressed(tmp_path: Path) -> None:
    """Failed and 5.x.x recipients are suppressed; delayed ones are not; counts are kept."""
    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))
    service = InboundMailIntakeService(inbound_store, mail_store)
    for number, address in enumerate(("one@example.test", "three@third.test", "b@two.test")):
        record_sent_mail(mail_store, address, key=f"sent-{number}")
    report = "\n\n".join(
        [
            "Reporting-MTA: dns; mx.example",
            "Final-Recipient: rfc822; One@Example.test\nAction: failed\nStatus: 5.1.1",
            "Final-Recipient: rfc822; two@other.test\nAction: delayed\nStatus: 4.4.1",
            "Original-Recipient: rfc822; three@third.test\nStatus: 5.2.2",
            "Final-Recipient: rfc822; one@example.test\nAction: failed",
            "Final-Recipient: x400; not-an-address\nAction: failed",
        ]
    )
    result = service.ingest(_bounce(report))
    for address, suppressed in (
        ("one@example.test", True),
        ("three@third.test", True),
        ("two@other.test", False),
    ):
        assert mail_store.is_suppressed(email=address, scope="research") is suppressed
    metadata = result.event["metadata"]
    assert metadata["failed_recipient_count"] == 2
    assert metadata["failed_recipient_domains"] == ["example.test", "third.test"]
    assert metadata["failed_recipient_domain"] == "example.test"
    assert metadata["verified_failed_recipient_count"] == 2
    header = service.ingest(
        _bounce("", {"X-Failed-Recipients": "a@one.test, B <b@two.test>, , a@one.test"})
    )
    assert header.event["metadata"]["failed_recipient_count"] == 2
    assert mail_store.is_suppressed(email="b@two.test", scope="digest")
    delayed = service.ingest(_bounce("Final-Recipient: rfc822; late@x.test\nAction: delayed"))
    assert delayed.suppression_id is None and delayed.event["recipient_hash"] is None
    inbound_store.close()
    mail_store.close()


def test_a_forged_bounce_suppresses_only_recipients_mail_was_sent_to(tmp_path: Path) -> None:
    """A report naming addresses FLUCTARA never wrote to suppresses nothing for them.

    Anyone can send a message that looks like a bounce; without this check one report could
    silence optional mail for any list of addresses.
    """
    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))
    service = InboundMailIntakeService(inbound_store, mail_store)
    record_sent_mail(mail_store, "customer@example.test", key="sent-customer")
    mail_store.enqueue_message(
        {
            "id": "outbox-queued",
            "user_id": None,
            "to_email": "queued@example.test",
            "sender_role": "no-reply",
            "from_email": "no-reply@fluctara.com",
            "reply_to_email": None,
            "template_key": "account.notice",
            "template_version": 1,
            "class": "account",
            "locale": "en",
            "subject": "Notice",
            "body_hash": "hash",
            "metadata": {},
            "idempotency_key": "queued-only",
        }
    )
    forged = service.ingest(
        _bounce(
            "",
            {
                "X-Failed-Recipients": (
                    "victim@example.test, queued@example.test, customer@example.test"
                )
            },
        )
    )
    assert not mail_store.is_suppressed(email="victim@example.test", scope="marketing")
    assert not mail_store.is_suppressed(email="queued@example.test", scope="marketing")
    assert mail_store.is_suppressed(email="customer@example.test", scope="marketing")
    metadata = forged.event["metadata"]
    assert (metadata["failed_recipient_count"], metadata["verified_failed_recipient_count"]) == (
        3,
        1,
    )
    unverified = service.ingest(_bounce("Final-Recipient: rfc822; stranger@x.test\nAction: failed"))
    assert unverified.suppression_id is None
    assert unverified.event["suppression_scope"] is None
    assert unverified.event["recipient_hash"] is not None
    inbound_store.close()
    mail_store.close()


def test_one_bounce_considers_at_most_the_recipient_limit(tmp_path: Path) -> None:
    """A report listing more recipients than the limit checks only the first of them."""
    from fluctara.mail.inbound import MAX_BOUNCE_RECIPIENTS

    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))
    service = InboundMailIntakeService(inbound_store, mail_store)
    addresses = [f"user{number}@example.test" for number in range(MAX_BOUNCE_RECIPIENTS + 5)]
    record_sent_mail(mail_store, addresses[-1], key="sent-last")
    record_sent_mail(mail_store, addresses[0], key="sent-first")
    result = service.ingest(_bounce("", {"X-Failed-Recipients": ", ".join(addresses)}))
    assert result.event["metadata"]["failed_recipient_count"] == MAX_BOUNCE_RECIPIENTS
    assert mail_store.is_suppressed(email=addresses[0], scope="digest")
    assert not mail_store.is_suppressed(email=addresses[-1], scope="digest")
    inbound_store.close()
    mail_store.close()


def test_a_report_line_built_to_backtrack_is_parsed_in_linear_time(tmp_path: Path) -> None:
    """A megabyte of repeated ``@`` in a recipient field is read at once and names nobody."""
    import time

    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))
    service = InboundMailIntakeService(inbound_store, mail_store)
    hostile = "Final-Recipient: rfc822; " + "a@" * 500_000 + " x\nAction: failed"
    started = time.perf_counter()
    result = service.ingest(_bounce(hostile))
    # The earlier pattern took 2.7 s for 16 000 characters and grows with their square.
    assert time.perf_counter() - started < 5.0
    assert result.event["recipient_hash"] is None
    inbound_store.close()
    mail_store.close()


def test_repeated_suppression_returns_the_stored_entry_id(tmp_path: Path) -> None:
    """Suppressing an address twice keeps and returns the first entry's ID."""
    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    first = mail_store.add_suppression(
        email="User@Example.test", scope="marketing", reason="hard_bounce", source="imap_bounce"
    )
    second = mail_store.add_suppression(
        email="user@example.test", scope="marketing", reason="complaint", source="manual"
    )
    assert first == second
    assert mail_store.is_suppressed(email="user@example.test", scope="marketing")
    mail_store.close()


def test_configured_intake_refuses_to_poll_while_disabled(tmp_path: Path) -> None:
    """A configured adapter still refuses to poll when its configuration is disabled."""
    from fluctara.mail.inbound import ConfiguredIMAPIntake

    mail_store = SQLiteMailStore(str(tmp_path / "mail.db"))
    inbound_store = SQLiteInboundMailStore(str(tmp_path / "mail.db"))
    intake = ConfiguredIMAPIntake(
        IMAPIntakeConfig(),
        InboundMailIntakeService(inbound_store, mail_store),
        FakeMailboxAdapter([]),
    )
    with pytest.raises(RuntimeError, match="disabled"):
        intake.poll()
    inbound_store.close()
    mail_store.close()


def test_imap_gate_refuses_every_unsafe_configuration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Role, TLS, message cap and readiness report must all permit polling."""
    with pytest.raises(ValueError, match="between 1 and 100"):
        IMAPIntakeConfig(max_messages=101)
    monkeypatch.setenv("FLUCTARA_IMAP_ALLOW_REAL_POLL", "true")
    monkeypatch.setenv("FLUCTARA_IMAP_BOUNCES_USERNAME", "bounces@fluctara.com")
    monkeypatch.setenv("FLUCTARA_IMAP_BOUNCES_PASSWORD", "secret")
    monkeypatch.delenv("FLUCTARA_MAIL_READINESS_REPORT_PATH", raising=False)
    with pytest.raises(RuntimeError, match="not allowlisted"):
        build_imap_intake(IMAPIntakeConfig(enabled=True, mailbox_role="marketing"))
    with pytest.raises(RuntimeError, match="TLS verification is required before polling"):
        build_imap_intake(IMAPIntakeConfig(enabled=True, tls=False))
    with pytest.raises(RuntimeError, match="readiness report is required"):
        build_imap_intake(IMAPIntakeConfig(enabled=True))
    unreadable = tmp_path / "missing.json"
    monkeypatch.setenv("FLUCTARA_MAIL_READINESS_REPORT_PATH", str(unreadable))
    with pytest.raises(RuntimeError, match="unreadable"):
        build_imap_intake(IMAPIntakeConfig(enabled=True))
    refusing = tmp_path / "refusing.json"
    _write_readiness_report(refusing, deployment_safe=False)
    monkeypatch.setenv("FLUCTARA_MAIL_READINESS_REPORT_PATH", str(refusing))
    with pytest.raises(RuntimeError, match="does not permit"):
        build_imap_intake(IMAPIntakeConfig(enabled=True))
