# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile Suite
"""Native mobile platform suite: device registration, offline sync, push, HealthKit.

Persistence
-----------
The suite composes :class:`~fluctara.db.persistent.PersistentEngineMixin`
(engine ``"mobile"``), so every record survives a restart; without a database
session the mixin falls back to an in-memory store. Entity model:

- ``device`` — one row per registration, keyed by the server-generated device
  id (globally unique), owner on the ``GenericStore.user_id`` column and
  mirrored in the payload. The former ``_user_devices`` index is replaced by
  an owner-scoped listing sorted back into registration order.
- ``queue`` — one row per device holding that device's append-ordered offline
  sync queue, owner column set to the device's owner. Queue actions are
  user-paced events (not a per-sample sensor stream), so an upsert per action
  is the right granularity; appends run through the mixin's atomic
  :meth:`~fluctara.db.persistent.PersistentEngineMixin._mutate`, so two
  concurrent submissions can no longer lose an item.
- ``healthkit`` — one row per user (the authorised HealthKit type list);
  concurrent authorisations union under ``_mutate`` instead of clobbering.
- ``googlefit`` — one row per user; only the MASKED OAuth token is stored,
  the raw token never reaches the database.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class MobilePlatform(StrEnum):
    IOS = "ios"
    ANDROID = "android"
    WEB = "web"


class SyncStatus(StrEnum):
    SYNCED = "synced"
    PENDING = "pending"
    CONFLICT = "conflict"
    ERROR = "error"


_PLATFORM_CAPS: dict[str, list[str]] = {
    "ios": ["push_notifications", "healthkit", "background_sync", "biometric_auth", "widgets"],
    "android": [
        "push_notifications",
        "google_fit",
        "background_sync",
        "biometric_auth",
        "shortcuts",
    ],
    "web": ["push_notifications", "service_worker", "web_share"],
}

#: Offline sync actions, in the order a refusal names them (never a set: its order varies).
_SYNC_ACTIONS = ("create", "update", "delete")

_HEALTHKIT_TYPES = frozenset(
    {
        "heart_rate",
        "hrv",
        "sleep_analysis",
        "active_energy",
        "steps",
        "respiratory_rate",
        "blood_oxygen",
        "mindful_minutes",
    }
)


@dataclass
class DeviceRegistration:
    device_id: str
    user_id: str
    platform: str
    push_token: str
    app_version: str
    os_version: str
    device_model: str
    registered_at: str
    last_active: str
    capabilities: list[str] = field(default_factory=list)


@dataclass
class OfflineQueueItem:
    item_id: str
    device_id: str
    action: str
    resource_type: str
    resource_id: str
    payload: dict[str, Any]
    created_at: str
    sync_status: str = SyncStatus.PENDING
    retry_count: int = 0
    error_message: str | None = None


class MobileSuite(PersistentEngineMixin):
    """Mobile suite: device registry, offline sync queue, push, health platforms.

    State persists in the ORM ``GenericStore`` (engine ``"mobile"``) — see the
    module docstring for the entity model; without a database session the
    mixin's in-memory fallback keeps the same behaviour for tests and CLI use.
    """

    _engine_name = "mobile"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)

    def register_device(
        self, user_id: str, platform: str, device_info: dict[str, Any] | None = None
    ) -> DeviceRegistration:
        try:
            plat = MobilePlatform(platform)
        except ValueError:
            valid = ", ".join(p.value for p in MobilePlatform)
            raise ValueError(f"platform must be one of: {valid}") from None
        info = device_info or {}
        now = datetime.now(UTC).isoformat()
        reg = DeviceRegistration(
            device_id=uuid.uuid4().hex[:16],
            user_id=user_id,
            platform=plat.value,
            push_token=info.get("push_token", ""),
            app_version=info.get("app_version", "1.0.0"),
            os_version=info.get("os_version", "unknown"),
            device_model=info.get("device_model", "unknown"),
            registered_at=now,
            last_active=now,
            capabilities=list(_PLATFORM_CAPS[plat.value]),
        )
        self._store("device", reg.device_id, asdict(reg), user_id=user_id)
        return reg

    def _owned_device(self, device_id: str, owner: str | None) -> dict[str, Any]:
        """Return a device record, enforcing ownership when ``owner`` is supplied.

        The owner is matched on the ``GenericStore.user_id`` column, so a
        device belonging to another user raises the same ``Device … not
        found`` a missing id raises — a foreign device is indistinguishable
        from a non-existent one (no cross-user token write, sync-queue read,
        or existence oracle). ``owner=None`` keeps the unscoped legacy path.
        """
        if owner is not None:
            dev = self._load_owned("device", device_id, owner)
        else:
            dev = self._load("device", device_id)
        if dev is None:
            raise ValueError(f"Device {device_id} not found")
        return dev

    def update_push_token(
        self, device_id: str, push_token: str, owner: str | None = None
    ) -> dict[str, Any]:
        self._owned_device(device_id, owner)

        def _set(data: dict[str, Any]) -> dict[str, Any]:
            data["push_token"] = push_token
            data["last_active"] = datetime.now(UTC).isoformat()
            return data

        # Gate-then-mutate is sound here: a device's owner never changes in
        # this engine, so the ownership check cannot go stale; a device
        # vanishing between gate and mutate folds into the same not-found.
        if self._mutate("device", device_id, _set) is None:
            raise ValueError(f"Device {device_id} not found")
        return {"device_id": device_id, "updated": True}

    def get_user_devices(self, user_id: str) -> list[dict[str, Any]]:
        devices = self._list_entities("device", user_id=user_id, limit=None)
        # The store lists newest-first; the wire contract is registration
        # order, recovered from the payload timestamp (id as a tie-break).
        return sorted(devices, key=lambda d: (d["registered_at"], d["device_id"]))

    def queue_sync_action(
        self,
        device_id: str,
        action: str,
        resource_type: str,
        resource_id: str,
        payload: dict[str, Any] | None = None,
        owner: str | None = None,
    ) -> OfflineQueueItem:
        dev = self._owned_device(device_id, owner)
        if action not in _SYNC_ACTIONS:
            raise ValueError("action must be one of: " + ", ".join(_SYNC_ACTIONS))
        item = OfflineQueueItem(
            item_id=uuid.uuid4().hex[:16],
            device_id=device_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            payload=payload or {},
            created_at=datetime.now(UTC).isoformat(),
        )

        def _append(data: dict[str, Any]) -> dict[str, Any]:
            data["items"].append(asdict(item))
            return data

        self._mutate(
            "queue",
            device_id,
            _append,
            user_id=dev["user_id"],
            create_default=lambda: {"items": []},
        )
        return item

    def _queue_items(self, device_id: str) -> list[dict[str, Any]]:
        """Return the device's queued items (empty when nothing was queued)."""
        queue = self._load("queue", device_id)
        return list(queue["items"]) if queue is not None else []

    def process_sync_batch(
        self, device_id: str, items: list[dict[str, Any]], owner: str | None = None
    ) -> list[dict[str, Any]]:
        if owner is not None:
            self._owned_device(device_id, owner)
        results = []
        existing_ids = {i["resource_id"] for i in self._queue_items(device_id)}
        for raw in items:
            item_id = raw.get("item_id", uuid.uuid4().hex[:16])
            resource_id = raw.get("resource_id", "")
            conflict = resource_id in existing_ids and raw.get("action") == "update"
            results.append(
                {
                    "item_id": item_id,
                    "resource_id": resource_id,
                    "sync_status": SyncStatus.CONFLICT if conflict else SyncStatus.SYNCED,
                    "processed_at": datetime.now(UTC).isoformat(),
                }
            )
        return results

    def get_sync_status(self, device_id: str, owner: str | None = None) -> dict[str, Any]:
        if owner is not None:
            self._owned_device(device_id, owner)
        queue = self._queue_items(device_id)
        pending = [i for i in queue if i["sync_status"] == SyncStatus.PENDING]
        last = max((i["created_at"] for i in queue), default=None)
        return {
            "device_id": device_id,
            "pending_count": len(pending),
            "total_queued": len(queue),
            "last_sync_attempt": last,
        }

    def send_notification(
        self,
        user_id: str,
        title: str,
        body: str,
        data: dict[str, Any] | None = None,
        platforms: list[str] | None = None,
    ) -> dict[str, Any]:
        devices = self.get_user_devices(user_id)
        if platforms:
            devices = [d for d in devices if d["platform"] in platforms]
        results = [
            {
                "device_id": d["device_id"],
                "platform": d["platform"],
                "delivered": bool(d["push_token"]),
            }
            for d in devices
        ]
        return {
            "notification_id": uuid.uuid4().hex[:16],
            "title": title,
            "body": body,
            "sent_at": datetime.now(UTC).isoformat(),
            "delivery_results": results,
            "total_sent": sum(1 for r in results if r["delivered"]),
        }

    def healthkit_authorize(self, user_id: str, types: list[str]) -> dict[str, Any]:
        invalid = [t for t in types if t not in _HEALTHKIT_TYPES]
        if invalid:
            raise ValueError(
                f"Unknown HealthKit types: {', '.join(invalid)}. "
                f"Supported: {', '.join(sorted(_HEALTHKIT_TYPES))}"
            )

        def _union(data: dict[str, Any]) -> dict[str, Any]:
            data["types"] = sorted(set(data["types"]) | set(types))
            return data

        updated = self._mutate(
            "healthkit",
            user_id,
            _union,
            user_id=user_id,
            create_default=lambda: {"types": []},
        )
        assert updated is not None  # create_default guarantees a persisted state
        return {
            "user_id": user_id,
            "authorized_types": updated["types"],
            "authorized_at": datetime.now(UTC).isoformat(),
        }

    def healthkit_sync(self, user_id: str, session_data: dict[str, Any]) -> dict[str, Any]:
        record = self._load("healthkit", user_id)
        authorized = set(record["types"]) if record is not None else set()
        synced = {k: v for k, v in session_data.items() if k in authorized}
        skipped = [k for k in session_data if k not in authorized]
        return {
            "user_id": user_id,
            "synced_fields": synced,
            "skipped_fields": skipped,
            "sync_id": uuid.uuid4().hex[:16],
            "synced_at": datetime.now(UTC).isoformat(),
        }

    def googlefit_connect(self, user_id: str, oauth_token: str) -> dict[str, Any]:
        connection = {
            "oauth_token_masked": oauth_token[:4] + "****",
            "connected_at": datetime.now(UTC).isoformat(),
            "scopes": ["fitness.activity.read", "fitness.heart_rate.read", "fitness.sleep.read"],
        }
        self._store("googlefit", user_id, connection, user_id=user_id)
        return {
            "user_id": user_id,
            "connected": True,
            **connection,
        }
