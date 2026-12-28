# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL clocks and device connections
"""Check LSL timing, account choices and local device connections.

Use native streams for clock refresh and loss. Hosted applications must refuse
both inlets and outlets. Paired publication is exercised in test_lsl_outlet.py.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from queue import Queue
from typing import Any, cast

import pylsl
import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import biometric_choice_given
from fluctara.contracts.frames import SignalFrame, TimeOrigin, TimeRole
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceTransport,
    DeviceType,
)
from fluctara.devices.errors import (
    LOCAL_HARDWARE_RUNTIME_REQUIRED,
    STREAM_LOST_TRANSPORT_ERROR,
    DeviceNotIntegratedError,
    LocalHardwareRuntimeRequiredError,
)
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter
from fluctara.devices.neuro.lsl_adapter import (
    MIN_CLOCK_UNCERTAINTY_NS,
    LslAdapter,
    LslStimulusOutlet,
)
from fluctara.devices.neuro.lsl_frames import LslChunkClockState
from fluctara.devices.neuro.lsl_xml import LSL_UNIT_NOT_DECLARED_QUALITY_CODE
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app
from tests.device_choices import device_choices, record_biometric_choice

pytestmark = pytest.mark.usefixtures("pro_members")

WAIT_S = 120.0

#: Allow for probe delay on a busy host. Check the 12.5 s correction separately on recorded data.
CLOCK_ROOM_NS = 1_000_000_000


def _eventually(condition: Callable[[], bool], timeout_s: float = WAIT_S) -> bool:
    """Observe an asynchronous state change without sending another sample."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def _make_lsl_outlet(
    *,
    stream_type: str = "EEG",
    channel_count: int = 4,
    rate_hz: float = 256.0,
) -> tuple[pylsl.StreamOutlet, str]:
    """Open a real local ``pylsl.StreamOutlet`` with a unique stream name."""
    name = f"fluctara-lsl-{uuid.uuid4().hex[:10]}"
    info = pylsl.StreamInfo(
        name,
        stream_type,
        channel_count,
        rate_hz,
        "float32",
        f"{name}-source",
    )
    return pylsl.StreamOutlet(info), name


def _lsl_capability_descriptor(catalogue_type: str = "lsl_stream") -> dict[str, Any]:
    """Read a complete capability record with the requested catalogue type."""
    examples = json.loads(
        Path("tests/fixtures/capability_descriptor_v1_examples.json").read_text(encoding="utf-8")
    )
    descriptor = cast(dict[str, Any], examples["known"])
    descriptor["identity"]["catalogue_type"] = catalogue_type
    return descriptor


def test_lsl_catalog_entry_routes_exclusively_to_lsl_and_never_brainflow() -> None:
    """``LSL_STREAM`` advertises ``lsl_local`` and is refused by ``BrainFlowAdapter``."""
    info = DEVICE_CATALOG[DeviceType.LSL_STREAM]
    assert info.lsl_connectable is True
    assert info.brainflow_connectable is False
    assert info.server_connectable is True
    assert info.board_id == -1
    assert any(path.transport is DeviceTransport.LSL_LOCAL for path in info.paths)

    bf_adapter = BrainFlowAdapter(info)
    with pytest.raises(DeviceNotIntegratedError):
        bf_adapter.connect()


