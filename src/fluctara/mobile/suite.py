# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile Suite
"""Native mobile platform suite: device registration, offline sync, push, HealthKit."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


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


class MobileSuite:
    """In-memory mobile suite: device registry, offline sync queue, push, health platforms."""

    def __init__(self) -> None:
        self._devices: dict[str, DeviceRegistration] = {}
        self._user_devices: dict[str, list[str]] = {}
        self._queue: dict[str, list[OfflineQueueItem]] = {}
        self._healthkit_auths: dict[str, set[str]] = {}
        self._googlefit_connections: dict[str, dict[str, Any]] = {}

    def register_device(
        self, user_id: str, platform: str, device_info: dict[str, Any] | None = None
    ) -> DeviceRegistration:
        try:
            plat = MobilePlatform(platform)
        except ValueError:
            valid = [p.value for p in MobilePlatform]
            raise ValueError(f"platform must be one of {valid}") from None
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
            capabilities=_PLATFORM_CAPS[plat.value],
        )
        self._devices[reg.device_id] = reg
        self._user_devices.setdefault(user_id, []).append(reg.device_id)
        return reg

    def _owned_device(self, device_id: str, owner: str | None) -> DeviceRegistration:
        """Return a device, enforcing ownership when ``owner`` is supplied.

        A device belonging to another user raises the same ``Device … not
        found`` a missing id raises, so a foreign device is indistinguishable
        from a non-existent one (no cross-user token write, sync-queue read, or
        existence oracle). ``owner=None`` keeps the unscoped legacy path.
        """
        dev = self._devices.get(device_id)
        if dev is None or (owner is not None and dev.user_id != owner):
            raise ValueError(f"Device {device_id} not found")
        return dev

    def update_push_token(
        self, device_id: str, push_token: str, owner: str | None = None
    ) -> dict[str, Any]:
        dev = self._owned_device(device_id, owner)
        dev.push_token = push_token
        dev.last_active = datetime.now(UTC).isoformat()
        return {"device_id": device_id, "updated": True}

    def get_user_devices(self, user_id: str) -> list[dict[str, Any]]:
        ids = self._user_devices.get(user_id, [])
        return [asdict(self._devices[d]) for d in ids if d in self._devices]

    def queue_sync_action(
        self,
        device_id: str,
        action: str,
        resource_type: str,
        resource_id: str,
        payload: dict[str, Any] | None = None,
        owner: str | None = None,
    ) -> OfflineQueueItem:
        self._owned_device(device_id, owner)
        valid_actions = {"create", "update", "delete"}
        if action not in valid_actions:
            raise ValueError(f"action must be one of {valid_actions}")
        item = OfflineQueueItem(
            item_id=uuid.uuid4().hex[:16],
            device_id=device_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            payload=payload or {},
            created_at=datetime.now(UTC).isoformat(),
        )
        self._queue.setdefault(device_id, []).append(item)
        return item

    def process_sync_batch(
        self, device_id: str, items: list[dict[str, Any]], owner: str | None = None
    ) -> list[dict[str, Any]]:
        if owner is not None:
            self._owned_device(device_id, owner)
        results = []
        existing_ids = {i.resource_id for i in self._queue.get(device_id, [])}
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
        queue = self._queue.get(device_id, [])
        pending = [i for i in queue if i.sync_status == SyncStatus.PENDING]
        last = max((i.created_at for i in queue), default=None)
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
        device_ids = self._user_devices.get(user_id, [])
        devices = [self._devices[d] for d in device_ids if d in self._devices]
        if platforms:
            devices = [d for d in devices if d.platform in platforms]
        results = [
            {"device_id": d.device_id, "platform": d.platform, "delivered": bool(d.push_token)}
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
                f"Unknown HealthKit types: {invalid}. Supported: {sorted(_HEALTHKIT_TYPES)}"
            )
        self._healthkit_auths.setdefault(user_id, set()).update(types)
        return {
            "user_id": user_id,
            "authorized_types": sorted(self._healthkit_auths[user_id]),
            "authorized_at": datetime.now(UTC).isoformat(),
        }

    def healthkit_sync(self, user_id: str, session_data: dict[str, Any]) -> dict[str, Any]:
        authorized = self._healthkit_auths.get(user_id, set())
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
        self._googlefit_connections[user_id] = {
            "oauth_token_masked": oauth_token[:4] + "****",
            "connected_at": datetime.now(UTC).isoformat(),
            "scopes": ["fitness.activity.read", "fitness.heart_rate.read", "fitness.sleep.read"],
        }
        return {
            "user_id": user_id,
            "connected": True,
            **self._googlefit_connections[user_id],
        }
