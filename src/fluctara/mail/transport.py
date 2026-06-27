# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Transport
"""Mail transport implementations and real-send gating."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class MailTransportResult:
    """Result returned by a mail transport delivery attempt."""

    provider_message_id: str
    event_type: str


class MailTransport(Protocol):
    """Protocol implemented by durable mail delivery transports."""

    def deliver(self, message: Mapping[str, Any]) -> MailTransportResult:
        """Deliver a queued message and return provider metadata."""


class SinkMailTransport:
    """Production sink transport used by tests, development, and staging gates."""

    def deliver(self, message: Mapping[str, Any]) -> MailTransportResult:
        """Record a deterministic sink delivery without network access."""
        return MailTransportResult(
            provider_message_id=f"sink:{message['id']}",
            event_type="sink_delivered",
        )


def build_mail_transport(name: str, *, allow_real_send: bool) -> MailTransport:
    """Build a mail transport while enforcing the real-send safety gate.

    Parameters
    ----------
    name:
        Transport name from configuration.
    allow_real_send:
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
    NotImplementedError
        If SMTP is requested before delivery is wired to the provider readiness
        and controlled seed-message gates.
    """
    normalised = name.strip().lower()
    if normalised in {"", "sink"}:
        return SinkMailTransport()
    if normalised == "smtp":
        if not allow_real_send:
            raise RuntimeError("SMTP transport requires the real-send gate")
        raise NotImplementedError(
            "SMTP transport requires provider readiness and controlled seed-message gates"
        )
    raise ValueError(f"unknown mail transport: {name}")
