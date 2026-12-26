# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WS Devices Handler Unit Tests
"""Synchronous unit tests for the `/ws/devices` message dispatch.

`_handle_action` is exercised directly (main thread), so every connect /
disconnect / status branch and the owner-scoping arguments are covered
deterministically without the WebSocket portal thread."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

import fluctara.ws.devices as ws_devices
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.ws.devices import _handle_action

pytestmark = pytest.mark.usefixtures("pro_members")


class _StubManager:
    """Records the owner-scoped calls `_handle_action` makes."""

    def __init__(self) -> None:
        self.ids: list[str] = []
        self.disconnected: list[tuple[str, str | None]] = []
        self.status_owner: str | None = None
        self.raise_on_connect: Exception | None = None
        self.last_connect_kwargs: dict[str, Any] = {}

    def connect(self, **kwargs: Any) -> dict[str, Any]:
        """Record the connect arguments and return a new device id."""
        if self.raise_on_connect is not None:
            raise self.raise_on_connect
        self.last_connect_kwargs = kwargs
        did = f"dev{len(self.ids)}"
        self.ids.append(did)
        return {"device_id": did, "device_type": "x", "status": "connected"}

    def disconnect(self, device_id: str, owner: str | None = None) -> None:
        """Remove a recorded device or raise KeyError."""
        if device_id not in self.ids:
            raise KeyError(device_id)
        self.ids.remove(device_id)
        self.disconnected.append((device_id, owner))

    def status(self, owner: str | None = None) -> dict[str, Any]:
        """Record the owner and return no connections."""
        self.status_owner = owner
        return {"connections": {}}


def test_connect_returns_connected_and_requests_drain() -> None:
    """A connect answers connected and asks for the data drain."""
    stub = _StubManager()
    mgr = cast(DeviceOrchestrator, stub)
    owned: set[str] = set()
    responses, start_drain = _handle_action(
        mgr, "alice", {"action": "connect", "device_type": "synthetic_eeg"}, owned
    )
    assert responses[0]["type"] == "connected"
    assert start_drain is True
    assert owned == {"dev0"}
    # the caller identity is threaded through as the device owner
    assert stub.last_connect_kwargs["owner"] == "alice"


def test_connect_with_eeg_frequency_builds_config() -> None:
    """An EEG frequency becomes the synthetic configuration."""
    stub = _StubManager()
    mgr = cast(DeviceOrchestrator, stub)
    responses, _ = _handle_action(
        mgr,
        "alice",
        {"action": "connect", "device_type": "synthetic_eeg", "eeg_frequency_hz": 10.0},
        set(),
    )
    assert responses[0]["type"] == "connected"
    assert stub.last_connect_kwargs["eeg_config"] is not None


def test_connect_with_hr_bpm_builds_config() -> None:
    """A heart rate becomes the synthetic configuration."""
    stub = _StubManager()
    mgr = cast(DeviceOrchestrator, stub)
    responses, _ = _handle_action(
        mgr,
        "alice",
        {"action": "connect", "device_type": "synthetic_hr", "hr_bpm": 65.0},
        set(),
    )
    assert responses[0]["type"] == "connected"
    assert stub.last_connect_kwargs["hr_config"] is not None


def test_connect_unknown_type_returns_error() -> None:
    """An unknown device type answers an error without a drain."""
    stub = _StubManager()
    mgr = cast(DeviceOrchestrator, stub)
    responses, start_drain = _handle_action(
        mgr, "alice", {"action": "connect", "device_type": "nope"}, set()
    )
    assert responses[0]["type"] == "error"
    assert "Unknown device" in responses[0]["msg"]
    assert start_drain is False


def test_connect_physical_requires_device_choice_and_discovered_descriptor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A physical device requires PUR-DEVICE before checking for a discovery id."""
    from datetime import UTC, datetime, timedelta

    from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
    from fluctara.privacy.registry import notice_version_for
    from fluctara.ws.auth import DEVICE_CHOICE_REQUIRED

    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    stub = _StubManager()
    mgr = cast(DeviceOrchestrator, stub)
    uid = "alice-ws-unit-purpose"
    try:
        responses, start_drain = _handle_action(
            mgr,
            uid,
            {"action": "connect", "device_type": "muse_2"},
            set(),
        )
        assert responses == [DEVICE_CHOICE_REQUIRED]
        assert start_drain is False

        get_rights_store().record_grant(
            uid,
            "PUR-DEVICE",
            notice_version_for("PUR-DEVICE"),
            granted=True,
            decision_code="user.choice",
            policy_region="CH",
            decision_source="test",
            expires_at=(datetime.now(UTC) + timedelta(days=1)).isoformat(),
        )
        responses, start_drain = _handle_action(
            mgr,
            uid,
            {"action": "connect", "device_type": "muse_2"},
            set(),
        )
        assert responses[0]["type"] == "error"
        assert "discovered capability descriptor" in responses[0]["msg"]
        assert start_drain is False

        # Withdrawing PUR-DEVICE surfaces the coded ``withdrawn`` reason.
        get_rights_store().record_grant(
            uid,
            "PUR-DEVICE",
            notice_version_for("PUR-DEVICE"),
            granted=False,
            decision_code="user.withdrawal",
            policy_region="CH",
            decision_source="test",
            expires_at=None,
        )
        from fluctara.ws.auth import (
            biometric_choice_required_frame,
            device_choice_required_frame,
        )

        responses, start_drain = _handle_action(
            mgr,
            uid,
            {"action": "connect", "device_type": "muse_2"},
            set(),
        )
        assert responses == [device_choice_required_frame("withdrawn")]
        assert responses[0]["reason"] == "withdrawn"
        assert start_drain is False

        # An expired PUR-DEVICE grant surfaces ``expired``.
        get_rights_store().record_grant(
            uid,
            "PUR-DEVICE",
            notice_version_for("PUR-DEVICE"),
            granted=True,
            decision_code="user.choice",
            policy_region="CH",
            decision_source="test",
            expires_at=(datetime.now(UTC) - timedelta(seconds=10)).isoformat(),
        )
        responses, start_drain = _handle_action(
            mgr,
            uid,
            {"action": "connect", "device_type": "muse_2"},
            set(),
        )
        assert responses == [device_choice_required_frame("expired")]
        assert responses[0]["reason"] == "expired"
        assert start_drain is False

        # Withdrawing PUR-BIOMETRIC surfaces ``withdrawn`` on ``ingest_frame``.
        from fluctara.devices.frames import SignalChannel, SignalFrameFactory

        frame = (
            SignalFrameFactory(
                stream_id="ble.hr",
                source_id="strap-1",
                source_kind="ble.hr",
                channels=[SignalChannel("rr", "cardiac.rr_interval", "ms")],
                sample_rate_hz=1.0,
                epoch_id="epoch-1",
                simulated=False,
                uncertainty_ns=0,
            )
            .build([[812.0]], ticks=0, sequence=1)
            .model_dump(mode="json")
        )
        get_rights_store().record_grant(
            uid,
            "PUR-BIOMETRIC",
            notice_version_for("PUR-BIOMETRIC"),
            granted=False,
            decision_code="user.withdrawal",
            policy_region="CH",
            decision_source="test",
            expires_at=None,
        )
        responses, start_drain = _handle_action(
            mgr,
            uid,
            {"action": "ingest_frame", "frame": frame},
            set(),
        )
        assert responses == [biometric_choice_required_frame("withdrawn")]
        assert responses[0]["reason"] == "withdrawn"
        assert start_drain is False
    finally:
        reset_rights_store()


