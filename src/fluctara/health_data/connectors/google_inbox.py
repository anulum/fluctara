# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Google Health notification inbox
"""Coalesce verified notifications into a durable request to rescan history.

Google supplies change windows without a unique delivery ID. Keep a bounded
replay window of fingerprints per binding. An older replay can request another
consent-checked scan. Neither UPSERT nor DELETE directly edits observations.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import astuple
from datetime import UTC, datetime

from fluctara.health_data.connectors.change_inbox import ChangeInbox, IdentityInUse
from fluctara.health_data.connectors.google_notifications import GoogleHealthEvent
from fluctara.health_data.connectors.google_records import GOOGLE_TYPES


def _fingerprint(event: GoogleHealthEvent) -> str:
    """Hash the typed event independent of JSON whitespace and field order."""
    return hashlib.sha256(json.dumps(astuple(event), default=str).encode()).hexdigest()


class GoogleIdentityInUse(IdentityInUse):
    """Another account owns this identity and must retain its provider grant."""


def _earliest(event: GoogleHealthEvent) -> datetime:
    """Anchor civil times at UTC for comparison before the caller adds a day's margin."""
    return min(start.replace(tzinfo=UTC) for start, _ in event.intervals)


class GoogleInbox(ChangeInbox):
    """Queue signed Google change intervals under the exact original consent."""

    _provider = "google_health"
    _entity = "google_inbox"
    _types = GOOGLE_TYPES
    _conflict = GoogleIdentityInUse

    def deliver(self, events: tuple[GoogleHealthEvent, ...]) -> None:
        """Accept only verified batches from GoogleHealthWebhook.receive."""
        groups: dict[str, list[tuple[str, str, datetime]]] = defaultdict(list)
        for event in events:
            groups[event.health_user_id].append(
                (event.data_type, _fingerprint(event), _earliest(event))
            )
        for identity, changes in groups.items():
            self._route(identity, changes)
