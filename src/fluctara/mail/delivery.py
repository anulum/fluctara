# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mail Delivery
"""Retry-safe delivery worker for queued mail rows."""

from __future__ import annotations

from typing import Any

from fluctara.mail.sqlite_store import SQLiteMailStore
from fluctara.mail.transport import MailTransport


class MailDeliveryWorker:
    """Deliver queued mail through a configured transport."""

    def __init__(self, store: SQLiteMailStore, transport: MailTransport) -> None:
        self._store = store
        self._transport = transport

    def deliver_next(self) -> dict[str, Any] | None:
        """Deliver the next queued message and update durable delivery state.

        Returns
        -------
        dict[str, Any] | None
            The outbox row that was attempted, or ``None`` when no due row is
            queued.
        """
        message = self._store.next_queued()
        if message is None:
            return None
        try:
            result = self._transport.deliver(message)
        except Exception as exc:
            self._store.mark_failed(str(message["id"]), str(exc))
            raise
        self._store.mark_sent(
            str(message["id"]),
            result.provider_message_id,
            result.event_type,
        )
        return message