def test_lsl_adapter_and_orchestrator_clock_sync_round_trip_and_loss() -> None:
    """Real ``pylsl`` outlet flows through ``DeviceOrchestrator`` with corrected timestamps."""
    outlet, name = _make_lsl_outlet(stream_type="EEG", channel_count=4, rate_hz=256.0)
    orchestrator = DeviceOrchestrator()
    queue: Queue[dict[str, Any]] = Queue(maxsize=64)
    orchestrator.add_listener(queue)

    conn = orchestrator.connect(
        DeviceType.LSL_STREAM,
        owner="lsl-researcher",
        lsl_stream_type="EEG",
        lsl_stream_name=name,
        lsl_resolve_timeout_s=WAIT_S,
        lsl_stall_timeout_s=60.0,
        lsl_time_correction_interval_s=0.05,
    )
    device_id = conn["device_id"]
    try:
        assert conn["device_type"] == "lsl_stream"
        assert conn["qualification"] == "adapter_implemented_unqualified"
        assert orchestrator.status()["connections"][device_id]["simulated"] is False
        assert conn["status"] == "connected"

        assert outlet.wait_for_consumers(WAIT_S)
        collected: list[dict[str, Any]] = []
        push_mono_before = time.monotonic_ns()
        for sequence in range(3):
            outlet.push_chunk([[10.0 + sequence, 20.0, 30.0, 40.0]] * 8)
            collected.append(queue.get(timeout=WAIT_S))
        push_mono_after = time.monotonic_ns()

        frames = [SignalFrame.model_validate(item["frame"]) for item in collected]
        assert [item["device_id"] for item in collected] == [device_id] * 3
        assert {frame.stream_id for frame in frames} == {f"lsl:{name}"}
        assert [signal_frame_channels(frame)[0] for frame in frames] == [
            [10.0 + i] * 8 for i in range(3)
        ]
        first = frames[0]
        assert first.time.role is TimeRole.EXPERIMENT_CORRECTED
        assert first.time.origin is TimeOrigin.CORRECTED_ESTIMATE
        assert first.time.domain_id == "host.monotonic"
        assert first.time.uncertainty_ns is not None
        assert first.time.uncertainty_ns >= MIN_CLOCK_UNCERTAINTY_NS
        # Bare EEG outlet omits <unit>, so clock sync succeeds while unit warnings are explicit.
        assert [q.code for q in first.quality] == [LSL_UNIT_NOT_DECLARED_QUALITY_CODE] * 4
        assert [q.channel_index for q in first.quality] == [0, 1, 2, 3]

        assert first.source_timestamp_ns is not None
        assert push_mono_before - CLOCK_ROOM_NS <= first.source_timestamp_ns
        assert first.source_timestamp_ns <= push_mono_after + CLOCK_ROOM_NS
        assert isinstance(first.clock_drift_ns, int)
        # Drift includes delivery time between these two readings.
        assert abs(first.clock_drift_ns) < push_mono_after - push_mono_before + CLOCK_ROOM_NS

        raw_frame = collected[0]["frame"]
        assert isinstance(raw_frame["lsl_time_correction_s"], float)
        assert abs(raw_frame["lsl_time_correction_s"]) * 1e9 < CLOCK_ROOM_NS
        assert raw_frame["lsl_clock_uncertainty_ns"] >= MIN_CLOCK_UNCERTAINTY_NS

        latest = orchestrator.latest_data(owner="lsl-researcher")
        assert latest is not None
        assert len(latest["eeg_channels"]) == 4
        assert isinstance(latest["source_timestamp_ns"], int)

        # Vanishing the outlet reports transport loss and unplugs the connection cleanly.
        del outlet
        assert _eventually(
            lambda: any(
                item["device_id"] == device_id and item["reason"] == STREAM_LOST_TRANSPORT_ERROR
                for item in orchestrator.lost_devices(owner="lsl-researcher")
            )
        )
        assert device_id not in orchestrator.status(owner="lsl-researcher")["connections"]
    finally:
        orchestrator.disconnect_physical("lsl-researcher")
        orchestrator.remove_listener(queue)


