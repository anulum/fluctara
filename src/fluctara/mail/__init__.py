# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Package
"""Durable, policy-gated mail automation boundaries."""

from __future__ import annotations

from fluctara.mail.delivery import (
    MailDeliveryAttempt,
    MailDeliveryWorker,
    MailDrainSummary,
)
from fluctara.mail.inbound import (
    IMAPIntakeConfig,
    InboundMailIntakeResult,
    InboundMailIntakeService,
    InboundMailMessage,
    build_imap_intake,
)
from fluctara.mail.inbound_store import SQLiteInboundMailStore
from fluctara.mail.policy import MailPolicyViolation
from fluctara.mail.provider import (
    get_inbound_mail_service,
    get_inbound_mail_store,
    get_mail_service,
    get_mail_store,
    get_mail_transport,
    reset_mail_provider,
)
from fluctara.mail.retry import MailRetryPolicy
from fluctara.mail.service import MailQueueRequest, MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.mail.transport import (
    MailDeliveryError,
    PermanentMailDeliveryError,
    SinkMailTransport,
    TransientMailDeliveryError,
    build_mail_transport,
)

__all__ = [
    "MailDeliveryAttempt",
    "MailDeliveryError",
    "MailDeliveryWorker",
    "MailDrainSummary",
    "MailRetryPolicy",
    "IMAPIntakeConfig",
    "InboundMailIntakeResult",
    "InboundMailIntakeService",
    "InboundMailMessage",
    "MailPolicyViolation",
    "MailQueueRequest",
    "MailService",
    "PermanentMailDeliveryError",
    "SQLiteInboundMailStore",
    "SQLiteMailStore",
    "SinkMailTransport",
    "TransientMailDeliveryError",
    "build_mail_transport",
    "build_imap_intake",
    "get_inbound_mail_service",
    "get_inbound_mail_store",
    "get_mail_service",
    "get_mail_store",
    "get_mail_transport",
    "reset_mail_provider",
]
