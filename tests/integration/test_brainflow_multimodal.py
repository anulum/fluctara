# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-modal BrainFlow Ingestion Integration Tests
"""Real-surface tests for multi-modal BrainFlow ingestion, adaptive polling, hardware timestamps,
``PUR-BIOMETRIC`` admission/forgetting and production-profile refusal.
"""

from __future__ import annotations

import json
import math
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from queue import Empty, Queue
from typing import Any, cast

import numpy as np
import pytest
from brainflow.board_shim import BoardIds, BoardShim
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from fluctara.api.v1 import devices as api_devices
from fluctara.api.v1.privacy import biometric_choice_given, reset_rights_store
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.config import local_hardware_transports_enabled
from fluctara.contracts.frames import SignalFrame, TimeOrigin, TimeRole
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceCategory,
    DeviceInfo,
    DevicePath,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.errors import (
    LOCAL_HARDWARE_RUNTIME_REQUIRED,
    BiometricChoiceRequiredError,
    LocalHardwareRuntimeRequiredError,
)
from fluctara.devices.frames import (
    SignalChannel,
    SignalFrameFactory,
    signal_frame_to_device_data,
)
from fluctara.devices.neuro import brainflow_adapter
from fluctara.devices.neuro.brainflow_adapter import (
    HIGH_RATE_DEFAULT_POLL_S,
    BrainFlowAdapter,
    default_poll_interval_s,
    describe_brainflow_presets,
    parse_brainflow_descriptor,
)
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app
from fluctara.ws import devices as ws_devices

pytestmark = pytest.mark.usefixtures("pro_members")

SYNTHETIC_BOARD = BoardIds.SYNTHETIC_BOARD.value
WAIT_S = 120.0


def _synthetic_multimodal_device() -> DeviceInfo:
    """Catalogue descriptor pointing at BrainFlow's in-process multi-modal synthetic board."""
    return DeviceInfo(
        device_type=DeviceType.OPENBCI_CYTON,
        category=DeviceCategory.EEG,
        board_id=SYNTHETIC_BOARD,
        eeg_channels=tuple(BoardShim.get_eeg_channels(SYNTHETIC_BOARD)),
        sample_rate=BoardShim.get_sampling_rate(SYNTHETIC_BOARD),
        display_name="BrainFlow multi-modal synthetic board",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "In-process BrainFlow synthetic board for multi-modal verification.",
            ),
        ),
    )


def _eventually(condition: Callable[[], bool], timeout_s: float = WAIT_S) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


@pytest.fixture(autouse=True)
def _quiet_brainflow_sessions() -> Iterator[None]:
    BoardShim.disable_board_logger()
    yield
    BoardShim.release_all_sessions()


def _known_descriptor(catalogue_type: str = "muse_2") -> dict[str, Any]:
    examples = json.loads(
        Path("tests/fixtures/capability_descriptor_v1_examples.json").read_text(encoding="utf-8")
    )
    descriptor = cast(dict[str, Any], examples["known"])
    descriptor["identity"]["catalogue_type"] = catalogue_type
    return descriptor