def test_lsl_clock_refresh_keeps_raw_chunks_and_frames_on_the_same_measurement() -> None:
    """Observe two native anchors and compare raw timestamps with the delivered frames."""
    outlet, name = _make_lsl_outlet(stream_type="EEG", channel_count=2, rate_hz=200.0)
    adapter = LslAdapter(
        name=name, resolve_timeout=WAIT_S, stall_timeout=60.0, time_correction_interval_s=0.05
    )
    chunks: Queue[tuple[list[list[float]], list[float], LslChunkClockState | None, int]] = Queue()
    received: Queue[SignalFrame] = Queue()

    def receive_chunk(
        channels: list[list[float]],
        stamps: list[float],
        clock: LslChunkClockState | None,
        arrival: int,
    ) -> None:
        """Retain the same measurement the recording callback would receive."""
        chunks.put((channels, stamps, clock, arrival))

    try:
        adapter.connect()
        assert adapter.stream_id == f"lsl:{name}"
        assert adapter.stream_ids == (f"lsl:{name}",)
        assert adapter.last_time_correction_s is not None
        assert abs(adapter.last_time_correction_s) * 1e9 < CLOCK_ROOM_NS
        assert adapter.last_clock_uncertainty_ns is not None
        assert adapter.last_clock_uncertainty_ns >= MIN_CLOCK_UNCERTAINTY_NS
        adapter.start_stream(received.put, on_chunk=receive_chunk)
        assert outlet.wait_for_consumers(WAIT_S)
        first: LslChunkClockState | None = None
        deadline = time.monotonic() + WAIT_S
        while True:
            mono_before_push = time.monotonic_ns()
            outlet.push_chunk([[1.5, -2.5]] * 4)
            frame = received.get(timeout=WAIT_S)
            mono_after_receipt = time.monotonic_ns()
            channels, stamps, sampled, arrival = chunks.get(timeout=WAIT_S)
            assert channels == [[1.5] * 4, [-2.5] * 4]
            assert sampled is not None
            assert frame.time.role is TimeRole.EXPERIMENT_CORRECTED
            assert frame.source_timestamp_ns is not None
            assert frame.source_timestamp_ns == sampled.corrected_ns(stamps[-1])
            assert mono_before_push <= arrival <= mono_after_receipt
            assert mono_before_push - CLOCK_ROOM_NS <= frame.source_timestamp_ns
            assert frame.source_timestamp_ns <= mono_after_receipt + CLOCK_ROOM_NS
            assert frame.clock_drift_ns is not None
            assert frame.clock_drift_ns == frame.source_timestamp_ns - arrival
            delivery_room_ns = mono_after_receipt - mono_before_push + CLOCK_ROOM_NS
            assert -delivery_room_ns <= frame.clock_drift_ns < CLOCK_ROOM_NS
            assert frame.time.uncertainty_ns == sampled.uncertainty_ns
            assert frame.model_dump()["lsl_time_correction_s"] == sampled.offset_s
            if first is None:
                first = sampled
            elif sampled.anchor_mono_ns > first.anchor_mono_ns:
                break
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert adapter.last_clock_uncertainty_ns is not None
        assert adapter.last_clock_uncertainty_ns >= MIN_CLOCK_UNCERTAINTY_NS
    finally:
        adapter.disconnect()
        del outlet