def test_disconnect_physical_devices_handles_uninitialised_and_active_manager() -> None:
    """Withdrawal helper returns 0 when no socket manager exists and delegates when active."""
    previous = ws_devices._manager
    try:
        ws_devices._manager = None
        assert ws_devices.disconnect_physical_devices("alice") == 0

        orch = DeviceOrchestrator()
        ws_devices._manager = orch
        assert ws_devices.disconnect_physical_devices("alice") == 0
    finally:
        ws_devices._manager = previous


def test_connect_physical_without_an_adapter_is_refused_before_discovery() -> None:
    """A physical device without an adapter is refused before the descriptor check."""
    stub = _StubManager()
    mgr = cast(DeviceOrchestrator, stub)
    responses, start_drain = _handle_action(
        mgr,
        "alice",
        {"action": "connect", "device_type": "polar_h10", "discovery_device_id": "device_alpha"},
        set(),
    )
    assert responses[0]["type"] == "error"
    assert (
        "Polar H10 cannot be connected by this server (adapter_implemented_unqualified)"
        in responses[0]["msg"]
    )
    assert start_drain is False


def test_connect_physical_without_a_capability_service_is_refused() -> None:
    """A connectable device and a granted choice do not suffice without the discovery records."""
    from fluctara.api.v1.privacy import get_rights_store
    from fluctara.privacy.registry import notice_version_for

    account = "no-capability-records"
    get_rights_store().record_grant(
        account,
        "PUR-DEVICE",
        notice_version_for("PUR-DEVICE"),
        granted=True,
        decision_code="test.granted",
    )
    owned: set[str] = set()
    responses, start_drain = _handle_action(
        DeviceOrchestrator(),
        account,
        {"action": "connect", "device_type": "muse_2", "discovery_device_id": "device_alpha"},
        owned,
    )
    assert responses == [{"type": "error", "msg": "capability service unavailable"}]
    assert start_drain is False
    assert owned == set()


