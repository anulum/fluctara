# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device message dispatch
"""Check synchronous socket decisions and observe the resulting devices and signals."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from queue import Queue
from typing import Any

import numpy as np
import pytest

import fluctara.ws.devices as ws_devices
from fluctara.devices.catalog import DeviceType
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.ws.devices import _handle_action
from tests.device_choices import device_choices
from tests.unit._freeeeg32 import freeeeg32_port

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture
def mgr() -> Iterator[DeviceOrchestrator]:
    """Use the socket's regular consent-aware manager and release every generator."""
    ws_devices._manager = None
    manager = ws_devices._lazy_manager()
    try:
        yield manager
    finally:
        for device_id in manager.status()["connections"]:
            manager.disconnect(device_id)


@pytest.fixture
def samples(mgr: DeviceOrchestrator) -> Iterator[Queue[dict[str, Any]]]:
    """Receive the same account-scoped batches as the socket worker."""
    queue: Queue[dict[str, Any]] = Queue(maxsize=100)
    mgr.add_listener(queue, owner="alice")
    try:
        yield queue
    finally:
        mgr.remove_listener(queue)


def _readings(samples: Queue[dict[str, Any]], device_id: str) -> Iterator[dict[str, Any]]:
    """Bound the wait for enough samples from the requested connection."""
    deadline = time.monotonic() + 120
    while (remaining := deadline - time.monotonic()) > 0:
        reading = samples.get(timeout=remaining)
        assert reading["device_id"] == device_id
        yield reading
    raise AssertionError("insufficient signal within two minutes")


def test_connect_returns_connected_and_requests_drain(mgr: DeviceOrchestrator) -> None:
    """A successful connect binds the new source to the account and requests delivery."""
    owned: set[str] = set()
    responses, start_drain = _handle_action(
        mgr, "alice", {"action": "connect", "device_type": "synthetic_eeg"}, owned
    )
    assert responses[0]["type"] == "connected"
    assert start_drain is True
    device_id = responses[0]["device_id"]
    assert owned == {device_id}
    assert mgr.owner_of(device_id) == "alice"


def test_connect_with_eeg_frequency_builds_config(
    mgr: DeviceOrchestrator, samples: Queue[dict[str, Any]]
) -> None:
    """The generated EEG peaks at the requested nondefault frequency."""
    requested = 16.0
    responses, start_drain = _handle_action(
        mgr,
        "alice",
        {"action": "connect", "device_type": "synthetic_eeg", "eeg_frequency_hz": requested},
        set(),
    )
    assert responses[0]["type"] == "connected"
    assert start_drain is True
    readings = _readings(samples, responses[0]["device_id"])
    first = next(readings)
    rate = first["sample_rate"]
    assert rate == 256
    values: list[float] = list(first["eeg_channels"][0])
    while len(values) < rate:
        values.extend(next(readings)["eeg_channels"][0])
    # Exactly one second of data puts adjacent Fourier bins one hertz apart.
    spectrum = np.abs(np.fft.rfft(values[:rate]))
    assert np.argmax(spectrum) == requested


def test_connect_with_hr_bpm_builds_config(
    mgr: DeviceOrchestrator, samples: Queue[dict[str, Any]]
) -> None:
    """The requested 120 bpm produces an interval near 500 ms with the generator's jitter."""
    responses, start_drain = _handle_action(
        mgr,
        "alice",
        {"action": "connect", "device_type": "synthetic_hr", "hr_bpm": 120.0},
        set(),
    )
    assert responses[0]["type"] == "connected"
    assert start_drain is True
    readings = _readings(samples, responses[0]["device_id"])
    first = next(reading for reading in readings if "hr_rr_ms" in reading)
    assert "eeg_channels" not in first
    assert 400 < first["hr_rr_ms"] < 600


def test_connect_unknown_type_returns_error(mgr: DeviceOrchestrator) -> None:
    """An unknown device type answers an error without a drain."""
    responses, start_drain = _handle_action(
        mgr, "alice", {"action": "connect", "device_type": "nope"}, set()
    )
    assert responses[0]["type"] == "error"
    assert "Unknown device" in responses[0]["msg"]
    assert start_drain is False