@pytest.mark.parametrize(
    ("kind", "measure", "unit", "view"),
    [
        ("EEG", "eeg.potential", "uV", "eeg_channels"),
        ("PPG", "ppg.optical", "1", "ppg_channels"),
        ("EDA", "eda.conductance", "uS", "eda_channels"),
        ("Markers", "event.marker", "1", "marker_channels"),
        ("CustomBio", "custombio.sample", "1", None),
        ("ExG", "exg.sample", "1", None),
    ],
)
def test_lsl_stream_types_and_biometric_consent_and_withdrawal(
    kind: str, measure: str, unit: str, view: str | None
) -> None:
    """Verify a real account decision and the delivered channel contract for each type."""
    owner = f"lsl-{uuid.uuid4().hex}"
    outlet, name = _make_lsl_outlet(stream_type=kind, channel_count=2, rate_hz=100.0)
    manager = DeviceOrchestrator(biometric_consent_checker=biometric_choice_given)
    events: Queue[dict[str, Any]] = Queue()
    manager.add_listener(events, owner=owner)
    with device_choices(":memory:") as journal:
        record_biometric_choice(journal, "another", granted=True)
        key = manager.connect(
            DeviceType.LSL_STREAM,
            owner=owner,
            lsl_stream_type=kind,
            lsl_stream_name=name,
            lsl_resolve_timeout_s=WAIT_S,
            lsl_stall_timeout_s=WAIT_S,
        )["device_id"]
        try:
            assert outlet.wait_for_consumers(WAIT_S)
            outlet.push_chunk([[10.0, 20.0]] * 4)
            assert _eventually(lambda: manager.biometric_refusals > 0)
            assert manager.latest_data(owner=owner) is None
            assert events.empty()

            record_biometric_choice(journal, owner, granted=True)
            outlet.push_chunk([[0.5, -0.25], [0.75, -0.5], [0.25, -0.75], [1.0, -1.0]])
            sample = events.get(timeout=WAIT_S)
            assert sample["device_id"] == key
            frame = SignalFrame.model_validate(sample["frame"])
            assert frame.stream_id == f"lsl:{name}"
            assert [(ch.measure_id, ch.unit_ucum) for ch in frame.channels] == [(measure, unit)] * 2
            expected = [[0.5, 0.75, 0.25, 1.0], [-0.25, -0.5, -0.75, -1.0]]
            assert signal_frame_channels(frame) == expected
            if view is not None:
                assert sample[view] == expected
            if view != "eeg_channels":
                assert sample["eeg_channels"] == []
            warnings = [
                q.channel_index
                for q in frame.quality
                if q.code == LSL_UNIT_NOT_DECLARED_QUALITY_CODE
            ]
            assert warnings == ([] if kind == "Markers" else [0, 1])
            assert manager.latest_data(owner=owner) == sample
            assert manager.latest_data(owner="another") is None

            previous = manager.biometric_refusals
            record_biometric_choice(journal, owner, granted=False)
            outlet.push_chunk([[30.0, 40.0]] * 4)
            assert _eventually(lambda: manager.biometric_refusals > previous)
            assert events.empty()
            assert manager.forget_biometrics(owner) == 1
            assert key not in manager.status(owner=owner)["connections"]
            assert manager.latest_data(owner=owner) is None
        finally:
            manager.disconnect_physical(owner)
            manager.remove_listener(events)


def _check_live_withdrawal(
    client: TestClient, request: dict[str, Any], outlet: pylsl.StreamOutlet
) -> None:
    """Read the actual EEG packet, withdraw while connected and check the public views."""
    result = client.post("/api/v1/devices/connect", json=request)
    assert result.status_code == 200, result.text
    key = result.json()["device_id"]
    try:
        assert outlet.wait_for_consumers(WAIT_S)
        outlet.push_chunk([[0.25, 0.5], [0.75, 1.0]])

        def received() -> bool:
            """Wait for the authenticated account to see this connection's first packet."""
            response = client.get("/api/v1/devices/data")
            assert response.status_code == 200
            data = response.json()
            if data.get("device_id") != key:
                return False
            assert data["eeg_channels"] == [[0.25, 0.75], [0.5, 1.0]]
            return True

        assert _eventually(received)
        observer = f"lsl-rest-{uuid.uuid4().hex}"
        headers = {"Authorization": f"Bearer {create_token(observer, get_auth_secret())}"}
        other = client.get("/api/v1/devices/data", headers=headers)
        assert other.status_code == 200
        assert other.json() == {"eeg_channels": None, "hr_rr_ms": None, "timestamp": None}
        assert received()
        withdrawal = client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
        assert withdrawal.status_code == 200, withdrawal.text
        status = client.get("/api/v1/devices/status")
        assert status.status_code == 200 and status.json()["connections"] == {}
        latest = client.get("/api/v1/devices/data")
        assert latest.status_code == 200
        assert latest.json() == {"eeg_channels": None, "hr_rr_ms": None, "timestamp": None}
    finally:
        closed = client.post("/api/v1/devices/disconnect", json={"device_id": key})
    assert closed.status_code == 404


