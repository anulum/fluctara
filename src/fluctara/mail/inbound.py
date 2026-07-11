# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Inbound Mail Intake
"""Inbound mail classification, bounce handling, and gated IMAP intake."""

from __future__ import annotations

import hashlib
import imaplib
import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Literal, Protocol, cast

from fluctara.mail.inbound_store import SQLiteInboundMailStore
from fluctara.mail.sqlite_store import SQLiteMailStore

InboundClassification = Literal[
    "bounce",
    "support",
    "security",
    "privacy",
    "billing",
    "blocked_attachment",
    "unknown",
]

ROLE_CLASSIFICATIONS: frozenset[str] = frozenset({"support", "security", "privacy", "billing"})
ALLOWED_IMAP_ROLES: tuple[str, ...] = ("bounces", "support", "security", "privacy", "billing")
OPTIONAL_SUPPRESSION_SCOPES: tuple[str, ...] = ("digest", "research", "marketing")
FAILED_RECIPIENT_RE = re.compile(
    r"(?:Final-Recipient:\s*rfc822;|Original-Recipient:\s*rfc822;|X-Failed-Recipients:\s*)"
    r"\s*([A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,})",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class InboundMailMessage:
    """Provider-neutral inbound mail metadata passed from an IMAP adapter.

    Raw body text is accepted only for classification and hashing. The intake
    service persists hashes and bounded metadata, not the raw message body.
    """

    mailbox_role: str
    provider_message_id: str | None
    sender: str
    recipients: Sequence[str]
    subject: str
    headers: Mapping[str, str]
    text_body: str
    received_at: datetime | None = None
    attachment_count: int = 0


@dataclass(frozen=True)
class InboundMailIntakeResult:
    """Result of storing one inbound message."""

    event: dict[str, Any]
    suppression_id: str | None


@dataclass(frozen=True)
class IMAPIntakeConfig:
    """Runtime configuration for the WebHouse IMAP intake gate."""

    host: str = "mail.webhouse.sk"
    port: int = 993
    tls: bool = True
    enabled: bool = False
    mailbox_role: str = "bounces"
    allowed_roles: tuple[str, ...] = ALLOWED_IMAP_ROLES
    username_env: str = "FLUCTARA_IMAP_BOUNCES_USERNAME"
    password_env: str = "FLUCTARA_IMAP_BOUNCES_PASSWORD"
    readiness_report_path: Path | None = None
    max_messages: int = 25
    poll_interval_seconds: int = 300

    def __post_init__(self) -> None:
        """Reject unsafe polling frequencies before any IMAP client is built."""
        if self.poll_interval_seconds < 60:
            raise ValueError("IMAP intake poll interval must be at least 60 seconds")
        if self.max_messages < 1 or self.max_messages > 100:
            raise ValueError("IMAP intake max_messages must be between 1 and 100")


class IMAPIntake(Protocol):
    """Protocol implemented by disabled and future real IMAP intake adapters."""

    def poll(self) -> list[InboundMailIntakeResult]:
        """Poll the configured mailbox and ingest newly discovered messages."""


class IMAPMailboxAdapter(Protocol):
    """Adapter boundary for provider IMAP mailboxes."""

    def fetch_messages(
        self,
        config: IMAPIntakeConfig,
        *,
        username: str,
        password: str,
        limit: int,
    ) -> list[InboundMailMessage]:
        """Fetch at most ``limit`` messages from the configured mailbox."""


class ConfiguredIMAPIntake:
    """Readiness-gated IMAP intake adapter."""

    def __init__(
        self,
        config: IMAPIntakeConfig,
        service: InboundMailIntakeService,
        mailbox_adapter: IMAPMailboxAdapter,
    ) -> None:
        self._config = config
        self._service = service
        self._mailbox_adapter = mailbox_adapter

    def poll(self) -> list[InboundMailIntakeResult]:
        """Fetch a bounded message batch and persist review events."""
        if not self._config.enabled:
            raise RuntimeError("IMAP intake is disabled until role mailboxes are ready")
        username = os.environ[self._config.username_env]
        password = os.environ[self._config.password_env]
        messages = self._mailbox_adapter.fetch_messages(
            self._config,
            username=username,
            password=password,
            limit=self._config.max_messages,
        )
        return [self._service.ingest(message) for message in messages[: self._config.max_messages]]


class RealIMAPMailboxAdapter:
    """Bounded IMAP-over-TLS adapter for role mailboxes."""

    def fetch_messages(
        self,
        config: IMAPIntakeConfig,
        *,
        username: str,
        password: str,
        limit: int,
    ) -> list[InboundMailMessage]:
        """Fetch message metadata and text through IMAP TLS."""
        if not config.tls:
            raise RuntimeError("IMAP TLS verification is required for real polling")
        messages: list[InboundMailMessage] = []
        with imaplib.IMAP4_SSL(config.host, config.port) as mailbox:
            mailbox.login(username, password)
            mailbox.select("INBOX", readonly=True)
            status, search_data = mailbox.search(None, "UNSEEN")
            if status != "OK" or not search_data:
                return []
            message_ids = search_data[0].split()[:limit]
            for message_id in message_ids:
                fetch_status, fetch_data = mailbox.fetch(message_id, "(RFC822)")
                if fetch_status != "OK":
                    continue
                raw = _first_message_payload(fetch_data)
                if raw is None:
                    continue
                messages.append(_parse_imap_message(raw, config.mailbox_role))
        return messages


class InboundMailIntakeService:
    """Classify inbound mail and persist review-safe audit metadata."""

    def __init__(self, inbound_store: SQLiteInboundMailStore, mail_store: SQLiteMailStore) -> None:
        self._inbound_store = inbound_store
        self._mail_store = mail_store

    def ingest(self, message: InboundMailMessage) -> InboundMailIntakeResult:
        """Classify and persist one inbound message without auto-executing actions."""
        classification = _classify_message(message)
        failed_recipient = (
            _extract_failed_recipient(message) if classification == "bounce" else None
        )
        suppression_id = None
        suppression_scope = None
        suppression_reason = None
        if failed_recipient is not None:
            suppression_scope = "optional"
            suppression_reason = "hard_bounce"
            for scope in OPTIONAL_SUPPRESSION_SCOPES:
                suppression_id = self._mail_store.add_suppression(
                    email=failed_recipient,
                    scope=scope,
                    reason=suppression_reason,
                    source="imap_bounce",
                )
        recipient_hash = _hash_text(failed_recipient) if failed_recipient is not None else None
        event = self._inbound_store.record_event(
            {
                "mailbox_role": _normalise_role(message.mailbox_role),
                "provider_message_id": message.provider_message_id,
                "classification": classification,
                "sender_domain": _email_domain(message.sender),
                "recipient_hash": recipient_hash,
                "subject_hash": _hash_text(message.subject),
                "payload_hash": _payload_hash(message),
                "suppression_scope": suppression_scope,
                "suppression_reason": suppression_reason,
                "has_attachments": message.attachment_count > 0,
                "attachment_count": max(message.attachment_count, 0),
                "action_required": True,
                "auto_executed": False,
                "metadata": _event_metadata(message, classification, failed_recipient),
            }
        )
        return InboundMailIntakeResult(event=event, suppression_id=suppression_id)


def build_imap_intake(
    config: IMAPIntakeConfig,
    *,
    service: InboundMailIntakeService | None = None,
    mailbox_adapter: IMAPMailboxAdapter | None = None,
) -> IMAPIntake:
    """Build the readiness-gated IMAP intake adapter."""
    if not config.enabled:
        return _DisabledIMAPIntake(config)
    _validate_imap_gate(config)
    if service is None:
        from fluctara.mail.provider import get_inbound_mail_service

        service = get_inbound_mail_service()
    adapter = mailbox_adapter or RealIMAPMailboxAdapter()
    return ConfiguredIMAPIntake(config, service, adapter)


class _DisabledIMAPIntake:
    """Fail-closed intake object for the default disabled state."""

    def __init__(self, config: IMAPIntakeConfig) -> None:
        self._config = config

    def poll(self) -> list[InboundMailIntakeResult]:
        """Refuse polling while IMAP intake remains disabled."""
        raise RuntimeError("IMAP intake is disabled until role mailboxes are ready")


def _validate_imap_gate(config: IMAPIntakeConfig) -> None:
    role = _normalise_role(config.mailbox_role)
    allowed = {_normalise_role(value) for value in config.allowed_roles}
    if role not in allowed:
        raise RuntimeError("IMAP mailbox role is not allowlisted for polling")
    if not config.tls:
        raise RuntimeError("IMAP TLS verification is required before polling")
    if not _real_poll_allowed():
        raise RuntimeError("IMAP real polling flag must be enabled before polling")
    if not _credentials_available(config):
        raise RuntimeError("IMAP intake credentials are required before polling can be enabled")
    _require_readiness_report(config)


def _classify_message(message: InboundMailMessage) -> InboundClassification:
    if message.attachment_count > 0:
        return "blocked_attachment"
    if _is_bounce(message):
        return "bounce"
    role = _normalise_role(message.mailbox_role)
    if role in ROLE_CLASSIFICATIONS:
        # Guarded by the frozenset membership test above: every member of
        # ROLE_CLASSIFICATIONS is also an InboundClassification literal.
        return cast(InboundClassification, role)
    return "unknown"


def _is_bounce(message: InboundMailMessage) -> bool:
    headers = _normalised_headers(message.headers)
    content_type = headers.get("content-type", "")
    subject = message.subject.lower()
    return (
        "delivery-status" in content_type
        or "x-failed-recipients" in headers
        or subject.startswith("undelivered mail")
        or subject.startswith("delivery status notification")
    )


def _extract_failed_recipient(message: InboundMailMessage) -> str | None:
    headers = _normalised_headers(message.headers)
    header_recipient = headers.get("x-failed-recipients")
    if header_recipient:
        return _normalise_email(header_recipient)
    match = FAILED_RECIPIENT_RE.search(message.text_body)
    if match is None:
        return None
    return _normalise_email(match.group(1))


def _event_metadata(
    message: InboundMailMessage,
    classification: InboundClassification,
    failed_recipient: str | None,
) -> dict[str, object]:
    metadata: dict[str, object] = {
        "source": "imap",
        "provider": "webhouse",
        "classification": classification,
        "received_at": _normalise_datetime(message.received_at or datetime.now(UTC)).isoformat(),
        "recipient_count": len(message.recipients),
    }
    if failed_recipient is not None:
        metadata["failed_recipient_domain"] = _email_domain(failed_recipient)
    return metadata


def _credentials_available(config: IMAPIntakeConfig) -> bool:
    return bool(os.environ.get(config.username_env)) and bool(os.environ.get(config.password_env))


def _real_poll_allowed() -> bool:
    return os.environ.get("FLUCTARA_IMAP_ALLOW_REAL_POLL", "").strip().lower() == "true"


def _require_readiness_report(config: IMAPIntakeConfig) -> None:
    path = config.readiness_report_path
    if path is None:
        configured = os.environ.get("FLUCTARA_MAIL_READINESS_REPORT_PATH")
        path = Path(configured) if configured else None
    if path is None:
        raise RuntimeError("mail readiness report is required before IMAP polling")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("mail readiness report is unreadable") from exc
    if not bool(payload.get("deployment_safe")) or not bool(payload.get("dns_tls_ready")):
        raise RuntimeError("mail readiness report does not permit IMAP polling")


def _first_message_payload(fetch_data: Sequence[object]) -> bytes | None:
    for item in fetch_data:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes):
            return item[1]
    return None


