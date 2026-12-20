# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Transport
"""Mail transport implementations and real-send gating."""

from __future__ import annotations

import json
import os
import smtplib
import ssl
from collections.abc import Mapping
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path
from typing import Any, Protocol, cast


class MailDeliveryError(RuntimeError):
    """Base error raised when a transport cannot deliver a queued message.

    It subclasses ``RuntimeError`` so existing call sites that catch
    ``RuntimeError`` keep working, while the delivery worker can branch on the
    permanent/transient subclasses to choose between dead-lettering and a
    backed-off retry.
    """


class PermanentMailDeliveryError(MailDeliveryError):
    """Delivery failure that retrying cannot fix (5xx, refused recipient, config).

    The worker dead-letters the outbox row instead of scheduling a retry.
    """


class TransientMailDeliveryError(MailDeliveryError):
    """Delivery failure that may succeed later (connection drop, 4xx, timeout).

    The worker reschedules the outbox row with exponential backoff until the
    retry budget is exhausted.
    """


@dataclass(frozen=True)
class MailTransportResult:
    """Result returned by a mail transport delivery attempt."""

    provider_message_id: str
    event_type: str


class MailTransport(Protocol):
    """Protocol implemented by durable mail delivery transports."""

    def deliver(self, message: Mapping[str, Any]) -> MailTransportResult:
        """Deliver a queued message and return provider metadata."""
        ...


class SMTPClient(Protocol):
    """Subset of ``smtplib.SMTP`` used by the production SMTP transport."""

    def __enter__(self) -> SMTPClient:
        """Enter the SMTP client context."""
        ...

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        """Close the SMTP client context."""

    def ehlo(self) -> tuple[int, bytes]:
        """Send EHLO to the server."""
        ...

    def starttls(self, *, context: ssl.SSLContext) -> tuple[int, bytes]:
        """Upgrade the connection with STARTTLS."""
        ...

    def login(self, username: str, password: str) -> tuple[int, bytes]:
        """Authenticate to the SMTP provider."""
        ...

    def send_message(self, message: EmailMessage) -> dict[str, tuple[int, bytes]]:
        """Send an RFC 5322 message."""
        ...


class SMTPFactory(Protocol):
    """Factory for SMTP clients."""

    def __call__(self, host: str, port: int, *, timeout: float) -> SMTPClient:
        """Create an SMTP client for ``host`` and ``port``."""
        ...


class SinkMailTransport:
    """Production sink transport used by tests, development, and staging gates."""

    def deliver(self, message: Mapping[str, Any]) -> MailTransportResult:
        """Record a deterministic sink delivery without network access."""
        return MailTransportResult(
            provider_message_id=f"sink:{message['id']}",
            event_type="sink_delivered",
        )


@dataclass(frozen=True)
class SMTPCredentials:
    """SMTP login credentials for one approved sender mailbox."""

    username: str
    password: str


@dataclass(frozen=True)
class SMTPMailTransportConfig:
    """Configuration for the STARTTLS-only SMTP transport."""

    host: str
    port: int
    username: str
    password: str
    timeout_seconds: float = 10.0
    starttls_required: bool = True
    role_credentials: Mapping[str, SMTPCredentials] | None = None