@contextmanager
def _local_device_api(folder: Path) -> Iterator[TestClient]:
    """Start with local storage and restore both settings after the hosted refusal."""
    local = {"FLUCTARA_DB_PATH": str(folder / "app.db"), "FLUCTARA_PRODUCTION": "false"}
    previous = {name: os.environ.get(name) for name in local}
    try:
        os.environ.update(local)
        with device_choices(folder / "rights.db"), closing(TestClient(create_app())) as client:
            yield client
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def test_lsl_rest_connect_and_production_vps_refusal(tmp_path: Path) -> None:
    """Check manual disconnect, withdrawal and the hosted refusal on the same account."""
    owner = "lsl-rest-user"
    outlet, name = _make_lsl_outlet(stream_type="EEG", channel_count=2, rate_hz=128.0)
    request = {
        "device_type": "lsl_stream",
        "discovery_device_id": "device_alpha",
        "allow_unqualified_device": True,
        "lsl_stream_type": "EEG",
        "lsl_stream_name": name,
    }
    with _local_device_api(tmp_path) as client:
        client.headers["Authorization"] = f"Bearer {create_token(owner, get_auth_secret())}"
        cap = client.post("/api/v1/capabilities/devices", json=_lsl_capability_descriptor())
        assert cap.status_code == 200, cap.text

        def grant(purpose: str) -> None:
            """Apply the decision through the account's privacy settings."""
            choice = client.post(
                "/api/v1/privacy/consent", json={"purpose": purpose, "granted": True}
            )
            assert choice.status_code == 200, choice.text

        grant("PUR-DEVICE")
        grant("PUR-BIOMETRIC")
        assert biometric_choice_given(owner)
        connected = client.post("/api/v1/devices/connect", json=request)
        assert connected.status_code == 200, connected.text
        key = connected.json()["device_id"]
        manual = client.post("/api/v1/devices/disconnect", json={"device_id": key})
        assert manual.status_code == 200
        _check_live_withdrawal(client, request, outlet)
        assert not biometric_choice_given(owner)
        grant("PUR-BIOMETRIC")
        assert biometric_choice_given(owner)

        # The same grants and available local stream cannot override production mode.
        os.environ["FLUCTARA_PRODUCTION"] = "true"
        with pytest.raises(LocalHardwareRuntimeRequiredError):
            LslAdapter(stream_type="EEG", name=name).connect()
        with pytest.raises(LocalHardwareRuntimeRequiredError):
            DeviceOrchestrator().connect(
                DeviceType.LSL_STREAM, owner=owner, lsl_stream_type="EEG", lsl_stream_name=name
            )
        with pytest.raises(LocalHardwareRuntimeRequiredError):
            LslStimulusOutlet().open()
        refusal = client.post("/api/v1/devices/connect", json=request)
        assert refusal.status_code == 409
        assert refusal.json() == {"detail": LOCAL_HARDWARE_RUNTIME_REQUIRED}


def test_lsl_validation_and_clock_sync_degradation_paths() -> None:
    """Invalid parameters raise ``ValueError`` and unavailable clock sync degrades cleanly."""
    with pytest.raises(ValueError, match="stall_timeout"):
        LslAdapter(stall_timeout=0.0)
    with pytest.raises(ValueError, match="time_correction_interval_s"):
        LslAdapter(time_correction_interval_s=0.0)
    with pytest.raises(ValueError, match="stream names"):
        LslStimulusOutlet(stimulus_name="")
    with pytest.raises(ValueError, match="nominal_srate"):
        LslStimulusOutlet(nominal_srate=-1.0)

    # The publisher itself can provide a non-finite timestamp.
    outlet, name = _make_lsl_outlet(stream_type="EEG", channel_count=2, rate_hz=100.0)
    adapter = LslAdapter(name=name, resolve_timeout=WAIT_S, stall_timeout=WAIT_S)
    frames: Queue[SignalFrame] = Queue()
    try:
        adapter.connect()
        adapter.start_stream(frames.put)
        assert outlet.wait_for_consumers(WAIT_S)
        outlet.push_sample([1.0, 2.0], timestamp=float("nan"))
        degraded = frames.get(timeout=WAIT_S)
        assert degraded.samples.values == [1.0, 2.0]
        assert degraded.time.role is TimeRole.HOST_RECEIVE
        assert degraded.quality[0].code == "lsl_source_clock_unverified"
    finally:
        adapter.disconnect()
        del outlet