def test_brainflow_synthetic_board_preserves_timestamps_and_simulation_identity() -> None:
    """Real BrainFlow SYNTHETIC_BOARD streams EEG, PPG, EDA, temperature, IMU and timestamps."""
    orchestrator = DeviceOrchestrator(
        catalog={DeviceType.OPENBCI_CYTON: _synthetic_multimodal_device()}
    )
    queue: Queue[dict[str, Any]] = Queue(maxsize=64)
    coordinator = ClosedLoopCoordinator()
    orchestrator.set_coordinator(coordinator)
    orchestrator.add_listener(queue)

    conn = orchestrator.connect(DeviceType.OPENBCI_CYTON, owner="researcher-1")
    device_id = conn["device_id"]
    try:
        collected: list[dict[str, Any]] = []
        deadline = time.monotonic() + WAIT_S
        while len(collected) < 4 and time.monotonic() < deadline:
            try:
                collected.append(queue.get(timeout=0.1))
            except Empty:
                continue

        assert len(collected) >= 4, "expected at least four multi-modal batches"
        parsed_frames = [SignalFrame.model_validate(item["frame"]) for item in collected]
        first = parsed_frames[0]

        measure_ids = {ch.measure_id for ch in first.channels}
        assert {
            "eeg.potential",
            "ppg.optical",
            "eda.conductance",
            "skin.temperature",
            "imu.acceleration",
            "imu.angular_velocity",
            "event.marker",
        }.issubset(measure_ids)
        assert first.source.source_kind == "brainflow.multimodal"

        latest = orchestrator.latest_data(owner="researcher-1")
        assert latest is not None
        assert len(latest["eeg_channels"]) == 16
        assert len(latest["ppg_channels"]) == 2
        assert len(latest["eda_channels"]) == 1
        assert len(latest["temperature_channels"]) == 1
        assert len(latest["accel_channels"]) == 3
        assert len(latest["gyro_channels"]) == 3
        assert len(latest["marker_channels"]) == 1
        assert isinstance(latest["source_timestamp_ns"], int)
        assert isinstance(latest["clock_drift_ns"], int)

        assert conn["qualification"] == IntegrationStatus.SIMULATED.value
        status = orchestrator.status(owner="researcher-1")["connections"][device_id]
        assert status["simulated"] is True
        assert status["recent_signals"]["eeg"]["simulated"] is True
        receipts = coordinator.trust_receipts(50)
        assert receipts and all(row["source_simulated"] for row in receipts)

        # Monotonic board timestamps and exact sample-count preservation across batches.
        prev_src_ts: int | None = None
        prev_arrival_ns: int | None = None
        for item, frame in zip(collected, parsed_frames, strict=True):
            assert frame.source.simulated
            assert frame.time.role is TimeRole.SYNTHETIC_SIMULATION
            assert frame.time.origin is TimeOrigin.SYNTHETIC
            assert frame.time.domain_id == f"simulation:{frame.stream_id}"
            assert frame.sample_count > 0
            assert len(item["eeg_channels"][0]) == frame.sample_count
            assert len(item["ppg_channels"][0]) == frame.sample_count
            assert len(item["accel_channels"][0]) == frame.sample_count
            src_ts = frame.source_timestamp_ns
            assert src_ts is not None and src_ts > 0
            assert frame.clock_drift_ns is not None
            extras = frame.__pydantic_extra__ or {}
            assert isinstance(extras.get("source_timestamp_first_ns"), int)
            assert src_ts >= int(extras["source_timestamp_first_ns"])
            assert extras.get("arrival_monotonic_ns") == frame.time.ticks
            if prev_src_ts is not None:
                assert src_ts >= prev_src_ts
            if prev_arrival_ns is not None:
                assert frame.time.ticks >= prev_arrival_ns
            prev_src_ts = src_ts
            prev_arrival_ns = frame.time.ticks

        status_samples = orchestrator.status(owner="researcher-1")["connections"][device_id][
            "samples_received"
        ]
        assert status_samples >= sum(f.sample_count for f in parsed_frames)
    finally:
        orchestrator.remove_listener(queue)
        orchestrator.disconnect(device_id, owner="researcher-1")


def test_uncited_impedance_does_not_reclaim_an_assigned_signal_row() -> None:
    """Only unclaimed rows count as refusals in a generic layout with known EMG."""
    layout = parse_brainflow_descriptor(
        0,
        {"sampling_rate": 500, "emg_channels": [1, 2], "resistance_channels": [1, 2, 3, 4]},
    )
    assert layout is not None
    assert layout.row_indices == (1, 2)
    assert [channel.measure_id for channel in layout.channels] == ["emg.potential"] * 2
    assert [(r.descriptor_key, r.rows, r.reason) for r in layout.refused] == [
        ("resistance_channels", (3, 4), brainflow_adapter.UNIT_NOT_CITED)
    ]


