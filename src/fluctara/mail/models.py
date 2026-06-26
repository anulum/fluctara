# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Models
"""Shared typed value objects for the mail subsystem."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, TypeAlias

MessageClass: TypeAlias = Literal[
    "security",
    "account",
    "billing",
    "product_notice",
    "operational",
    "digest",
    "research",
    "marketing",
]

REQUIRED_MESSAGE_CLASSES: frozenset[MessageClass] = frozenset(
    {"security", "account", "billing", "product_notice", "operational"}
)
OPTIONAL_MESSAGE_CLASSES: frozenset[MessageClass] = frozenset(
    {"digest", "research", "marketing"}
)


@dataclass(frozen=True)
class MailQueueRequest:
    """Request to render, policy-check, and persist a queued mail message.

    Parameters
    ----------
    template_key:
        Approved template key, for example ``account.email_verification``.
    message_class:
        Declared purpose class. It must match the stored template class.
    sender_role:
        Sender identity role such as ``no-reply`` or ``updates``.
    to_email:
        Recipient address.
    user_id:
        Optional internal user ID associated with the recipient.
    locale:
        Locale requested for the template lookup.
    variables:
        Structured render variables required by the template.
    idempotency_key:
        Stable key preventing duplicate mail for the same domain event.
    metadata:
        Non-body metadata for audit, filtering, and delivery context.
    """

    template_key: str
    message_class: MessageClass
    sender_role: str
    to_email: str
    user_id: str | None
    locale: str
    variables: Mapping[str, object]
    idempotency_key: str
    metadata: Mapping[str, object] = field(default_factory=dict)
