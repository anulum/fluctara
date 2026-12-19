# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Inbound Mail Intake
"""Inbound mail classification, bounce handling, and gated IMAP intake.

IMAP polling
    The real adapter connects over TLS with certificate and host-name verification and a
    30-second socket timeout, opens ``INBOX`` read-only and never sets flags (it fetches
    with ``BODY.PEEK[]``). Every message is identified by the mailbox's ``UIDVALIDITY``
    and its UID (``imap:<uidvalidity>:<uid>``), so a message is ingested once whether or not
    it carries a ``Message-ID``, and each poll takes the oldest messages not yet ingested,
    at most ``max_messages``. Mail read by people in a role mailbox is left as they left it.

    A message larger than ``IMAP_MAX_MESSAGE_BYTES`` is not downloaded whole: only its header
    is fetched, its body is withheld, and the event records its size for review.

Bounces
    A bounce names permanently failed recipients: each address in ``X-Failed-Recipients``,
    or each delivery-status block whose ``Action`` is ``failed`` or whose ``Status`` is a
    5.x.x code; delayed-delivery notices name none. Anyone can send a message that looks
    like a bounce, so optional mail is suppressed only for failed recipients FLUCTARA has
    sent mail to, and at most ``MAX_BOUNCE_RECIPIENTS`` recipients of one bounce are
    considered. The event keeps the hash of the first failed recipient, the count and domains
    of the recipients considered, and how many of them were verified and suppressed.
"""

from __future__ import annotations

import hashlib
import imaplib
import json
import os
import re
import ssl
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage, Message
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
#: Socket timeout for IMAP connections, in seconds.
IMAP_TIMEOUT_SECONDS = 30.0
#: Largest message downloaded whole; larger messages are read from their header only.
IMAP_MAX_MESSAGE_BYTES = 10 * 1024 * 1024
#: Most failed recipients of one bounce that are checked and suppressed.
MAX_BOUNCE_RECIPIENTS = 100
_DSN_FIELD_RE = re.compile(r"^([A-Za-z-]+):\s*(.*)$")
# One run of non-space characters: a pattern with ``@`` between two such runs backtracks
# quadratically on a long line of repeated ``@``, which any sender can put in a report.
_DSN_ADDRESS_RE = re.compile(r"^rfc822;\s*(\S+)$", re.IGNORECASE)
_RFC822_SIZE_RE = re.compile(rb"RFC822\.SIZE (\d+)")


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
    size_bytes: int | None = None
    body_withheld: bool = False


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
        ...


class IMAPMailboxAdapter(Protocol):
    """Adapter boundary for provider IMAP mailboxes."""

    def fetch_messages(
        self,
        config: IMAPIntakeConfig,
        *,
        username: str,
        password: str,
        limit: int,
        is_ingested: Callable[[str], bool],
    ) -> list[InboundMailMessage]:
        """Fetch at most ``limit`` messages whose provider IDs are not yet ingested."""
        ...


class ConfiguredIMAPIntake:
    """Readiness-gated IMAP intake adapter."""

    def __init__(
        self,
        config: IMAPIntakeConfig,
        service: InboundMailIntakeService,
        mailbox_adapter: IMAPMailboxAdapter,
    ) -> None:
        """Bind the gate configuration, the intake service and the mailbox adapter."""
        self._config = config
        self._service = service
        self._mailbox_adapter = mailbox_adapter

    def poll(self) -> list[InboundMailIntakeResult]:
        """Fetch a bounded message batch and persist review events."""
        if not self._config.enabled:
            raise RuntimeError("IMAP intake is disabled until role mailboxes are ready")
        username = os.environ[self._config.username_env]
        password = os.environ[self._config.password_env]
        role = _normalise_role(self._config.mailbox_role)
        messages = self._mailbox_adapter.fetch_messages(
            self._config,
            username=username,
            password=password,
            limit=self._config.max_messages,
            is_ingested=lambda provider_id: self._service.is_ingested(role, provider_id),
        )
        return [self._service.ingest(message) for message in messages[: self._config.max_messages]]