def test_dynamic_preset_discovery_and_adaptive_poll_intervals() -> None:
    """Multi-preset boards resolve distinct modalities and adapt poll cadence by rate."""
    assert default_poll_interval_s(256.0) == HIGH_RATE_DEFAULT_POLL_S == 0.006
    assert default_poll_interval_s(250.0) == 0.006
    assert 0.008 <= default_poll_interval_s(125.0) <= 0.020
    assert default_poll_interval_s(25.0) == 0.050
    assert default_poll_interval_s(0.0) == 0.050
    assert default_poll_interval_s(float("nan")) == 0.050

    with pytest.raises(ValueError, match="poll_interval_s"):
        BrainFlowAdapter(_synthetic_multimodal_device(), poll_interval_s=0.001)
    with pytest.raises(ValueError, match="poll_interval_s"):
        BrainFlowAdapter(_synthetic_multimodal_device(), poll_interval_s=0.5)
    with pytest.raises(ValueError, match="poll_interval_s"):
        BrainFlowAdapter(_synthetic_multimodal_device(), poll_interval_s=math.nan)

    muse_presets = describe_brainflow_presets(BoardIds.MUSE_2_BOARD.value)
    assert len(muse_presets) == 3
    assert {m for p in muse_presets for m in p.modalities} == {
        "eeg",
        "accel",
        "gyro",
        "ppg",
        "marker",
    }

    emotibit_presets = describe_brainflow_presets(BoardIds.EMOTIBIT_BOARD.value)
    assert len(emotibit_presets) == 3
    # The ancillary battery row carries EmotiBit's B% battery-percent tag (a cited unit).
    assert {m for p in emotibit_presets for m in p.modalities} == {
        "accel",
        "gyro",
        "ppg",
        "eda",
        "temperature",
        "battery",
        "marker",
    }
    assert describe_brainflow_presets(999_999) == []
    assert describe_brainflow_presets(BoardIds.PLAYBACK_FILE_BOARD.value) == []
    assert parse_brainflow_descriptor(0, {"sampling_rate": 0, "eeg_channels": [1]}) is None
    assert parse_brainflow_descriptor(0, {"sampling_rate": 250}) is None
    dedup = parse_brainflow_descriptor(
        0,
        {"sampling_rate": 250, "eeg_channels": [1, 1], "ppg_channels": [1, 2]},
    )
    assert dedup is not None and dedup.row_indices == (1, 2)

    # Non-EEG board before connect() has empty fallback streams and stable stream_ids.
    emotibit_adapter = BrainFlowAdapter(DEVICE_CATALOG[DeviceType.EMOTIBIT])
    assert emotibit_adapter.stream_ids == ("brainflow:emotibit",)

    old_has = brainflow_adapter.HAS_BRAINFLOW
    try:
        brainflow_adapter.HAS_BRAINFLOW = False
        assert describe_brainflow_presets(BoardIds.SYNTHETIC_BOARD.value) == []
    finally:
        brainflow_adapter.HAS_BRAINFLOW = old_has

    adapter = BrainFlowAdapter(_synthetic_multimodal_device(), poll_interval_s=0.005)
    adapter.connect()
    try:
        assert adapter.poll_interval_s == 0.005
        assert adapter.stream_ids == (adapter.stream_id,)
        assert {"eeg", "ppg", "eda", "temperature", "accel", "gyro", "marker"}.issubset(
            set(adapter.active_modalities)
        )
    finally:
        adapter.disconnect()