class SMTPMailTransport:
    """SMTP transport for provider-gated durable outbox delivery."""

    def __init__(
        self,
        config: SMTPMailTransportConfig,
        *,
        smtp_factory: SMTPFactory | None = None,
    ) -> None:
        """Configure the SMTP connection factory and transport settings."""
        self._config = config
        self._smtp_factory = smtp_factory or _create_smtp_client

    def deliver(self, message: Mapping[str, Any]) -> MailTransportResult:
        """Deliver one durable outbox row through STARTTLS SMTP.

        The SMTP username must match the queued sender mailbox. This prevents a
        compromised configuration from sending one approved identity through a
        different provider account unless a future reviewed alias rule exists.
        """
        credentials = self._credentials_for_message(message)
        from_email = _normalise_email(str(message.get("from_email", "")))
        if from_email != _normalise_email(credentials.username):
            raise PermanentMailDeliveryError("SMTP sender identity mismatch")
        if not self._config.starttls_required:
            raise PermanentMailDeliveryError("SMTP STARTTLS is required")
        text_body = message.get("text_body")
        if not isinstance(text_body, str) or not text_body:
            raise PermanentMailDeliveryError("SMTP delivery requires a rendered durable text body")

        email_message = _build_email_message(message, text_body)
        context = ssl.create_default_context()
        try:
            with self._smtp_factory(
                self._config.host,
                self._config.port,
                timeout=self._config.timeout_seconds,
            ) as smtp:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
                smtp.login(credentials.username, credentials.password)
                refused = smtp.send_message(email_message)
        except (OSError, smtplib.SMTPException) as exc:
            detail = _smtp_error_message(exc, secret=credentials.password)
            if _is_permanent_smtp_error(exc):
                raise PermanentMailDeliveryError(detail) from exc
            raise TransientMailDeliveryError(detail) from exc
        if refused:
            raise PermanentMailDeliveryError(
                f"SMTP delivery failed: refused_recipients={len(refused)}"
            )
        return MailTransportResult(
            provider_message_id=f"smtp:{email_message['Message-ID']}",
            event_type="smtp_delivered",
        )

    def _credentials_for_message(self, message: Mapping[str, Any]) -> SMTPCredentials:
        role = str(message.get("sender_role", "")).strip().lower()
        role_credentials = self._config.role_credentials or {}
        if role in role_credentials:
            return role_credentials[role]
        return SMTPCredentials(self._config.username, self._config.password)


def build_mail_transport(name: str, *, allow_real_send: bool) -> MailTransport:
    """Build a mail transport while enforcing the real-send safety gate.

    Parameters
    ----------
    name : str
        Transport name from configuration.
    allow_real_send : bool
        Explicit production gate. Real SMTP is rejected unless this is true and
        a provider readiness implementation is present.

    Returns
    -------
    MailTransport
        Sink transport for non-real-send environments.

    Raises
    ------
    RuntimeError
        If SMTP is requested without the explicit real-send gate.
    ValueError
        No mail transport matches the configured name.

    Notes
    -----
    ``NotImplementedError`` — If SMTP is requested before delivery is wired to the
    provider readiness and controlled seed-message gates.
    """
    normalised = name.strip().lower()
    if normalised in {"", "sink"}:
        return SinkMailTransport()
    if normalised == "smtp":
        if not allow_real_send:
            raise RuntimeError("SMTP transport requires the real-send gate")
        _require_readiness_report_from_env()
        return SMTPMailTransport(_smtp_config_from_env())
    raise ValueError(f"unknown mail transport: {name}")


def _build_email_message(message: Mapping[str, Any], text_body: str) -> EmailMessage:
    email_message = EmailMessage()
    from_email = str(message["from_email"])
    email_message["From"] = from_email
    email_message["To"] = str(message["to_email"])
    reply_to = message.get("reply_to_email")
    if reply_to:
        email_message["Reply-To"] = str(reply_to)
    email_message["Subject"] = str(message["subject"])
    email_message["Message-ID"] = make_msgid(domain=from_email.split("@", 1)[-1])
    email_message.set_content(text_body)
    html_body = message.get("html_body")
    if isinstance(html_body, str) and html_body:
        email_message.add_alternative(html_body, subtype="html")
    return email_message


def _create_smtp_client(host: str, port: int, *, timeout: float) -> SMTPClient:
    return cast(SMTPClient, smtplib.SMTP(host, port, timeout=timeout))


