# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Terra connection ownership
"""Keep Terra readings with the connection whose owner consented to their retention."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from threading import Lock
from typing import Any

from fluctara.devices.wearables_compat_bridges.common import (
    SubjectSummary,
    iso,
    now_utc,
    rights_value,
)


@dataclass
class TerraUserRecord:
    """A Terra user owned by one account, simulated or authorised by webhook."""

    user_id: str
    provider: str
    reference_id: str | None = None
    scopes: list[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=now_utc)
    last_webhook_update: datetime | None = None
    simulated: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return the record's public fields."""
        return {
            "user_id": self.user_id,
            "provider": self.provider,
            "reference_id": self.reference_id,
            "last_webhook_update": iso(self.last_webhook_update)
            if self.last_webhook_update
            else None,
            "scopes": list(self.scopes),
            "created_at": iso(self.created_at),
            "simulated": self.simulated,
        }


class TerraConnections:
    """Guard connection changes, event retention and rights operations together."""

    def __init__(self) -> None:
        """Start with no Terra connection and no retained webhook."""
        self._lock = Lock()
        self._users: dict[str, TerraUserRecord] = {}
        self._webhooks: dict[str, list[dict[str, Any]]] = {}

    def _receive(
        self,
        user_id: str,
        event_type: str,
        data: dict[str, Any],
        timestamp: datetime,
        provider: str,
        may_retain: Callable[[str], bool],
    ) -> bool:
        """Apply a verified delivery and report whether its payload was stored.

        Consult consent outside the lock so withdrawal can erase existing events
        while an admitted delivery is in flight. A replaced or removed connection
        invalidates that delivery's decision before it can append.
        """
        if not user_id:
            return False
        user = data["user"]
        reference = user.get("reference_id")
        with self._lock:
            known = self._users.get(user_id)
            if event_type != "auth":
                if known is None or (reference is not None and reference != known.reference_id):
                    return False
                if event_type in {"deauth", "access_revoked"}:
                    self._users.pop(user_id)
                    self._webhooks.pop(user_id, None)
                    return False
                reference = known.reference_id
        owner = reference if isinstance(reference, str) and reference else None
        retained = owner is not None and may_retain(owner)
        with self._lock:
            if self._users.get(user_id) is not known:
                return False
            if event_type == "auth":
                same_owner = known is not None and known.reference_id == owner
                connection = TerraUserRecord(
                    user_id=user_id,
                    provider=provider,
                    reference_id=owner,
                    scopes=list(
                        user.get("scopes") or ["activity", "sleep", "daily", "body", "nutrition"]
                    ),
                    created_at=known.created_at if known is not None and same_owner else timestamp,
                )
                if not same_owner:
                    self._webhooks.pop(user_id, None)
                self._users[user_id] = connection
            self._users[user_id].last_webhook_update = timestamp
            if retained:
                self._webhooks.setdefault(user_id, []).append(
                    {"event_type": event_type, "timestamp": iso(timestamp), "data": data}
                )
            return retained

    def _ids_of(self, subject_id: str) -> set[str]:
        """Return the Terra user ids whose connection belongs to the subject."""
        return {
            terra_id
            for terra_id, record in self._users.items()
            if record.reference_id == subject_id
        }

    def subject_summary(self, subject_id: str) -> SubjectSummary:
        """Count the subject's Terra connections and retained webhook events."""
        with self._lock:
            terra_ids = self._ids_of(subject_id)
            return SubjectSummary(
                providers=frozenset(self._users[terra_id].provider for terra_id in terra_ids),
                counts={
                    "terra_connections": len(terra_ids),
                    "terra_webhook_events": sum(
                        len(self._webhooks.get(terra_id, [])) for terra_id in terra_ids
                    ),
                },
                reconciliation_required=any(
                    not self._users[terra_id].simulated for terra_id in terra_ids
                ),
            )

    def export_subject(self, subject_id: str) -> dict[str, Any]:
        """Export the subject's Terra connections and retained webhook events."""
        with self._lock:
            terra_ids = sorted(self._ids_of(subject_id))
            return {
                "terra_users": [
                    rights_value(self._users[terra_id].to_dict()) for terra_id in terra_ids
                ],
                "terra_webhooks": rights_value(
                    {terra_id: self._webhooks.get(terra_id, []) for terra_id in terra_ids}
                ),
            }

    def purge_subject(self, subject_id: str) -> None:
        """Drop the subject's Terra connections and their retained webhook events."""
        with self._lock:
            for terra_id in self._ids_of(subject_id):
                self._users.pop(terra_id, None)
                self._webhooks.pop(terra_id, None)

    def forget_readings(self, user_id: str) -> int:
        """Drop the retained webhook events of the subject's Terra connections; return how many."""
        with self._lock:
            forgotten = 0
            for terra_id, record in self._users.items():
                if record.reference_id == user_id:
                    forgotten += len(self._webhooks.pop(terra_id, []))
            return forgotten