class RealIMAPMailboxAdapter:
    """Bounded, read-only IMAP-over-TLS adapter for role mailboxes."""

    def fetch_messages(
        self,
        config: IMAPIntakeConfig,
        *,
        username: str,
        password: str,
        limit: int,
        is_ingested: Callable[[str], bool],
    ) -> list[InboundMailMessage]:
        """Fetch the oldest messages not yet ingested through verified IMAP TLS."""
        if not config.tls:
            raise RuntimeError("IMAP TLS verification is required for real polling")
        messages: list[InboundMailMessage] = []
        with imaplib.IMAP4_SSL(
            config.host,
            config.port,
            ssl_context=ssl.create_default_context(),
            timeout=IMAP_TIMEOUT_SECONDS,
        ) as mailbox:
            mailbox.login(username, password)
            status, _ = mailbox.select("INBOX", readonly=True)
            if status != "OK":
                raise RuntimeError("IMAP INBOX could not be opened read-only")
            uidvalidity = _uidvalidity(mailbox)
            status, search_data = mailbox.uid("SEARCH", "ALL")
            if status != "OK" or not search_data or not search_data[0]:
                return []
            for uid in cast(bytes, search_data[0]).split():
                provider_id = f"imap:{uidvalidity}:{uid.decode('ascii')}"
                if is_ingested(provider_id):
                    continue
                size = _message_size(mailbox, uid.decode("ascii"))
                whole = size is not None and size <= IMAP_MAX_MESSAGE_BYTES
                fetch_status, fetch_data = mailbox.uid(
                    "FETCH",
                    uid.decode("ascii"),
                    "(BODY.PEEK[])" if whole else "(BODY.PEEK[HEADER])",
                )
                raw = _first_message_payload(fetch_data) if fetch_status == "OK" else None
                if raw is None:
                    continue
                messages.append(
                    _parse_imap_message(
                        raw, config.mailbox_role, provider_id, size_bytes=size, withheld=not whole
                    )
                )
                if len(messages) >= limit:
                    break
        return messages


class InboundMailIntakeService:
    """Classify inbound mail and persist review-safe audit metadata."""

    def __init__(self, inbound_store: SQLiteInboundMailStore, mail_store: SQLiteMailStore) -> None:
        """Bind the inbound event store and the mail store that holds suppressions."""
        self._inbound_store = inbound_store
        self._mail_store = mail_store

    def ingest(self, message: InboundMailMessage) -> InboundMailIntakeResult:
        """Classify and persist one inbound message without auto-executing actions."""
        classification = _classify_message(message)
        failed_recipients = (
            _extract_failed_recipients(message)[:MAX_BOUNCE_RECIPIENTS]
            if classification == "bounce"
            else []
        )
        verified = [
            recipient for recipient in failed_recipients if self._mail_store.has_sent_to(recipient)
        ]
        suppression_id = None
        suppression_scope = None
        suppression_reason = None
        if verified:
            suppression_scope = "optional"
            suppression_reason = "hard_bounce"
            for recipient in verified:
                for scope in OPTIONAL_SUPPRESSION_SCOPES:
                    suppression_id = self._mail_store.add_suppression(
                        email=recipient,
                        scope=scope,
                        reason=suppression_reason,
                        source="imap_bounce",
                    )
        recipient_hash = _hash_text(failed_recipients[0]) if failed_recipients else None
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
                "metadata": _event_metadata(message, classification, failed_recipients, verified),
            }
        )
        return InboundMailIntakeResult(event=event, suppression_id=suppression_id)

    def is_ingested(self, mailbox_role: str, provider_message_id: str) -> bool:
        """Return whether a message from ``mailbox_role`` is already recorded."""
        return self._inbound_store.has_event(
            mailbox_role=_normalise_role(mailbox_role), provider_message_id=provider_message_id
        )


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
        """Keep the disabled configuration for diagnostics."""
        self._config = config

    def poll(self) -> list[InboundMailIntakeResult]:
        """Refuse polling while IMAP intake remains disabled."""
        raise RuntimeError("IMAP intake is disabled until role mailboxes are ready")


def _validate_imap_gate(config: IMAPIntakeConfig) -> None:
    """Refuse polling unless role, TLS, polling flag, credentials and readiness all allow it."""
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
    """Classify a message: attachments or a withheld body first, then bounces, then its role."""
    if message.attachment_count > 0 or message.body_withheld:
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
    """Return whether headers or subject mark the message as a delivery report."""
    headers = _normalised_headers(message.headers)
    content_type = headers.get("content-type", "")
    subject = message.subject.lower()
    return (
        "delivery-status" in content_type
        or "x-failed-recipients" in headers
        or subject.startswith("undelivered mail")
        or subject.startswith("delivery status notification")
    )