def _smtp_config_from_env() -> SMTPMailTransportConfig:
    username = _required_env("FLUCTARA_SMTP_USERNAME")
    password = _required_env("FLUCTARA_SMTP_PASSWORD")
    starttls = os.environ.get("FLUCTARA_SMTP_STARTTLS", "true").strip().lower()
    if starttls != "true":
        raise RuntimeError("SMTP transport requires FLUCTARA_SMTP_STARTTLS=true")
    return SMTPMailTransportConfig(
        host=os.environ.get("FLUCTARA_SMTP_HOST", "mail.webhouse.sk"),
        port=_int_env("FLUCTARA_SMTP_PORT", 587),
        username=username,
        password=password,
        timeout_seconds=_float_env("FLUCTARA_SMTP_TIMEOUT_SECONDS", 10.0),
        starttls_required=True,
        role_credentials=_role_credentials_from_env(),
    )


def _role_credentials_from_env() -> dict[str, SMTPCredentials]:
    credentials: dict[str, SMTPCredentials] = {}
    for role in (
        "no-reply",
        "security",
        "support",
        "billing",
        "privacy",
        "legal",
        "updates",
        "alerts",
        "bounces",
    ):
        env_role = role.upper().replace("-", "_")
        username = os.environ.get(f"FLUCTARA_SMTP_{env_role}_USERNAME", "").strip()
        password = os.environ.get(f"FLUCTARA_SMTP_{env_role}_PASSWORD", "").strip()
        if username or password:
            if not username or not password:
                raise RuntimeError(f"SMTP transport requires complete {role} credentials")
            credentials[role] = SMTPCredentials(username, password)
    return credentials


def _require_readiness_report_from_env() -> None:
    report_path = os.environ.get("FLUCTARA_MAIL_READINESS_REPORT_PATH", "").strip()
    if not report_path:
        raise RuntimeError("SMTP transport requires a provider readiness report")
    try:
        payload = json.loads(Path(report_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("SMTP transport requires a readable provider readiness report") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("SMTP transport readiness report is malformed")
    if payload.get("deployment_safe") is not True or payload.get("real_send_ready") is not True:
        raise RuntimeError("SMTP transport requires provider readiness success")


def _required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"SMTP transport requires {name}")
    return value


def _int_env(name: str, default: int) -> int:
    value = os.environ.get(name, "").strip()
    if not value:
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise RuntimeError(f"SMTP transport requires integer {name}") from exc


def _float_env(name: str, default: float) -> float:
    value = os.environ.get(name, "").strip()
    if not value:
        return default
    try:
        parsed = float(value)
    except ValueError as exc:
        raise RuntimeError(f"SMTP transport requires numeric {name}") from exc
    if parsed <= 0:
        raise RuntimeError(f"SMTP transport requires positive {name}")
    return parsed


def _is_permanent_smtp_error(exc: BaseException) -> bool:
    """Classify an SMTP failure as permanent so the worker skips pointless retries.

    A 5xx SMTP status (bad credentials, mailbox does not exist, message rejected)
    will not change on retry, so it is permanent. A 4xx status, a connection
    error, or an ``smtplib`` exception with no numeric status is treated as
    transient and eligible for backed-off retry.

    ``SMTPRecipientsRefused`` (raised when every recipient is rejected) carries no
    ``smtp_code``; its per-recipient 5xx codes live in ``recipients``. These are
    single-recipient messages, so a 5xx there is a hard, non-retryable rejection
    and must be permanent — otherwise a bad mailbox burns the whole retry budget.
    """
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codes = [code for code, _ in exc.recipients.values()]
        return bool(codes) and all(500 <= code < 600 for code in codes)
    code = getattr(exc, "smtp_code", None)
    if isinstance(code, int):
        return 500 <= code < 600
    return False


def _smtp_error_message(exc: BaseException, *, secret: str) -> str:
    detail = str(exc).replace(secret, "[redacted]")
    return f"SMTP delivery failed: {detail[:220]}"


def _normalise_email(email: str) -> str:
    return email.strip().lower()