def test_pur_biometric_refuses_ingestion_and_withdrawal_forgets_frames(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing PUR-BIOMETRIC refuses biometric ingestion; withdrawal clears caches and stops."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    user_id = "biometric-user"
    try:
        orchestrator = DeviceOrchestrator(
            catalog={
                DeviceType.OPENBCI_CYTON: _synthetic_multimodal_device(),
                DeviceType.SYNTHETIC_EEG: DEVICE_CATALOG[DeviceType.SYNTHETIC_EEG],
            },
            biometric_consent_checker=biometric_choice_given,
        )
        coordinator = ClosedLoopCoordinator()
        orchestrator.set_coordinator(coordinator)

        # Connect a synthetic EEG alongside the physical board to exercise synthetic admission
        # and verify PUR-BIOMETRIC withdrawal clears cached frames even when synthetic remains.
        syn_conn = orchestrator.connect(DeviceType.SYNTHETIC_EEG, owner=user_id)
        syn_device_id = syn_conn["device_id"]
        assert _eventually(lambda: orchestrator.latest_data(owner=user_id) is not None)
        orchestrator.disconnect(syn_device_id, owner=user_id)
        assert orchestrator.latest_data(owner=user_id) is None

        # Connect without PUR-BIOMETRIC: background stream frames must be refused, never cached
        # or delivered to listeners.
        listener_q: Queue[dict[str, Any]] = Queue(maxsize=16)
        orchestrator.add_listener(listener_q)
        conn = orchestrator.connect(
            DeviceType.OPENBCI_CYTON,
            owner=user_id,
            poll_interval_s=0.006,
        )
        device_id = conn["device_id"]
        assert _eventually(lambda: orchestrator.biometric_refusals > 0)
        assert orchestrator.latest_data(owner=user_id) is None
        assert listener_q.empty()

        # Explicit ingest_frame also fails closed with caller-safe BiometricChoiceRequiredError
        # for live, client-marked simulated, AND auxiliary IMU/unknown-channel sensor frames on
        # a physical connection (PUR-BIOMETRIC covers all sensor processing on physical devices).
        for simulated in (False, True):
            bio_frame = SignalFrameFactory(
                stream_id="brainflow:openbci_cyton",
                source_id="brainflow:openbci_cyton",
                source_kind="brainflow.multimodal",
                channels=[SignalChannel("ppg.channel.24", "ppg.optical", "1")],
                sample_rate_hz=250,
                epoch_id="test-epoch",
                simulated=simulated,
            ).build([[101.0, 102.0]], ticks=time.monotonic_ns(), sequence=1)
            with pytest.raises(BiometricChoiceRequiredError):
                orchestrator.ingest_frame(device_id, bio_frame, owner=user_id)
        with pytest.raises(KeyError):
            orchestrator.ingest_frame(device_id, bio_frame, owner="foreign-user")

        imu_frame = SignalFrameFactory(
            stream_id="brainflow:openbci_cyton:imu",
            source_id="brainflow:openbci_cyton",
            source_kind="brainflow.multimodal",
            channels=[SignalChannel("accel.channel.17", "imu.acceleration", "g")],
            sample_rate_hz=250,
            epoch_id="test-epoch-imu",
            simulated=False,
        ).build([[0.01, 0.02]], ticks=time.monotonic_ns(), sequence=1)
        with pytest.raises(BiometricChoiceRequiredError):
            orchestrator.ingest_frame(device_id, imu_frame, owner=user_id)
        assert orchestrator.latest_data(owner=user_id) is None
        assert listener_q.empty()

        # Grant PUR-BIOMETRIC via the real privacy route: live multi-modal and IMU frames now flow.
        client = TestClient(create_app())
        token = create_token(user_id, get_auth_secret())
        headers = {"Authorization": f"Bearer {token}"}
        granted = client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-BIOMETRIC", "granted": True},
            headers=headers,
        )
        assert granted.status_code == 200, granted.text
        projected_imu = orchestrator.ingest_frame(device_id, imu_frame, owner=user_id)
        assert projected_imu["accel_channels"] == [[0.01, 0.02]]
        assert _eventually(
            lambda: (
                (latest := orchestrator.latest_data(owner=user_id)) is not None
                and bool(latest.get("ppg_channels"))
            )
        )
        orchestrator.remove_listener(listener_q)

        # Register into REST and WS managers so PUR-BIOMETRIC withdrawal clears live state.
        old_api_mgr = api_devices._manager
        old_ws_mgr = ws_devices._manager
        api_devices._manager = None
        ws_devices._manager = None
        try:
            # The forgetters take the request's database session and do not use it.
            with Session() as unused_db:
                assert api_devices.forget_device_biometrics(user_id, unused_db) == 0
                assert ws_devices.forget_ws_device_biometrics(user_id, unused_db) == 0
            api_devices._manager = orchestrator
            ws_devices._manager = DeviceOrchestrator(
                catalog={DeviceType.OPENBCI_CYTON: _synthetic_multimodal_device()},
                biometric_consent_checker=biometric_choice_given,
            )
            ws_conn = ws_devices._manager.connect(
                DeviceType.OPENBCI_CYTON,
                serial_port="synthetic-ws-session",
                owner=user_id,
            )
            assert _eventually(
                lambda: (
                    ws_devices._manager is not None
                    and ws_devices._manager.latest_data(owner=user_id) is not None
                )
            )
            assert ws_conn["status"] == "connected"
            syn_keep = orchestrator.connect(DeviceType.SYNTHETIC_EEG, owner=user_id)
            assert _eventually(
                lambda: (
                    (cur := orchestrator.latest_data(owner=user_id)) is not None
                    and cur.get("device_id") == syn_keep["device_id"]
                )
            )

            withdrawn = client.post(
                "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC",
                headers=headers,
            )
            assert withdrawn.status_code == 200, withdrawn.text
            # Physical connections on both REST and WS managers are disconnected; the synthetic
            # stream stays connected, so any cached frame on `orchestrator` may only be from
            # `syn_keep` (never the physical device), and `ws_devices._manager` is empty.
            assert set(orchestrator.status(owner=user_id)["connections"]) == {syn_keep["device_id"]}
            post_withdraw = orchestrator.latest_data(owner=user_id)
            assert post_withdraw is None or post_withdraw.get("device_id") == syn_keep["device_id"]
            assert ws_devices._manager.latest_data(owner=user_id) is None
            assert ws_devices._manager.latest_data() is None
            assert ws_devices._manager.status(owner=user_id) == {"connections": {}}
            orchestrator.disconnect(syn_keep["device_id"], owner=user_id)
            assert orchestrator.latest_data(owner=user_id) is None
            assert orchestrator.latest_data() is None
        finally:
            api_devices._manager = old_api_mgr
            ws_devices._manager = old_ws_mgr
    finally:
        reset_rights_store()


