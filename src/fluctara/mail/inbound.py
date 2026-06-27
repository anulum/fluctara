# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Inbound Mail Intake
"""Inbound mail classification, bounce handling, and disabled IMAP gates."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parseaddr
from typing import Any, Literal, Protocol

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
    username_env: str = "FLUCTARA_IMAP_BOUNCES_USERNAME"
    password_env: str = "FLUCTARA_IMAP_BOUNCES_PASSWORD"
    poll_interval_seconds: int = 300

    def __post_init__(self) -> None:
        """Reject unsafe polling frequencies before any IMAP client is built."""
        if self.poll_interval_seconds < 60:
            raise ValueError("IMAP intake poll interval must be at least 60 seconds")


class IMAPIntake(Protocol):
    """Protocol implemented by disabled and future real IMAP intake adapters."""

    def poll(self) -> list[InboundMailIntakeResult]:
        """Poll the configured mailbox and ingest newly discovered messages."""


class ConfiguredIMAPIntake:
    """Readiness-gated IMAP intake placeholder.

    This class deliberately performs no network I/O. Real WebHouse polling stays
    blocked until role mailboxes, credentials, and seed evidence are complete.
    """

    def __init__(self, config: IMAPIntakeConfig) -> None:
        self._config = config

    def poll(self) -> list[InboundMailIntakeResult]:
        """Refuse polling until the provider-readiness gate is completed."""
        if not self._config.enabled:
            raise RuntimeError("IMAP intake is disabled until role mailboxes are ready")
        raise NotImplementedError("IMAP polling remains blocked by the provider readiness gate")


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


def build_imap_intake(config: IMAPIntakeConfig) -> IMAPIntake:
    """Build the readiness-gated IMAP intake adapter."""
    if config.enabled and not _credentials_available(config):
        raise RuntimeError("IMAP intake credentials are required before polling can be enabled")
    return ConfiguredIMAPIntake(config)


def _classify_message(message: InboundMailMessage) -> InboundClassification:
    if message.attachment_count > 0:
        return "blocked_attachment"
    if _is_bounce(message):
        return "bounce"
    role = _normalise_role(message.mailbox_role)
    if role in ROLE_CLASSIFICATIONS:
        return role  # type: ignore[return-value]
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