def test_connect_physical_requires_device_choice_and_discovered_descriptor(
    mgr: DeviceOrchestrator, tmp_path: Path
) -> None:
    """A physical device requires PUR-DEVICE before checking for a discovery id."""
    from datetime import UTC, datetime, timedelta

    from fluctara.privacy.registry import notice_version_for
    from fluctara.ws.auth import DEVICE_CHOICE_REQUIRED

    uid = "alice-ws-unit-purpose"
    with device_choices(tmp_path / "rights.db") as choices:
        responses, start_drain = _handle_action(
            mgr,
            uid,
            {"action": "connect", "device_type": "muse_2"},
            set(),
        )
        assert responses == [DEVICE_CHOICE_REQUIRED]
        assert start_drain is False

        choices.record_grant(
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
        choices.record_grant(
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
        choices.record_grant(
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
        choices.record_grant(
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


def test_disconnect_physical_devices_handles_uninitialised_and_active_manager() -> None:
    """A withdrawal releases only that account's open serial session."""
    ws_devices._manager = None
    assert ws_devices.disconnect_physical_devices("alice") == 0
    assert ws_devices._manager is None

    manager = ws_devices._lazy_manager()
    with freeeeg32_port() as port:
        connection = manager.connect(DeviceType.FREEEEG32, serial_port=port.path, owner="alice")
        try:
            assert port.board.is_prepared()
            assert ws_devices.disconnect_physical_devices("bob") == 0
            assert port.board.is_prepared()
            assert ws_devices.disconnect_physical_devices("alice") == 1
            assert not port.board.is_prepared()
            assert manager.owner_of(connection["device_id"]) is None
            assert ws_devices.disconnect_physical_devices("alice") == 0
        finally:
            manager.disconnect_physical("alice")


def test_connect_physical_without_an_adapter_is_refused_before_discovery(
    mgr: DeviceOrchestrator,
) -> None:
    """A physical device without an adapter is refused before the descriptor check."""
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


def test_connect_physical_without_a_capability_service_is_refused(
    mgr: DeviceOrchestrator, tmp_path: Path
) -> None:
    """A connectable device and a granted choice do not suffice without the discovery records."""
    from fluctara.privacy.registry import notice_version_for

    account = "no-capability-records"
    with device_choices(tmp_path / "rights.db") as choices:
        choices.record_grant(
            account,
            "PUR-DEVICE",
            notice_version_for("PUR-DEVICE"),
            granted=True,
            decision_code="test.granted",
        )
        owned: set[str] = set()
        responses, start_drain = _handle_action(
            mgr,
            account,
            {"action": "connect", "device_type": "muse_2", "discovery_device_id": "device_alpha"},
            owned,
        )
    assert responses == [{"type": "error", "msg": "capability service unavailable"}]
    assert start_drain is False
    assert owned == set()


def test_connect_manager_error_returns_error(mgr: DeviceOrchestrator) -> None:
    """A local board montage cannot be applied to a generated EEG source."""
    owned: set[str] = set()
    responses, start_drain = _handle_action(
        mgr,
        "alice",
        {
            "action": "connect",
            "device_type": "synthetic_eeg",
            "brainflow_exg_montage": [{"row": 1, "modality": "ecg"}],
        },
        owned,
    )
    assert responses == [
        {"type": "error", "msg": "BrainFlow ExG montage requires a local BrainFlow device"}
    ]
    assert start_drain is False
    assert not owned
    assert mgr.status() == {"connections": {}}


def test_disconnect_owned_device(mgr: DeviceOrchestrator) -> None:
    """Only the account that owns the generator can disconnect it."""
    owned: set[str] = set()
    responses, _ = _handle_action(
        mgr, "alice", {"action": "connect", "device_type": "synthetic_eeg"}, owned
    )
    device_id = responses[0]["device_id"]
    request = {"action": "disconnect", "device_id": device_id}
    denied, drain = _handle_action(mgr, "bob", request, set())
    assert denied == [{"type": "error", "msg": f"Not found: {device_id}"}]
    assert drain is False
    assert mgr.owner_of(device_id) == "alice"
    assert owned == {device_id}

    responses, start_drain = _handle_action(mgr, "alice", request, owned)
    assert responses == [{"type": "disconnected", "device_id": device_id}]
    assert start_drain is False
    assert not owned
    assert mgr.owner_of(device_id) is None


def test_disconnect_unknown_device_returns_error(mgr: DeviceOrchestrator) -> None:
    """Disconnecting an unknown device answers not found."""
    responses, _ = _handle_action(
        mgr, "alice", {"action": "disconnect", "device_id": "ghost"}, set()
    )
    assert responses[0]["type"] == "error"
    assert "Not found" in responses[0]["msg"]


def test_status_is_owner_scoped(mgr: DeviceOrchestrator) -> None:
    """Two active accounts each see just their own generator."""
    alice = mgr.connect(DeviceType.SYNTHETIC_EEG, owner="alice")
    bob = mgr.connect(DeviceType.SYNTHETIC_HR, owner="bob")
    assert alice["device_id"] != bob["device_id"]
    for account, connection in (("alice", alice), ("bob", bob)):
        responses, start_drain = _handle_action(mgr, account, {"action": "status"}, set())
        assert responses[0]["type"] == "status"
        assert start_drain is False
        assert list(responses[0]["connections"]) == [connection["device_id"]]


def test_unknown_action_returns_error(mgr: DeviceOrchestrator) -> None:
    """An unknown action answers an error."""
    responses, _ = _handle_action(mgr, "alice", {"action": "bogus"}, set())
    assert responses[0]["type"] == "error"
    assert "Unknown action" in responses[0]["msg"]


def test_lazy_manager_initialises_and_caches() -> None:
    """The lazy manager is created once and reused."""
    ws_devices._manager = None
    first = ws_devices._lazy_manager()
    assert first is not None
    assert ws_devices._lazy_manager() is first
