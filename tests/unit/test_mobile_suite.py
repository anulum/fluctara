# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Mobile Suite
"""Tests for the native-mobile platform engine.

Covers device registration per platform with capability assignment,
the offline sync queue with create/update/delete actions and conflict
detection, push-notification delivery and platform filtering, HealthKit
authorisation and field-level sync gating, Google Fit OAuth masking, the
end-to-end offline-sync workflow, and the registration timing budget.

The engine is a state/IO surface (device records, queues, OAuth handshakes)
with no numerical kernel, so it carries no Rust compute path.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from fluctara.mobile.suite import (
    DeviceRegistration,
    MobileSuite,
    OfflineQueueItem,
    SyncStatus,
)
from tests.unit._perf_budget import perf_budget


class TestMobileSuite:
    def setup_method(self) -> Any:
        self.engine = MobileSuite()

    def test_register_device_ios(self) -> None:
        reg = self.engine.register_device("u1", "ios", {"push_token": "tok123"})
        assert isinstance(reg, DeviceRegistration)
        assert reg.platform == "ios"
        assert reg.push_token == "tok123"
        assert "healthkit" in reg.capabilities

    def test_register_device_android(self) -> None:
        reg = self.engine.register_device("u1", "android")
        assert reg.platform == "android"
        assert "google_fit" in reg.capabilities

    def test_register_device_web(self) -> None:
        reg = self.engine.register_device("u1", "web")
        assert reg.platform == "web"

    def test_register_device_invalid_platform(self) -> None:
        with pytest.raises(ValueError, match="platform must be one of"):
            self.engine.register_device("u1", "windows")

    def test_register_device_defaults(self) -> None:
        reg = self.engine.register_device("u1", "ios")
        assert reg.app_version == "1.0.0"
        assert reg.os_version == "unknown"
        assert reg.device_model == "unknown"
        assert reg.push_token == ""

    def test_update_push_token(self) -> None:
        reg = self.engine.register_device("u1", "ios")
        result = self.engine.update_push_token(reg.device_id, "new_token")
        assert result["updated"] is True

    def test_update_push_token_nonexistent(self) -> None:
        with pytest.raises(ValueError, match="not found"):
            self.engine.update_push_token("no-id", "tok")

    def test_get_user_devices(self) -> None:
        self.engine.register_device("u1", "ios")
        self.engine.register_device("u1", "android")
        devices = self.engine.get_user_devices("u1")
        assert len(devices) == 2

    def test_get_user_devices_empty(self) -> None:
        devices = self.engine.get_user_devices("nobody")
        assert devices == []

    def test_queue_sync_action(self) -> None:
        reg = self.engine.register_device("u1", "ios")
        item = self.engine.queue_sync_action(reg.device_id, "create", "session", "s1")
        assert isinstance(item, OfflineQueueItem)
        assert item.action == "create"
        assert item.sync_status == SyncStatus.PENDING

    def test_queue_sync_action_update(self) -> None:
        reg = self.engine.register_device("u1", "ios")
        item = self.engine.queue_sync_action(reg.device_id, "update", "session", "s1", {"data": 1})
        assert item.action == "update"
        assert item.payload == {"data": 1}

    def test_queue_sync_action_delete(self) -> None:
        reg = self.engine.register_device("u1", "ios")
        item = self.engine.queue_sync_action(reg.device_id, "delete", "session", "s1")
        assert item.action == "delete"

    def test_queue_sync_action_invalid_device(self) -> None:
        with pytest.raises(ValueError, match="not found"):
            self.engine.queue_sync_action("no-id", "create", "session", "s1")

    def test_queue_sync_action_invalid_action(self) -> None:
        reg = self.engine.register_device("u1", "ios")
        with pytest.raises(ValueError, match="action must be one of"):
            self.engine.queue_sync_action(reg.device_id, "invalid", "session", "s1")

    def test_process_sync_batch(self) -> None:
        reg = self.engine.register_device("u1", "ios")
        items = [
            {"item_id": "i1", "resource_id": "r1", "action": "create"},
            {"item_id": "i2", "resource_id": "r2", "action": "update"},
        ]
        results = self.engine.process_sync_batch(reg.device_id, items)
        assert len(results) == 2
        assert all("sync_status" in r for r in results)

    def test_process_sync_batch_conflict(self) -> None:
        reg = self.engine.register_device("u1", "ios")
        self.engine.queue_sync_action(reg.device_id, "create", "session", "r1")
        items = [{"item_id": "i1", "resource_id": "r1", "action": "update"}]
        results = self.engine.process_sync_batch(reg.device_id, items)
        assert results[0]["sync_status"] == SyncStatus.CONFLICT

    def test_process_sync_batch_no_conflict(self) -> None:
        reg = self.engine.register_device("u1", "ios")
        items = [{"item_id": "i1", "resource_id": "new_r", "action": "create"}]
        results = self.engine.process_sync_batch(reg.device_id, items)
        assert results[0]["sync_status"] == SyncStatus.SYNCED

    def test_get_sync_status(self) -> None:
        reg = self.engine.register_device("u1", "ios")
        self.engine.queue_sync_action(reg.device_id, "create", "session", "s1")
        status = self.engine.get_sync_status(reg.device_id)
        assert status["pending_count"] == 1
        assert status["total_queued"] == 1

    def test_get_sync_status_empty(self) -> None:
        status = self.engine.get_sync_status("no-device")
        assert status["pending_count"] == 0
        assert status["last_sync_attempt"] is None

    def test_send_notification(self) -> None:
        self.engine.register_device("u1", "ios", {"push_token": "tok"})
        result = self.engine.send_notification("u1", "Title", "Body")
        assert result["total_sent"] == 1
        assert result["title"] == "Title"

    def test_send_notification_with_data(self) -> None:
        self.engine.register_device("u1", "ios", {"push_token": "tok"})
        result = self.engine.send_notification("u1", "Title", "Body", data={"key": "val"})
        assert result["total_sent"] == 1

    def test_send_notification_no_devices(self) -> None:
        result = self.engine.send_notification("nobody", "Title", "Body")
        assert result["total_sent"] == 0

    def test_send_notification_no_push_token(self) -> None:
        self.engine.register_device("u1", "ios")
        result = self.engine.send_notification("u1", "Title", "Body")
        assert result["total_sent"] == 0

    def test_send_notification_platform_filter(self) -> None:
        self.engine.register_device("u1", "ios", {"push_token": "tok1"})
        self.engine.register_device("u1", "android", {"push_token": "tok2"})
        result = self.engine.send_notification("u1", "Title", "Body", platforms=["ios"])
        assert result["total_sent"] == 1

    def test_healthkit_authorize(self) -> None:
        result = self.engine.healthkit_authorize("u1", ["heart_rate", "hrv"])
        assert "heart_rate" in result["authorized_types"]
        assert "hrv" in result["authorized_types"]

    def test_healthkit_authorize_invalid_type(self) -> None:
        with pytest.raises(ValueError, match="Unknown HealthKit types"):
            self.engine.healthkit_authorize("u1", ["invalid_type"])

    def test_healthkit_authorize_accumulates(self) -> None:
        self.engine.healthkit_authorize("u1", ["heart_rate"])
        result = self.engine.healthkit_authorize("u1", ["hrv"])
        assert "heart_rate" in result["authorized_types"]
        assert "hrv" in result["authorized_types"]

    def test_healthkit_sync(self) -> None:
        self.engine.healthkit_authorize("u1", ["heart_rate", "hrv"])
        result = self.engine.healthkit_sync("u1", {"heart_rate": 72, "hrv": 45, "steps": 5000})
        assert result["synced_fields"] == {"heart_rate": 72, "hrv": 45}
        assert "steps" in result["skipped_fields"]

    def test_healthkit_sync_unauthorized(self) -> None:
        result = self.engine.healthkit_sync("u1", {"heart_rate": 72})
        assert result["synced_fields"] == {}
        assert "heart_rate" in result["skipped_fields"]

    def test_googlefit_connect(self) -> None:
        result = self.engine.googlefit_connect("u1", "oauth_token_123")
        assert result["connected"] is True
        assert "scopes" in result
        assert result["oauth_token_masked"] == "oaut****"


class TestMobileSyncWorkflow:
    """Drive register → queue offline edits → process batch → read status as one chain."""

    def test_offline_sync_roundtrip_marks_only_update_conflicts(self) -> None:
        engine = MobileSuite()
        reg = engine.register_device("worker", "android", {"push_token": "tok"})

        engine.queue_sync_action(reg.device_id, "create", "session", "sess-1")
        engine.queue_sync_action(reg.device_id, "create", "session", "sess-2")
        status = engine.get_sync_status(reg.device_id)
        assert status["total_queued"] == 2
        assert status["pending_count"] == 2
        assert status["last_sync_attempt"] is not None

        # Replaying an existing resource as an update conflicts; a fresh
        # create and an unrelated update do not.
        batch = [
            {"item_id": "a", "resource_id": "sess-1", "action": "update"},
            {"item_id": "b", "resource_id": "sess-3", "action": "create"},
            {"item_id": "c", "resource_id": "sess-9", "action": "update"},
        ]
        results = engine.process_sync_batch(reg.device_id, batch)
        by_id = {r["item_id"]: r["sync_status"] for r in results}
        assert by_id["a"] == SyncStatus.CONFLICT
        assert by_id["b"] == SyncStatus.SYNCED
        assert by_id["c"] == SyncStatus.SYNCED

    def test_multi_device_notification_then_token_update(self) -> None:
        engine = MobileSuite()
        phone = engine.register_device("u", "ios", {"push_token": "p"})
        engine.register_device("u", "web")  # no push token → undeliverable

        first = engine.send_notification("u", "Hi", "Body")
        assert first["total_sent"] == 1
        assert len(first["delivery_results"]) == 2

        engine.update_push_token(phone.device_id, "p2")
        again = engine.send_notification("u", "Hi", "Body", platforms=["ios"])
        assert again["total_sent"] == 1


class TestMobilePerformance:
    """Registration and batch processing run on the request path; keep them cheap."""

    def test_register_and_batch_budget(self) -> None:
        engine = MobileSuite()
        start = time.perf_counter()
        for i in range(2_000):
            reg = engine.register_device(f"user-{i}", "ios", {"push_token": f"t{i}"})
            engine.process_sync_batch(
                reg.device_id, [{"item_id": str(i), "resource_id": f"r{i}", "action": "create"}]
            )
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(3.0), f"register+batch too slow: {elapsed:.3f}s for 2k cycles"