def _extract_failed_recipients(message: InboundMailMessage) -> list[str]:
    """Return the permanently failed recipients of a bounce, in order and without repeats."""
    headers = _normalised_headers(message.headers)
    header_recipients = headers.get("x-failed-recipients")
    if header_recipients:
        candidates = [_normalise_email(part) for part in header_recipients.split(",")]
    else:
        candidates = _dsn_failed_recipients(message.text_body)
    return list(dict.fromkeys(address for address in candidates if "@" in address))


def _dsn_failed_recipients(text_body: str) -> list[str]:
    """Return recipients of delivery-status blocks that report a permanent failure."""
    recipients: list[str] = []
    for block in re.split(r"\r?\n[ \t]*\r?\n", text_body):
        fields: dict[str, str] = {}
        for line in block.splitlines():
            match = _DSN_FIELD_RE.match(line.strip())
            if match is not None:
                fields.setdefault(match.group(1).lower(), match.group(2).strip())
        address = _DSN_ADDRESS_RE.match(
            fields.get("final-recipient") or fields.get("original-recipient") or ""
        )
        permanent = fields.get("action", "").lower() == "failed" or fields.get(
            "status", ""
        ).startswith("5.")
        if address is not None and permanent:
            recipients.append(_normalise_email(address.group(1)))
    return recipients


def _event_metadata(
    message: InboundMailMessage,
    classification: InboundClassification,
    failed_recipients: Sequence[str],
    verified_recipients: Sequence[str],
) -> dict[str, object]:
    """Return the bounded, body-free metadata stored with an event."""
    metadata: dict[str, object] = {
        "source": "imap",
        "provider": "webhouse",
        "classification": classification,
        "received_at": _normalise_datetime(message.received_at or datetime.now(UTC)).isoformat(),
        "recipient_count": len(message.recipients),
    }
    if failed_recipients:
        metadata["failed_recipient_domain"] = _email_domain(failed_recipients[0])
        metadata["failed_recipient_count"] = len(failed_recipients)
        metadata["failed_recipient_domains"] = sorted(
            {domain for domain in map(_email_domain, failed_recipients) if domain is not None}
        )
        metadata["verified_failed_recipient_count"] = len(verified_recipients)
    if message.size_bytes is not None:
        metadata["size_bytes"] = message.size_bytes
    if message.body_withheld:
        metadata["body_withheld"] = True
    return metadata


def _credentials_available(config: IMAPIntakeConfig) -> bool:
    """Return whether both credential environment variables are set and non-empty."""
    return bool(os.environ.get(config.username_env)) and bool(os.environ.get(config.password_env))


def _real_poll_allowed() -> bool:
    """Return whether the operator enabled real IMAP polling."""
    return os.environ.get("FLUCTARA_IMAP_ALLOW_REAL_POLL", "").strip().lower() == "true"


def _require_readiness_report(config: IMAPIntakeConfig) -> None:
    """Require a readable readiness report that marks deployment and DNS/TLS as ready."""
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
    if (
        not isinstance(payload, dict)
        or payload.get("deployment_safe") is not True
        or payload.get("dns_tls_ready") is not True
    ):
        raise RuntimeError("mail readiness report does not permit IMAP polling")
    _require_imap_endpoint(payload, config)


def _require_imap_endpoint(payload: dict[str, object], config: IMAPIntakeConfig) -> None:
    """Require the probed endpoint to match the operator's credential destination."""
    host = payload.get("imap_host")
    port = payload.get("imap_port")
    if not isinstance(host, str) or not host.strip() or host != config.host:
        raise RuntimeError("mail readiness report must verify the configured IMAP host")
    if type(port) is not int or not 1 <= port <= 65535 or port != config.port:
        raise RuntimeError("mail readiness report must verify the configured IMAP port")


def _uidvalidity(mailbox: imaplib.IMAP4) -> str:
    """Return the selected mailbox's UIDVALIDITY, refusing a server that omits it."""
    _, values = mailbox.response("UIDVALIDITY")
    value = values[0] if values else None
    if not isinstance(value, bytes) or not value.strip().isdigit():
        raise RuntimeError("IMAP server did not report UIDVALIDITY for INBOX")
    return value.strip().decode("ascii")


def _message_size(mailbox: imaplib.IMAP4, uid: str) -> int | None:
    """Return a message's ``RFC822.SIZE``, or ``None`` when the server does not report it."""
    status, data = mailbox.uid("FETCH", uid, "(RFC822.SIZE)")
    if status != "OK":
        return None
    for item in data:
        line = item[0] if isinstance(item, tuple) else item
        if isinstance(line, bytes) and (match := _RFC822_SIZE_RE.search(line)) is not None:
            return int(match.group(1))
    return None