def _parse_imap_message(raw: bytes, mailbox_role: str) -> InboundMailMessage:
    parsed = BytesParser(policy=policy.default).parsebytes(raw)
    assert isinstance(parsed, EmailMessage)
    return InboundMailMessage(
        mailbox_role=mailbox_role,
        provider_message_id=str(parsed.get("Message-ID") or ""),
        sender=str(parsed.get("From") or ""),
        recipients=tuple(_message_recipients(parsed)),
        subject=str(parsed.get("Subject") or ""),
        headers={str(key): str(value) for key, value in parsed.items()},
        text_body=_message_text(parsed),
        received_at=datetime.now(UTC),
        attachment_count=_attachment_count(parsed),
    )


def _message_recipients(message: EmailMessage) -> list[str]:
    values: list[str] = []
    for key in ("To", "Cc", "Delivered-To"):
        raw = message.get(key)
        if raw:
            values.extend(part.strip() for part in str(raw).split(",") if part.strip())
    return values


def _message_text(message: EmailMessage) -> str:
    if not message.is_multipart():
        payload = message.get_payload(decode=True)
        if isinstance(payload, bytes):
            return payload.decode(message.get_content_charset() or "utf-8", errors="replace")
        return str(message.get_payload())
    for part in message.walk():
        if part.get_content_type() == "text/plain" and part.get_filename() is None:
            payload = part.get_payload(decode=True)
            if isinstance(payload, bytes):
                return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    return ""


def _attachment_count(message: EmailMessage) -> int:
    count = 0
    for part in message.walk():
        disposition = part.get_content_disposition()
        if disposition == "attachment" or part.get_filename():
            count += 1
    return count


def _payload_hash(message: InboundMailMessage) -> str:
    headers = _normalised_headers(message.headers)
    header_payload = "\n".join(f"{key}:{headers[key]}" for key in sorted(headers))
    return _hash_text(f"{header_payload}\n\n{message.text_body}")


def _normalised_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {str(key).strip().lower(): str(value).strip() for key, value in headers.items()}


def _email_domain(email: str) -> str | None:
    parsed = parseaddr(email)[1] or email
    if "@" not in parsed:
        return None
    return parsed.rsplit("@", maxsplit=1)[1].strip().lower() or None


def _normalise_email(email: str) -> str:
    parsed = parseaddr(email)[1] or email
    return parsed.strip().lower()


def _normalise_role(role: str) -> str:
    return role.strip().lower()


def _hash_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _normalise_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