def test_connect_manager_error_returns_error() -> None:
    """A manager error becomes an error answer."""
    stub = _StubManager()
    mgr = cast(DeviceOrchestrator, stub)
    stub.raise_on_connect = ValueError("bad config")
    responses, start_drain = _handle_action(
        mgr, "alice", {"action": "connect", "device_type": "synthetic_eeg"}, set()
    )
    assert responses[0]["type"] == "error"
    assert responses[0]["msg"] == "bad config"
    assert start_drain is False


def test_disconnect_owned_device() -> None:
    """The socket's own device is disconnected with its owner."""
    stub = _StubManager()
    mgr = cast(DeviceOrchestrator, stub)
    owned: set[str] = set()
    _handle_action(mgr, "alice", {"action": "connect", "device_type": "synthetic_eeg"}, owned)
    responses, start_drain = _handle_action(
        mgr, "alice", {"action": "disconnect", "device_id": "dev0"}, owned
    )
    assert responses[0] == {"type": "disconnected", "device_id": "dev0"}
    assert start_drain is False
    assert owned == set()
    assert stub.disconnected == [("dev0", "alice")]


def test_disconnect_unknown_device_returns_error() -> None:
    """Disconnecting an unknown device answers not found."""
    stub = _StubManager()
    mgr = cast(DeviceOrchestrator, stub)
    responses, _ = _handle_action(
        mgr, "alice", {"action": "disconnect", "device_id": "ghost"}, set()
    )
    assert responses[0]["type"] == "error"
    assert "Not found" in responses[0]["msg"]


def test_status_is_owner_scoped() -> None:
    """Status is requested for the socket's account."""
    stub = _StubManager()
    mgr = cast(DeviceOrchestrator, stub)
    responses, start_drain = _handle_action(mgr, "alice", {"action": "status"}, set())
    assert responses[0]["type"] == "status"
    assert start_drain is False
    assert stub.status_owner == "alice"


def test_unknown_action_returns_error() -> None:
    """An unknown action answers an error."""
    stub = _StubManager()
    mgr = cast(DeviceOrchestrator, stub)
    responses, _ = _handle_action(mgr, "alice", {"action": "bogus"}, set())
    assert responses[0]["type"] == "error"
    assert "Unknown action" in responses[0]["msg"]


def test_lazy_manager_initialises_and_caches() -> None:
    """The lazy manager is created once and reused."""
    ws_devices._manager = None
    first = ws_devices._lazy_manager()
    assert first is not None
    assert ws_devices._lazy_manager() is first
