# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tracker notification routing
"""Route provider changes to a single sealed binding and coalesce replay requests."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.health_data.connectors.core import ConnectorRefused
from fluctara.health_data.consent import is_active
from fluctara.health_data.store import HealthDataStore

_REPLAY_LIMIT = 128


def _index(health_user_id: str) -> str:
    """Keep provider identifiers out of unsealed entity keys."""
    return hashlib.sha256(health_user_id.encode()).hexdigest()


class IdentityInUse(ConnectorRefused):
    """Another account owns the identity and must retain its provider grant."""


class ChangeInbox(PersistentEngineMixin):
    """Keep one bounded set of pending changes per provider and account."""

    _provider: str
    _entity: str
    _types: Mapping[str, str]
    _conflict: type[IdentityInUse] = IdentityInUse
    _engine_name = "health_connectors"
    _seal_at_rest = True

    def __init__(self, db: Session) -> None:
        """Use the connector session and its account erasure policy."""
        self._init_persistent(db)

    def _connection(self, user_id: str, binding_id: str) -> dict[str, Any] | None:
        """Require the current owner and generation before consulting a routing row."""
        state = self._load_owned("connection", f"{user_id}:{self._provider}", user_id)
        if state is None or state["binding_id"] != binding_id:
            return None
        return state

    def register(self, user_id: str, health_user_id: str, binding_id: str) -> None:
        """Index the identity returned by the provider after storing its OAuth connection."""
        connection = self._connection(user_id, binding_id)
        if (
            not health_user_id
            or not connection
            or connection.get("health_user_id") != health_user_id
        ):
            raise ConnectorRefused("Provider connection changed during registration")

        def bind(row: dict[str, Any]) -> dict[str, Any]:
            if row["user_id"] != user_id:
                raise self._conflict("Provider identity unavailable")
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
            self._entity,
            _index(health_user_id),
            bind,
            user_id=user_id,
            create_default=lambda: {"user_id": user_id},
        )

    def unregister(self, user_id: str, health_user_id: str) -> None:
        """Forget this owner's routing key and pending work at disconnect."""
        self._delete_owned(self._entity, _index(health_user_id), user_id)

    def _route(
        self,
        identity: str,
        changes: list[tuple[str, str, datetime]],
        *,
        verify_binding: Callable[[str | None], None] | None = None,
    ) -> None:
        """Check the exact grant once per identity and coalesce the batch atomically."""
        key = _index(identity)
        route = self._load(self._entity, key)
        if verify_binding is not None:
            verify_binding(route["binding_id"] if route else None)
        if route is None:
            return
        owner, binding = route["user_id"], route["binding_id"]
        connection = self._connection(owner, binding)
        if not connection or connection["health_user_id"] != identity:
            return
        allowed = {
            self._types.get(kind)
            for grant in HealthDataStore(self._db).list_consents(owner)
            if grant["id"] == connection["consent_id"]
            and grant["source"] == self._provider
            and is_active(grant)
            for kind in grant["scope"]
        }
        incoming = {digest: start for kind, digest, start in changes if kind in allowed}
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

        self._mutate(self._entity, key, enqueue)

    def pending(self, user_id: str, binding_id: str) -> str | None:
        """Read the change marker to capture at the start of an authenticated scan."""
        pending = self.pending_since(user_id, binding_id)
        return pending[0] if pending else None

    def pending_since(self, user_id: str, binding_id: str) -> tuple[str, datetime] | None:
        """Read the marker and earliest pending UTC bound from the same sealed row."""
        connection = self._connection(user_id, binding_id)
        if not connection:
            return None
        row = self._load_owned(self._entity, _index(connection["health_user_id"]), user_id)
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

        self._mutate(self._entity, _index(connection["health_user_id"]), clear)