def test_production_vps_profile_refuses_local_hardware_transports(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Hosted production profile refuses BrainFlow open across adapter, orchestrator, REST & WS."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    monkeypatch.setenv("FLUCTARA_LOCAL_HARDWARE_ENABLED", "false")
    assert local_hardware_transports_enabled() is False

    adapter = BrainFlowAdapter(_synthetic_multimodal_device())
    with pytest.raises(LocalHardwareRuntimeRequiredError):
        adapter.connect()

    orchestrator = DeviceOrchestrator(
        catalog={DeviceType.OPENBCI_CYTON: _synthetic_multimodal_device()}
    )
    with pytest.raises(LocalHardwareRuntimeRequiredError):
        orchestrator.connect(DeviceType.OPENBCI_CYTON, owner="vps-user")

    monkeypatch.delenv("FLUCTARA_LOCAL_HARDWARE_ENABLED", raising=False)
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    reset_rights_store()
    old_api_mgr = api_devices._manager
    old_ws_mgr = ws_devices._manager
    api_devices._manager = None
    ws_devices._manager = None
    try:
        app = create_app()
        client = TestClient(app)
        token = create_token("vps-alice", get_auth_secret())
        headers = {"Authorization": f"Bearer {token}"}
        client.post(
            "/api/v1/capabilities/devices",
            json=_known_descriptor("muse_2"),
            headers=headers,
        )
        client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-DEVICE", "granted": True},
            headers=headers,
        )

        # Enable production VPS profile: local hardware transports must fail closed on REST & WS.
        monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
        assert local_hardware_transports_enabled() is False

        rest_resp = client.post(
            "/api/v1/devices/connect",
            json={"device_type": "muse_2", "discovery_device_id": "device_alpha"},
            headers=headers,
        )
        assert rest_resp.status_code == 409
        assert rest_resp.json() == {"detail": LOCAL_HARDWARE_RUNTIME_REQUIRED}

        with client.websocket_connect(f"/ws/devices?token={token}") as ws:
            ws.send_json(
                {
                    "action": "connect",
                    "device_type": "muse_2",
                    "discovery_device_id": "device_alpha",
                }
            )
            reply = ws.receive_json()
            assert reply == {"type": "error", "msg": LOCAL_HARDWARE_RUNTIME_REQUIRED}
    finally:
        api_devices._manager = old_api_mgr
        ws_devices._manager = old_ws_mgr
        reset_rights_store()


def test_hardware_timestamp_anomaly_annotations_and_projection_edges() -> None:
    """Non-finite and regressed hardware timestamps record warnings without dropping samples."""
    adapter = BrainFlowAdapter(_synthetic_multimodal_device())
    adapter.connect()
    try:
        state = adapter._preset_streams[0]
        rows = max(state.layout.row_indices) + 3
        bad_nan = np.zeros((rows, 4), dtype=np.float64)
        bad_nan[state.layout.timestamp_channel, :] = [100.0, 100.01, 100.02, float("nan")]
        ext_nan, qual_nan = adapter._build_timestamp_extensions(state, bad_nan, 1_000_000)
        assert ext_nan == {}
        assert [q.code for q in qual_nan] == ["source_timestamp_invalid"]

        good = np.zeros((rows, 4), dtype=np.float64)
        good[state.layout.timestamp_channel, :] = [200.0, 200.004, 200.008, 200.012]
        ext_ok, qual_ok = adapter._build_timestamp_extensions(state, good, 2_000_000)
        assert qual_ok == []
        assert ext_ok["clock_drift_ns"] == 0

        regressed = np.zeros((rows, 4), dtype=np.float64)
        regressed[state.layout.timestamp_channel, :] = [199.0, 199.004, 199.008, 199.012]
        ext_reg, qual_reg = adapter._build_timestamp_extensions(state, regressed, 3_000_000)
        assert [q.code for q in qual_reg] == ["source_timestamp_non_monotonic"]
        assert ext_reg["clock_drift_ns"] < 0
    finally:
        adapter.disconnect()

    # Non-auxiliary custom channel stays untouched in signal_frame_to_device_data.
    custom = SignalFrameFactory(
        stream_id="custom:stream",
        source_id="custom:source",
        source_kind="custom.sensor",
        channels=[SignalChannel("aux.0", "custom.metric", "1")],
        sample_rate_hz=10,
        epoch_id="custom-epoch",
        simulated=True,
    ).build([[1.0, 2.0]], ticks=10, sequence=1)
    assert custom.source_timestamp_ns is None
    assert custom.clock_drift_ns is None
    projected = signal_frame_to_device_data(custom)
    assert "source_timestamp_ns" not in projected
    assert "clock_drift_ns" not in projected