def _first_message_payload(fetch_data: Sequence[object]) -> bytes | None:
    """Return the message bytes from an IMAP FETCH response."""
    for item in fetch_data:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes):
            return item[1]
    return None


def _parse_imap_message(
    raw: bytes,
    mailbox_role: str,
    provider_message_id: str,
    *,
    size_bytes: int | None = None,
    withheld: bool = False,
) -> InboundMailMessage:
    """Parse raw RFC 5322 bytes into an inbound message with its IMAP identity.

    ``withheld`` marks a message of which only the header was fetched; its body and
    attachments are unknown and reported as empty.
    """
    parsed = BytesParser(EmailMessage, policy=policy.default).parsebytes(raw)
    return InboundMailMessage(
        mailbox_role=mailbox_role,
        provider_message_id=provider_message_id,
        sender=str(parsed.get("From") or ""),
        recipients=tuple(_message_recipients(parsed)),
        subject=str(parsed.get("Subject") or ""),
        headers={str(key): str(value) for key, value in parsed.items()},
        text_body=_message_text(parsed),
        received_at=datetime.now(UTC),
        attachment_count=_attachment_count(parsed),
        size_bytes=size_bytes,
        body_withheld=withheld,
    )


def _message_recipients(message: EmailMessage) -> list[str]:
    """Return the To, Cc and Delivered-To addresses as written."""
    values: list[str] = []
    for key in ("To", "Cc", "Delivered-To"):
        raw = message.get(key)
        if raw:
            values.extend(part.strip() for part in str(raw).split(",") if part.strip())
    return values


def _message_text(message: EmailMessage) -> str:
    """Return the first plain-text body, followed by any delivery-status report fields.

    A delivery report (RFC 3464) keeps its per-recipient ``Final-Recipient``, ``Action`` and
    ``Status`` fields in a ``message/delivery-status`` part rather than in the text, so those
    fields are appended as blank-line separated blocks for bounce parsing.
    """
    if not message.is_multipart():
        return _decoded_text(message)
    text = ""
    reports: list[str] = []
    for part in message.walk():
        content_type = part.get_content_type()
        if content_type == "message/delivery-status":
            # The email package parses a delivery-status part into one header block per
            # message or recipient; each block is a Message of fields.
            blocks = cast(list[Message], part.get_payload())
            reports.extend(
                "\n".join(f"{name}: {value}" for name, value in block.items()) for block in blocks
            )
        elif not text and content_type == "text/plain" and part.get_filename() is None:
            text = _decoded_text(part)
    return "\n\n".join([text, *reports]) if reports else text


def _decoded_text(part: Message) -> str:
    """Return a non-multipart part's transfer-decoded payload as text in its charset."""
    # A non-multipart part always decodes to bytes (empty when it has no body).
    payload = cast(bytes, part.get_payload(decode=True))
    return payload.decode(part.get_content_charset() or "utf-8", errors="replace")


def _attachment_count(message: EmailMessage) -> int:
    """Count parts that are attachments or carry a file name."""
    count = 0
    for part in message.walk():
        disposition = part.get_content_disposition()
        if disposition == "attachment" or part.get_filename():
            count += 1
    return count


def _payload_hash(message: InboundMailMessage) -> str:
    """Hash normalised headers and body."""
    headers = _normalised_headers(message.headers)
    header_payload = "\n".join(f"{key}:{headers[key]}" for key in sorted(headers))
    return _hash_text(f"{header_payload}\n\n{message.text_body}")


def _normalised_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Return headers with lower-case, stripped names and stripped values."""
    return {str(key).strip().lower(): str(value).strip() for key, value in headers.items()}


def _email_domain(email: str) -> str | None:
    """Return the lower-case domain of an address, or ``None``."""
    parsed = parseaddr(email)[1] or email
    if "@" not in parsed:
        return None
    return parsed.rsplit("@", maxsplit=1)[1].strip().lower() or None


def _normalise_email(email: str) -> str:
    """Return the bare, lower-case address of an address field."""
    parsed = parseaddr(email)[1] or email
    return parsed.strip().lower()


def _normalise_role(role: str) -> str:
    """Return a stripped, lower-case mailbox role."""
    return role.strip().lower()


def _hash_text(value: str) -> str:
    """Return the SHA-256 hex digest of UTF-8 text."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _normalise_datetime(value: datetime) -> datetime:
    """Return an aware UTC datetime; naive values are taken as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
