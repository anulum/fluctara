# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Package
"""Durable, policy-gated mail automation boundaries."""

from __future__ import annotations

from fluctara.mail.delivery import MailDeliveryWorker
from fluctara.mail.policy import MailPolicyViolation
from fluctara.mail.provider import (
    get_mail_service,
    get_mail_store,
    get_mail_transport,
    reset_mail_provider,
)
from fluctara.mail.service import MailQueueRequest, MailService
from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.mail.transport import SinkMailTransport, build_mail_transport

__all__ = [
    "MailDeliveryWorker",
    "MailPolicyViolation",
    "MailQueueRequest",
    "MailService",
    "SQLiteMailStore",
    "SinkMailTransport",
    "build_mail_transport",
    "get_mail_service",
    "get_mail_store",
    "get_mail_transport",
    "reset_mail_provider",
]