def test_consent_check_runs_outside_lock_and_preset_short_frame_diagnostics(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Consent check does not hold orchestrator lock; preset errors and short frames are logged."""
    holder: dict[str, Any] = {}
    trigger = threading.Event()

    def _disconnecting_checker(owner: str) -> bool:
        if not trigger.is_set():
            return False
        # Calling status() and disconnect() on the orchestrator from inside the consent checker
        # acquires its non-reentrant threading.Lock: this would deadlock if the lock were held
        # across the consent query, and exercises the concurrent-disconnect drop path.
        orch: DeviceOrchestrator = holder["orch"]
        for did in list(orch.status(owner=owner)["connections"]):
            orch.disconnect(did, owner=owner)
        return True

    orchestrator = DeviceOrchestrator(
        catalog={DeviceType.OPENBCI_CYTON: _synthetic_multimodal_device()},
        biometric_consent_checker=_disconnecting_checker,
    )
    holder["orch"] = orchestrator
    conn = orchestrator.connect(DeviceType.OPENBCI_CYTON, owner="race-owner", poll_interval_s=0.25)
    imu_frame = SignalFrameFactory(
        stream_id="brainflow:openbci_cyton:imu",
        source_id="brainflow:openbci_cyton",
        source_kind="brainflow.multimodal",
        channels=[SignalChannel("accel.channel.17", "imu.acceleration", "g")],
        sample_rate_hz=250,
        epoch_id="race-epoch",
        simulated=False,
    ).build([[0.1, 0.2]], ticks=time.monotonic_ns(), sequence=1)
    # Concurrent disconnect inside the consent checker prevents caching stale data.
    trigger.set()
    orchestrator.ingest_frame(conn["device_id"], imu_frame, owner="race-owner")
    assert orchestrator.latest_data(owner="race-owner") is None
    assert orchestrator.status(owner="race-owner") == {"connections": {}}

    # Preset discovery and descriptor errors are logged with warnings rather than silenced.
    with caplog.at_level("WARNING", logger=brainflow_adapter.__name__):
        monkeypatch.setattr(
            BoardShim,
            "get_board_presets",
            staticmethod(lambda _bid: (_ for _ in ()).throw(RuntimeError("preset boom"))),
        )
        monkeypatch.setattr(
            BoardShim,
            "get_board_descr",
            staticmethod(lambda _bid, _p: (_ for _ in ()).throw(RuntimeError("descr boom"))),
        )
        assert describe_brainflow_presets(SYNTHETIC_BOARD) == []
    assert any("preset discovery failed" in rec.message.lower() for rec in caplog.records)
    assert any("descriptor lookup failed" in rec.message.lower() for rec in caplog.records)

    # Short board frames (fewer rows than the active preset layout) are counted and logged.
    monkeypatch.undo()
    adapter = BrainFlowAdapter(_synthetic_multimodal_device(), poll_interval_s=0.006)
    adapter.connect()
    try:
        assert adapter._board is not None
        monkeypatch.setattr(
            adapter._board,
            "get_board_data",
            lambda *_args, **_kwargs: np.zeros((1, 4), dtype=np.float64),
        )
        received: list[SignalFrame] = []
        with caplog.at_level("WARNING", logger=brainflow_adapter.__name__):
            adapter.start_stream(received.append)
            assert _eventually(lambda: adapter.short_frame_drops > 0)
            adapter.stop_stream()
        assert received == []
        assert any("short brainflow frame" in rec.message.lower() for rec in caplog.records)
    finally:
        adapter.disconnect()
