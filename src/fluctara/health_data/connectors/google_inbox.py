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
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.health_data.connectors.core import ConnectorRefused
from fluctara.health_data.connectors.google_notifications import GoogleHealthEvent
from fluctara.health_data.connectors.google_records import GOOGLE_TYPES
from fluctara.health_data.consent import is_active
from fluctara.health_data.store import HealthDataStore

_PROVIDER = "google_health"
_INBOX = "google_inbox"
_REPLAY_LIMIT = 128


def _index(health_user_id: str) -> str:
    """Keep provider identifiers out of unsealed entity keys."""
    return hashlib.sha256(health_user_id.encode()).hexdigest()


def _fingerprint(event: GoogleHealthEvent) -> str:
    """Hash the typed event independent of JSON whitespace and field order."""
    return hashlib.sha256(json.dumps(astuple(event), default=str).encode()).hexdigest()


class GoogleIdentityInUse(ConnectorRefused):
    """Another account owns this identity and must retain its provider grant."""


def _earliest(event: GoogleHealthEvent) -> datetime:
    """Anchor civil times at UTC for comparison before the caller adds a day's margin."""
    return min(start.replace(tzinfo=UTC) for start, _ in event.intervals)


class GoogleInbox(PersistentEngineMixin):
    """Route a provider identity to one owned, sealed, consent-bound change signal."""

    _engine_name = "health_connectors"
    _seal_at_rest = True

    def __init__(self, db: Session) -> None:
        """Use the connector session and its account erasure policy."""
        self._init_persistent(db)

    def _connection(self, user_id: str, binding_id: str) -> dict[str, Any] | None:
        """Require the current owner and generation before consulting a routing row."""
        state = self._load_owned("connection", f"{user_id}:{_PROVIDER}", user_id)
        if state is None or state["binding_id"] != binding_id:
            return None
        return state

    def register(self, user_id: str, health_user_id: str, binding_id: str) -> None:
        """Index the identity returned by Google after storing its OAuth connection."""
        connection = self._connection(user_id, binding_id)
        if (
            not health_user_id
            or not connection
            or connection.get("health_user_id") != health_user_id
        ):
            raise ConnectorRefused("Google Health connection changed during registration")

        def bind(row: dict[str, Any]) -> dict[str, Any]:
            if row["user_id"] != user_id:
                raise GoogleIdentityInUse("Google Health identity unavailable")
            if row.get("binding_id") == binding_id:
                return row
            return {
                "user_id": user_id,
                "binding_id": binding_id,
                "recent_token": [],
                "marker_token": None,
                "earliest_token": None,
            }

        self._mutate(
            _INBOX,
            _index(health_user_id),
            bind,
            user_id=user_id,
            create_default=lambda: {"user_id": user_id},
        )

    def unregister(self, user_id: str, health_user_id: str) -> None:
        """Forget this owner's routing key and pending work at disconnect."""
        self._delete_owned(_INBOX, _index(health_user_id), user_id)

    def deliver(self, events: tuple[GoogleHealthEvent, ...]) -> None:
        """Accept only verified batches from GoogleHealthWebhook.receive."""
        groups: dict[str, list[GoogleHealthEvent]] = defaultdict(list)
        for event in events:
            groups[event.health_user_id].append(event)
        for identity, group in groups.items():
            self._deliver_group(identity, group)

    def _deliver_group(self, identity: str, group: list[GoogleHealthEvent]) -> None:
        """Check the exact grant once per identity and coalesce the batch atomically."""
        key = _index(identity)
        route = self._load(_INBOX, key)
        if route is None:
            return
        owner, binding = route["user_id"], route["binding_id"]
        connection = self._connection(owner, binding)
        if not connection or connection["health_user_id"] != identity:
            return
        allowed = {
            GOOGLE_TYPES.get(kind)
            for grant in HealthDataStore(self._db).list_consents(owner)
            if grant["id"] == connection["consent_id"]
            and grant["source"] == _PROVIDER
            and is_active(grant)
            for kind in grant["scope"]
        }
        incoming = {_fingerprint(e): _earliest(e) for e in group if e.data_type in allowed}
        if not incoming:
            return

        def enqueue(row: dict[str, Any]) -> dict[str, Any] | None:
            recent = row["recent_token"]
            unseen = [digest for digest in incoming if digest not in recent]
            if row["binding_id"] != binding or not unseen:
                return None
            row["recent_token"] = (recent + unseen)[-_REPLAY_LIMIT:]
            earliest = min(incoming[digest] for digest in unseen)
            if row["earliest_token"]:
                earliest = min(earliest, datetime.fromisoformat(row["earliest_token"]))
            row["earliest_token"] = earliest.isoformat()
            row["marker_token"] = uuid4().hex
            return row

        self._mutate(_INBOX, key, enqueue)

    def pending(self, user_id: str, binding_id: str) -> str | None:
        """Read the change marker to capture at the start of an authenticated scan."""
        pending = self.pending_since(user_id, binding_id)
        return pending[0] if pending else None

    def pending_since(self, user_id: str, binding_id: str) -> tuple[str, datetime] | None:
        """Read the marker and earliest pending UTC bound from the same sealed row."""
        connection = self._connection(user_id, binding_id)
        if not connection:
            return None
        row = self._load_owned(_INBOX, _index(connection["health_user_id"]), user_id)
        if row is None or row["binding_id"] != binding_id:
            return None
        if not row["marker_token"]:
            return None
        return row["marker_token"], datetime.fromisoformat(row["earliest_token"])

    def acknowledge(self, user_id: str, binding_id: str, marker: str) -> None:
        """Clear the captured marker only after the replay cursor is durably stored."""
        connection = self._connection(user_id, binding_id)
        if not connection:
            return

        def clear(row: dict[str, Any]) -> dict[str, Any] | None:
            if row["binding_id"] != binding_id or row["marker_token"] != marker:
                return None
            return {**row, "marker_token": None, "earliest_token": None}

        self._mutate(_INBOX, _index(connection["health_user_id"]), clear)
