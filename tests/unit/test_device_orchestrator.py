# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Device Manager
"""Device orchestrator tests: catalogue truth, connections, owner scoping and data routing."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import ExitStack
from queue import Queue, ShutDown
from types import CodeType
from typing import Any, cast

import pytest
from brainflow.board_shim import BoardShim

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.errors import DeviceNotIntegratedError
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter
from fluctara.devices.neuro.lsl_adapter import LslAdapter
from fluctara.devices.neuro.synthetic import SyntheticHRConfig
from fluctara.devices.orchestrator import (
    DeviceOrchestrator,
)
from fluctara.evs.scorer import EVSScorer
from tests.unit._device_events import at_entry
from tests.unit._freeeeg32 import freeeeg32_port
from tests.unit._optional import must
from tests.unit.sensory_contracts import contract


def _connect_hr(mgr: DeviceOrchestrator, owner: str | None) -> str:
    """Keep a real connection but stop timer ticks before testing ordered frame delivery."""
    key: str = mgr.connect(DeviceType.SYNTHETIC_HR, owner=owner)["device_id"]
    generator = must(mgr._connections[key].synthetic)
    generator.stop()
    assert not generator.is_running
    return key


def _interval(mgr: DeviceOrchestrator, key: str, owner: str | None, ms: float) -> None:
    """Supply one known interval without racing the generator's next tick."""
    frame = SignalFrameFactory(
        stream_id=f"heart.{key}",
        source_id=key,
        source_kind="synthetic.hr",
        channels=[SignalChannel("rr", "heart.rr", "ms")],
        sample_rate_hz=1,
        epoch_id="heart-epoch",
        simulated=True,
    ).build([[ms]], ticks=0, sequence=1)
    mgr.ingest_frame(key, frame, owner=owner)


def test_list_catalog_returns_all() -> None:
    """The catalogue lists every device type as catalogue-only authority."""
    mgr = DeviceOrchestrator()
    catalog = mgr.list_catalog()
    types = {d["device_type"] for d in catalog}
    for dt in DeviceType:
        assert dt.value in types
    assert all(item["authority"] == "catalogue_only" for item in catalog)


def test_catalog_states_each_path_and_its_requirement() -> None:
    """The catalogue projects every transport path with its status and requirement."""
    entries = {entry["device_type"]: entry for entry in DeviceOrchestrator().list_catalog()}
    assert entries["polar_h10"]["integration"] == "adapter_implemented_unqualified"
    assert entries["polar_h10"]["server_connectable"] is False
    assert entries["oura_ring"]["integration"] == "adapter_implemented_unqualified"
    assert entries["oura_ring"]["server_connectable"] is False
    assert [path["transport"] for path in entries["polar_h10"]["paths"]] == [
        "web_bluetooth",
        "cloud_oauth",
    ]
    assert entries["openbci_cyton"]["integration"] == "adapter_implemented_unqualified"
    assert entries["synthetic_eeg"]["integration"] == "simulated_unqualified"
    assert all(path["requirement"] for entry in entries.values() for path in entry["paths"])
    assert not any(
        path["status"] == "hardware_qualified"
        for entry in entries.values()
        for path in entry["paths"]
    )


def test_a_device_without_paths_reports_not_integrated() -> None:
    """An entry that lists no path is never presented as connectable."""
    from dataclasses import replace

    info = replace(DEVICE_CATALOG[DeviceType.FOCUSCALM], paths=())
    assert info.integration is IntegrationStatus.NOT_INTEGRATED
    assert info.server_connectable is False


@pytest.mark.parametrize(
    "device_type",
    [
        info.device_type
        for info in DEVICE_CATALOG.values()
        if not info.server_connectable
        and info.device_type not in {DeviceType.SYNTHETIC_EEG, DeviceType.SYNTHETIC_HR}
    ],
)
def test_physical_devices_without_an_adapter_never_open_a_board(device_type: DeviceType) -> None:
    """A physical type without an implemented path fails closed, never streaming synthetic EEG."""
    mgr = DeviceOrchestrator()
    calls: list[CodeType] = []
    with (
        at_entry(calls.append, BrainFlowAdapter.__init__.__code__, LslAdapter.__init__.__code__),
        pytest.raises(DeviceNotIntegratedError, match="cannot be connected by this server"),
    ):
        mgr.connect(device_type, owner="alice", capability_device_id="device_alpha")
    assert calls == []
    assert mgr.status()["connections"] == {}


def test_brainflow_catalogue_entries_match_the_installed_board_descriptions() -> None:
    """Board ids, EEG rows and sample rates agree with the BrainFlow board registry."""
    board_shim = pytest.importorskip("brainflow.board_shim")
    from fluctara.devices.neuro.brainflow_adapter import describe_brainflow_presets

    expected = {
        DeviceType.OPENBCI_CYTON: "CYTON_BOARD",
        DeviceType.OPENBCI_CYTON_DAISY: "CYTON_DAISY_BOARD",
        DeviceType.OPENBCI_GANGLION: "GANGLION_BOARD",
        DeviceType.OPENBCI_GANGLION_NATIVE: "GANGLION_NATIVE_BOARD",
        DeviceType.NEUROPAWN_KNIGHT: "NEUROPAWN_KNIGHT_BOARD",
        DeviceType.NEUROPAWN_KNIGHT_IMU: "NEUROPAWN_KNIGHT_BOARD_IMU",
        DeviceType.MENTALAB_EXPLORE_4: "EXPLORE_4_CHAN_BOARD",
        DeviceType.MENTALAB_EXPLORE_8: "EXPLORE_8_CHAN_BOARD",
        DeviceType.MENTALAB_EXPLORE_PLUS_8: "EXPLORE_PLUS_8_CHAN_BOARD",
        DeviceType.MENTALAB_EXPLORE_PLUS_32: "EXPLORE_PLUS_32_CHAN_BOARD",
        DeviceType.MUSE_S_BLED: "MUSE_S_BLED_BOARD",
        DeviceType.MUSE_2_BLED: "MUSE_2_BLED_BOARD",
        DeviceType.MUSE_2016: "MUSE_2016_BOARD",
        DeviceType.MUSE_2016_BLED: "MUSE_2016_BLED_BOARD",
        DeviceType.GFORCE_PRO: "GFORCE_PRO_BOARD",
        DeviceType.GFORCE_DUAL: "GFORCE_DUAL_BOARD",
        DeviceType.ANT_NEURO_EE_410: "ANT_NEURO_EE_410_BOARD",
        DeviceType.ANT_NEURO_EE_411: "ANT_NEURO_EE_411_BOARD",
        DeviceType.ANT_NEURO_EE_430: "ANT_NEURO_EE_430_BOARD",
        DeviceType.ANT_NEURO_EE_211: "ANT_NEURO_EE_211_BOARD",
        DeviceType.ANT_NEURO_EE_212: "ANT_NEURO_EE_212_BOARD",
        DeviceType.ANT_NEURO_EE_213: "ANT_NEURO_EE_213_BOARD",
        DeviceType.ANT_NEURO_EE_214: "ANT_NEURO_EE_214_BOARD",
        DeviceType.ANT_NEURO_EE_215: "ANT_NEURO_EE_215_BOARD",
        DeviceType.ANT_NEURO_EE_221: "ANT_NEURO_EE_221_BOARD",
        DeviceType.ANT_NEURO_EE_222: "ANT_NEURO_EE_222_BOARD",
        DeviceType.ANT_NEURO_EE_223: "ANT_NEURO_EE_223_BOARD",
        DeviceType.ANT_NEURO_EE_224: "ANT_NEURO_EE_224_BOARD",
        DeviceType.ANT_NEURO_EE_225: "ANT_NEURO_EE_225_BOARD",
        DeviceType.ANT_NEURO_EE_511: "ANT_NEURO_EE_511_BOARD",
        DeviceType.PIEEG: "PIEEG_BOARD",
        DeviceType.SYNCHRONI_TRIO: "SYNCHRONI_TRIO_3_CHANNELS_BOARD",
        DeviceType.SYNCHRONI_OCTO: "SYNCHRONI_OCTO_8_CHANNELS_BOARD",
        DeviceType.OB5000MAX: "OB5000_8_CHANNELS_BOARD",
        # The Python enum still calls the Sync-Neo descriptor Pento.
        DeviceType.SYNCHRONI_NEO: "SYNCHRONI_PENTO_8_CHANNELS_BOARD",
        DeviceType.SYNCHRONI_UNO: "SYNCHRONI_UNO_1_CHANNELS_BOARD",
        DeviceType.OB3000: "OB3000_24_CHANNELS_BOARD",
        DeviceType.ENOPHONE: "ENOPHONE_BOARD",
        DeviceType.MUSE_2: "MUSE_2_BOARD",
        DeviceType.MUSE_S: "MUSE_S_BOARD",
        DeviceType.NEUROSITY_CROWN: "CROWN_BOARD",
        DeviceType.UNICORN_HYBRID_BLACK: "UNICORN_BOARD",
        DeviceType.BRAINBIT: "BRAINBIT_BOARD",
        DeviceType.FREEEEG32: "FREEEEG32_BOARD",
        DeviceType.FREEEEG128: "FREEEEG128_BOARD",
        DeviceType.IRONBCI_32: "IRONBCI_32_BOARD",
        DeviceType.CALLIBRI_EEG: "CALLIBRI_EEG_BOARD",
        DeviceType.CALLIBRI_EMG: "CALLIBRI_EMG_BOARD",
        DeviceType.CALLIBRI_ECG: "CALLIBRI_ECG_BOARD",
        DeviceType.BRAINBIT_BLED: "BRAINBIT_BLED_BOARD",
        DeviceType.EMOTIBIT: "EMOTIBIT_BOARD",
        DeviceType.SHIMMER3_GSR_PLUS: "SHIMMER3_BOARD",
    }
    # What the boards without catalogue EEG rows stream (Shimmer3: only its audited EDA).
    non_eeg_modalities = {
        DeviceType.EMOTIBIT: {"ppg", "eda", "temperature", "accel", "gyro"},
        DeviceType.CALLIBRI_EMG: {"emg"},
        DeviceType.CALLIBRI_ECG: {"ecg"},
        DeviceType.SHIMMER3_GSR_PLUS: {"eda"},
    }
    brainflow_types = {
        info.device_type
        for info in DEVICE_CATALOG.values()
        if any(path.transport is DeviceTransport.BRAINFLOW_LOCAL for path in info.paths)
    }
    assert brainflow_types == set(expected)
    for device_type, board_name in expected.items():
        info = DEVICE_CATALOG[device_type]
        board_id = board_shim.BoardIds[board_name].value
        assert info.board_id == board_id
        if info.server_connectable or info.brainflow_replayable:
            assert info.sample_rate == board_shim.BoardShim.get_sampling_rate(board_id)
            if info.eeg_channels:
                assert list(info.eeg_channels) == board_shim.BoardShim.get_eeg_channels(board_id)
            else:
                presets = describe_brainflow_presets(
                    board_id, fallback_rate_hz=float(info.sample_rate)
                )
                modalities = {m for p in presets for m in p.modalities}
                assert non_eeg_modalities[device_type].issubset(modalities)


def test_connect_disconnect_synthetic() -> None:
    """A synthetic EEG connects as simulated and disconnects."""
    mgr = DeviceOrchestrator()
    result = mgr.connect(DeviceType.SYNTHETIC_EEG)
    assert result["status"] == "connected"
    assert "device_id" in result
    assert result["qualification"] == "simulated_unqualified"
    assert result["capability_device_id"] is None

    mgr.disconnect(result["device_id"])
    assert result["device_id"] not in mgr.status()["connections"]


def test_disconnect_unknown_raises() -> None:
    """Disconnecting an unknown id raises KeyError."""
    mgr = DeviceOrchestrator()
    with pytest.raises(KeyError):
        mgr.disconnect("nonexistent_id")


def test_status_empty_then_populated() -> None:
    """Status is empty, then lists a connected device."""
    mgr = DeviceOrchestrator()
    assert mgr.status()["connections"] == {}

    result = mgr.connect(DeviceType.SYNTHETIC_EEG)
    status = mgr.status()
    assert result["device_id"] in status["connections"]
    mgr.disconnect(result["device_id"])


def _collect_eeg(mgr: DeviceOrchestrator) -> tuple[str, float, int]:
    """Count the first channel across every listener packet up to worker shutdown."""
    events: Queue[dict[str, Any]] = Queue()
    with ExitStack() as cleanup:
        mgr.add_listener(events, owner="alice")
        cleanup.callback(mgr.remove_listener, events)
        device_id = mgr.connect(DeviceType.SYNTHETIC_EEG, owner="alice")["device_id"]
        cleanup.callback(mgr.disconnect, device_id, owner="alice")
        first = events.get(timeout=120)

    assert first["device_id"] == device_id
    assert len(first["eeg_channels"]) > 1
    count = len(first["eeg_channels"][0])
    assert count > 0
    while not events.empty():
        count += len(events.get_nowait()["eeg_channels"][0])
    return device_id, first["sample_rate"], count


def test_data_routing_to_evs_engine() -> None:
    """The scorer receives exactly one channel of synthetic EEG."""
    mgr = DeviceOrchestrator()
    scorer = EVSScorer()
    mgr.set_evs_engine(scorer)
    _, _, count = _collect_eeg(mgr)
    assert scorer.samples_added == count


# --- Owner scoping (opt-in caller identity) -------------------------------


def test_disconnect_foreign_owner_raises_like_missing() -> None:
    """Another owner's disconnect raises like a missing id and removes nothing."""
    mgr = DeviceOrchestrator()
    alice = _connect_hr(mgr, "alice")
    with pytest.raises(KeyError):
        mgr.disconnect(alice, owner="mallory")
    # untouched — mallory's refused disconnect did not remove alice's device
    assert alice in mgr.status()["connections"]


def test_disconnect_owner_match_removes() -> None:
    """The owner's disconnect removes the device."""
    mgr = DeviceOrchestrator()
    alice = _connect_hr(mgr, "alice")
    mgr.disconnect(alice, owner="alice")
    assert alice not in mgr.status()["connections"]


def test_disconnect_none_owner_is_trusted() -> None:
    """The trusted in-process disconnect ignores the owner."""
    mgr = DeviceOrchestrator()
    alice = _connect_hr(mgr, "alice")
    # the trusted in-process path disconnects regardless of owner
    mgr.disconnect(alice)
    assert alice not in mgr.status()["connections"]


def test_status_scoped_by_owner() -> None:
    """Status lists only the given owner's devices, or all for a trusted caller."""
    mgr = DeviceOrchestrator()
    alice = _connect_hr(mgr, "alice")
    bob = _connect_hr(mgr, "bob")
    assert set(mgr.status(owner="alice")["connections"]) == {alice}
    assert set(mgr.status(owner="bob")["connections"]) == {bob}
    # trusted caller sees both
    assert set(mgr.status()["connections"]) == {alice, bob}


def test_latest_data_scoped_by_owner() -> None:
    """Latest data is kept per owner."""
    mgr = DeviceOrchestrator()
    alice = _connect_hr(mgr, "alice")
    bob = _connect_hr(mgr, "bob")
    _interval(mgr, alice, "alice", 800.0)
    _interval(mgr, bob, "bob", 900.0)
    assert must(mgr.latest_data(owner="alice"))["hr_rr_ms"] == 800.0
    assert must(mgr.latest_data(owner="bob"))["hr_rr_ms"] == 900.0
    # a caller with no device of their own sees nothing
    assert mgr.latest_data(owner="carol") is None
    # trusted caller sees the global most-recent blob
    assert must(mgr.latest_data())["hr_rr_ms"] == 900.0


def test_owner_of() -> None:
    """The owner of a device is reported, or None for an unknown id."""
    mgr = DeviceOrchestrator()
    alice = _connect_hr(mgr, "alice")
    assert mgr.owner_of(alice) == "alice"
    assert mgr.owner_of("nonexistent") is None


def test_on_device_data_unowned_skips_owner_map() -> None:
    """Data from an unowned device updates only the global sample."""
    mgr = DeviceOrchestrator()
    trusted = _connect_hr(mgr, None)
    _interval(mgr, trusted, None, 750.0)
    # global blob is updated; no per-owner entry accrues for an unowned device
    assert must(mgr.latest_data())["hr_rr_ms"] == 750.0
    assert mgr._owner_latest == {}


def test_on_device_data_unknown_device_ignored() -> None:
    """Data from an unknown device is ignored."""
    mgr = DeviceOrchestrator()
    mgr._on_device_data("ghost", {"hr_rr_ms": 1.0})
    assert mgr.latest_data() is None


# --- Hardware adapter + data-routing edge branches ------------------------


@pytest.fixture
def serial_connection() -> Iterator[tuple[DeviceOrchestrator, dict[str, Any], BoardShim]]:
    """Feed generated packets through the native FreeEEG32 driver and the public manager."""
    manager = DeviceOrchestrator()
    events: Queue[dict[str, Any]] = Queue()
    with freeeeg32_port() as port, ExitStack() as cleanup:
        manager.add_listener(events, owner="alice")
        cleanup.callback(manager.remove_listener, events)
        cleanup.callback(manager.disconnect_physical, "alice")
        result = manager.connect(
            DeviceType.FREEEEG32,
            serial_port=port.path,
            owner="alice",
            capability_device_id="device_alpha",
        )
        assert port.board.is_prepared()
        port.send([range(-16, 16)])
        event = events.get(timeout=120)
        assert event["device_id"] == result["device_id"]
        scale = 2.5 / 8 * 1e6 / (2**23 - 1)
        assert [row[0] for row in event["eeg_channels"]] == pytest.approx(
            [value * scale for value in range(-16, 16)]
        )
        assert must(manager.latest_data(owner="alice"))["device_id"] == result["device_id"]
        yield manager, result, port.board


@pytest.mark.parametrize("by_owner", [False, True], ids=["by-id", "by-owner"])
def test_connect_disconnect_hardware_adapter(
    by_owner: bool,
    serial_connection: tuple[DeviceOrchestrator, dict[str, Any], BoardShim],
) -> None:
    """A reached serial adapter stays unqualified and releases its session on disconnect."""
    mgr, result, board = serial_connection
    assert result["status"] == "connected"
    assert result["qualification"] == "adapter_implemented_unqualified"
    assert result["capability_device_id"] == "device_alpha"
    if by_owner:
        assert mgr.disconnect_physical("alice") == 1
    else:
        mgr.disconnect(result["device_id"], owner="alice")
    assert not board.is_prepared()
    assert mgr.latest_data(owner="alice") is None
    assert result["device_id"] not in mgr.status()["connections"]
    assert mgr.lost_devices(owner="alice") == []


def test_disconnect_physical_preserves_synthetic_and_clears_physical_sample(
    serial_connection: tuple[DeviceOrchestrator, dict[str, Any], BoardShim],
) -> None:
    """A physical disconnect preserves newer samples from the owner's generator."""
    mgr, physical, board = serial_connection
    events: Queue[dict[str, Any]] = Queue()
    with ExitStack() as cleanup:
        mgr.add_listener(events, owner="alice")
        cleanup.callback(mgr.remove_listener, events)
        config = SyntheticHRConfig(bpm=120, rr_variability_ms=0)
        key = mgr.connect(DeviceType.SYNTHETIC_HR, owner="alice", hr_config=config)["device_id"]
        cleanup.callback(mgr.disconnect, key, owner="alice")
        assert events.get(timeout=120)["device_id"] == key
        assert must(mgr.latest_data(owner="alice"))["device_id"] != physical["device_id"]

        assert mgr.disconnect_physical("alice") == 1
        assert not board.is_prepared()
        assert set(mgr.status(owner="alice")["connections"]) == {key}
        assert must(mgr.latest_data(owner="alice"))["device_id"] == key

        # Subscribe after disconnect so a queued tick cannot demonstrate continued delivery.
        beats: Queue[dict[str, Any]] = Queue()
        mgr.add_listener(beats, owner="alice")
        cleanup.callback(mgr.remove_listener, beats)
        deadline = time.monotonic() + 120
        while (remaining := deadline - time.monotonic()) > 0:
            event = beats.get(timeout=remaining)
            assert event["device_id"] == key
            if "hr_rr_ms" in event:
                assert event["hr_rr_ms"] == 500
                break
        else:
            pytest.fail("No heart interval after the serial disconnect")


def test_forget_biometrics_clears_the_owners_cached_frames_from_a_synthetic_stream() -> None:
    """Withdrawal clears the owner's latest frames even when no physical stream remains."""
    mgr = DeviceOrchestrator()
    alice = _connect_hr(mgr, "alice")
    bob = _connect_hr(mgr, "bob")
    _interval(mgr, bob, "bob", 900.0)
    _interval(mgr, alice, "alice", 800.0)

    assert must(mgr.latest_data())["device_id"] == alice
    assert must(mgr.latest_data(owner="alice"))["hr_rr_ms"] == 800.0
    assert "rr" in mgr.status()["connections"][alice]["recent_signals"]
    assert mgr.forget_biometrics("alice") == 1
    assert mgr.latest_data(owner="alice") is None
    assert mgr.latest_data() is None
    assert must(mgr.latest_data(owner="bob"))["hr_rr_ms"] == 900.0
    assert set(mgr.status()["connections"]) == {alice, bob}
    assert mgr.status()["connections"][alice]["recent_signals"] == {}
    # A second withdrawal finds nothing left to clear.
    assert mgr.forget_biometrics("alice") == 0


def test_a_loss_reported_after_a_deliberate_disconnect_records_nothing(
    serial_connection: tuple[DeviceOrchestrator, dict[str, Any], BoardShim],
) -> None:
    """A late loss must neither release the serial adapter twice nor record a failure."""
    mgr, result, board = serial_connection
    key = result["device_id"]
    releases: list[CodeType] = []
    disconnect = BrainFlowAdapter.disconnect.__code__
    with at_entry(releases.append, disconnect):
        mgr.disconnect(key, owner="alice")
        assert releases == [disconnect]
        assert not board.is_prepared()
        mgr._on_device_lost(key, "transport_error")
    assert releases == [disconnect]
    assert not board.is_prepared()
    assert mgr.latest_data(owner="alice") is None
    assert mgr.lost_devices() == []


def test_on_device_data_projects_canonical_frame_for_legacy_consumers() -> None:
    """A canonical frame is projected to the legacy channel fields."""
    mgr = DeviceOrchestrator()
    key = _connect_hr(mgr, "alice")
    coordinator = ClosedLoopCoordinator()
    coordinator.configure(evs=EVSScorer())
    mgr.set_coordinator(coordinator)
    frame = SignalFrameFactory(
        stream_id="replay.stream",
        source_id="replay.source",
        source_kind="replay.fixture",
        channels=[SignalChannel("eeg", "eeg.potential", "uV")],
        sample_rate_hz=256,
        epoch_id="replay-epoch",
        simulated=True,
        uncertainty_ns=0,
    ).build([[1.0, 2.0]], ticks=0, sequence=1)

    coordinator.start()
    try:
        mgr._on_device_data(key, frame)
        (receipt,) = coordinator.trust_receipts()
        (stream,) = coordinator.evs_streams()
    finally:
        coordinator.stop()

    latest = must(mgr.latest_data(owner="alice"))
    assert latest["frame"]["schema"] == "fluctara.frame.v1"
    assert latest["eeg_channels"] == [[1.0, 2.0]]
    assert latest["device_id"] == key
    assert receipt["source_kind"] == "replay.fixture"
    assert receipt["source_simulated"] is True
    assert receipt["admission"] == "admit"
    assert stream["stream"] == "stream:replay.stream"
    assert stream["samples_added"] == 2


def test_on_device_data_listener_full_then_inner_error_is_swallowed() -> None:
    """A consumer wins the eviction race without disrupting the next listener."""
    mgr = DeviceOrchestrator()
    key = _connect_hr(mgr, None)

    full: Queue[dict[str, Any]] = Queue(maxsize=1)
    full.put_nowait({"hr_rr_ms": 900.0})
    following: Queue[dict[str, Any]] = Queue()
    mgr.add_listener(full)
    mgr.add_listener(following)
    drained: list[dict[str, Any]] = []

    def consume(_code: CodeType) -> None:
        # Drain the full queue just before the producer tries to evict its oldest item.
        drained.append(full.get(block=False))

    with at_entry(consume, Queue.get_nowait.__code__):
        mgr._on_device_data(key, {"hr_rr_ms": 800.0})
    assert drained == [{"hr_rr_ms": 900.0}]
    assert full.empty()
    assert following.get_nowait()["hr_rr_ms"] == 800.0
    assert must(mgr.latest_data())["hr_rr_ms"] == 800.0
    assert mgr.listener_drops == 1


# ===================================================================
# 16. DeviceOrchestrator — additional coverage
# ===================================================================


class TestDeviceOrchestratorExtended:
    """Engine wiring, listeners and synthetic data routing."""

    def test_set_coordinator(self) -> None:
        """Only the replacement coordinator receives new EEG packets."""
        mgr = DeviceOrchestrator()
        previous, current = ClosedLoopCoordinator(), ClosedLoopCoordinator()
        with ExitStack() as cleanup:
            for coordinator in (previous, current):
                coordinator.configure(evs=EVSScorer())
                coordinator.start()
                cleanup.callback(coordinator.stop)
                mgr.set_coordinator(coordinator)
            _, _, count = _collect_eeg(mgr)
            assert previous.evs_streams() == []
            (stream,) = current.evs_streams()
            assert stream["samples_added"] == count

    def test_set_evs_engine(self) -> None:
        """Only the replacement scorer receives new EEG packets."""
        mgr = DeviceOrchestrator()
        previous, current = EVSScorer(), EVSScorer()
        mgr.set_evs_engine(previous)
        mgr.set_evs_engine(current)
        _, _, count = _collect_eeg(mgr)
        assert previous.samples_added == 0
        assert current.samples_added == count

    def test_add_remove_listener(
        self, serial_connection: tuple[DeviceOrchestrator, dict[str, Any], BoardShim]
    ) -> None:
        """Repeated registration delivers once and removal keeps the queued sample intact."""
        mgr, device, _ = serial_connection
        key = device["device_id"]
        frame = SignalFrame.model_validate(must(mgr.latest_data(owner="alice"))["frame"])
        frames: Queue[dict[str, Any]] = Queue(maxsize=10)
        try:
            mgr.add_listener(frames)
            mgr.add_listener(frames)
            delivered = mgr.ingest_frame(key, frame, owner="alice")
            mgr.remove_listener(frames)
            mgr.ingest_frame(key, frame, owner="alice")
            assert frames.get_nowait() == delivered
            assert frames.empty()
        finally:
            mgr.remove_listener(frames)

    @pytest.mark.parametrize("immediate", [False, True])
    def test_a_closed_queue_does_not_interrupt_other_listeners(
        self,
        serial_connection: tuple[DeviceOrchestrator, dict[str, Any], BoardShim],
        immediate: bool,
    ) -> None:
        """A closed consumer cannot stop the next queue receiving a real serial frame."""
        mgr, device, _ = serial_connection
        frame = SignalFrame.model_validate(must(mgr.latest_data(owner="alice"))["frame"])
        closed: Queue[Any] = Queue(maxsize=1)
        closed.put_nowait("earlier")
        closed.shutdown(immediate=immediate)
        active: Queue[dict[str, Any]] = Queue()
        with ExitStack() as cleanup:
            for queue in (closed, active):
                mgr.add_listener(queue, owner="alice")
                cleanup.callback(mgr.remove_listener, queue)
            delivered = mgr.ingest_frame(device["device_id"], frame, owner="alice")
            assert active.get_nowait() == delivered
            assert mgr.listener_drops == 1
        if not immediate:
            assert closed.get_nowait() == "earlier"
            closed.task_done()
        with pytest.raises(ShutDown):
            closed.get_nowait()

    def test_remove_listener_not_present(self) -> None:
        """Removing an absent listener does not raise."""
        from fluctara.devices.orchestrator import DeviceOrchestrator

        mgr = DeviceOrchestrator()
        q: Queue[Any] = Queue(maxsize=10)
        # Should not raise even if not present
        mgr.remove_listener(q)

    def test_latest_data_initially_none(self) -> None:
        """No data exists before any device sends it."""
        from fluctara.devices.orchestrator import DeviceOrchestrator

        mgr = DeviceOrchestrator()
        assert mgr.latest_data() is None

    def test_connect_unknown_device_raises(self) -> None:
        """An unknown device type raises ValueError."""
        from fluctara.devices.orchestrator import DeviceOrchestrator

        mgr = DeviceOrchestrator()
        # Create a fake DeviceType value that won't be in catalog
        with pytest.raises(ValueError, match="Unknown device type"):
            mgr.connect(cast("Any", "totally_fake_device"))

    def test_connect_synthetic_hr(self) -> None:
        """A synthetic heart-rate source connects."""
        from fluctara.devices.orchestrator import DeviceOrchestrator

        mgr = DeviceOrchestrator()
        result = mgr.connect(DeviceType.SYNTHETIC_HR)
        assert result["status"] == "connected"
        assert result["device_type"] == "synthetic_hr"
        mgr.disconnect(result["device_id"])

    def test_on_device_data_routes_to_listeners(self) -> None:
        """Device data reaches registered listeners."""
        from fluctara.devices.orchestrator import DeviceOrchestrator

        mgr = DeviceOrchestrator()
        result = mgr.connect(DeviceType.SYNTHETIC_EEG)
        q: Queue[Any] = Queue(maxsize=5)
        mgr.add_listener(q)

        time.sleep(0.3)
        mgr.disconnect(result["device_id"])
        mgr.remove_listener(q)

        assert not q.empty()

    def test_on_device_data_with_coordinator(self) -> None:
        """The coordinator scores the device stream at its advertised rate."""
        mgr = DeviceOrchestrator()
        coordinator = ClosedLoopCoordinator()
        coordinator.configure(evs=EVSScorer())
        mgr.set_coordinator(coordinator)
        coordinator.start()
        try:
            device_id, rate, count = _collect_eeg(mgr)
            (stream,) = coordinator.evs_streams()
            assert stream["stream"] == f"device:{device_id}"
            assert stream["role"] == "primary"
            assert stream["sample_rate"] == rate
            assert stream["samples_added"] == count
        finally:
            coordinator.stop()

    def test_on_device_data_unknown_id_returns_early(self) -> None:
        """Data for an unknown id changes nothing."""
        from fluctara.devices.orchestrator import DeviceOrchestrator

        mgr = DeviceOrchestrator()
        # Call _on_device_data with unknown device_id — should return early
        mgr._on_device_data("nonexistent", {"eeg_channels": [[1.0, 2.0]]})
        assert mgr.latest_data() is None

    def test_status_shows_connected_devices(self) -> None:
        """Status lists every connected device."""
        from fluctara.devices.orchestrator import DeviceOrchestrator

        mgr = DeviceOrchestrator()
        r1 = mgr.connect(DeviceType.SYNTHETIC_EEG)
        r2 = mgr.connect(DeviceType.SYNTHETIC_HR)

        status = mgr.status()
        assert r1["device_id"] in status["connections"]
        assert r2["device_id"] in status["connections"]

        conn_info = status["connections"][r1["device_id"]]
        assert conn_info["device_type"] == "synthetic_eeg"
        assert "samples_received" in conn_info
        assert "connected_at" in conn_info

        mgr.disconnect(r1["device_id"])
        mgr.disconnect(r2["device_id"])

    def test_listener_full_queue_drops_and_retries(self) -> None:
        """Eviction replaces the old item and completes the work it removed."""
        mgr = DeviceOrchestrator()
        full: Queue[Any] = Queue(maxsize=1)
        full.put_nowait("earlier")
        received: Queue[dict[str, Any]] = Queue()
        with ExitStack() as cleanup:
            for queue in (full, received):
                mgr.add_listener(queue)
                cleanup.callback(mgr.remove_listener, queue)
            device = mgr.connect(DeviceType.SYNTHETIC_EEG)["device_id"]
            cleanup.callback(mgr.disconnect, device)
            assert received.get(timeout=120)["device_id"] == device

        assert full.get_nowait()["device_id"] == device
        full.task_done()
        # Any unacknowledged eviction would allow this extra completion and block join.
        with pytest.raises(ValueError):
            full.task_done()
        full.join()
        assert mgr.listener_drops == 0

    def test_disconnect_synthetic_device(self) -> None:
        """A synthetic device disappears from status after disconnect."""
        from fluctara.devices.orchestrator import DeviceOrchestrator

        mgr = DeviceOrchestrator()
        result = mgr.connect(DeviceType.SYNTHETIC_EEG)
        did = result["device_id"]

        # Verify it's in connections
        assert did in mgr.status()["connections"]

        mgr.disconnect(did)
        assert did not in mgr.status()["connections"]

    def test_connect_real_device_fails_without_hardware(self) -> None:
        """Cyton without a port never opens a connection or needs attached hardware."""
        from fluctara.devices.neuro.brainflow_adapter import HAS_BRAINFLOW
        from fluctara.refusals import RequestRefusal

        mgr = DeviceOrchestrator()
        if HAS_BRAINFLOW:
            with pytest.raises(RequestRefusal, match="serial port"):
                mgr.connect(DeviceType.OPENBCI_CYTON)
        else:
            with pytest.raises(RuntimeError, match="brainflow not installed"):
                mgr.connect(DeviceType.OPENBCI_CYTON)

        assert mgr.status()["connections"] == {}


def test_connection_signal_counts_are_isolated_and_expire_per_modality() -> None:
    """Interleaved public inputs must not replace a different connection's reading."""
    manager = DeviceOrchestrator()
    slow = manager.connect(DeviceType.SYNTHETIC_HR, owner="alice")["device_id"]
    fast = manager.connect(DeviceType.SYNTHETIC_HR, owner="alice")["device_id"]
    other = manager.connect(DeviceType.SYNTHETIC_HR, owner="bob")["device_id"]
    try:
        factory = SignalFrameFactory(
            stream_id="slow.eeg",
            source_id="slow.source",
            source_kind="replay.fixture",
            channels=[SignalChannel("eeg", "eeg.potential", "uV")],
            sample_rate_hz=256,
            epoch_id="slow-epoch",
            simulated=True,
            uncertainty_ns=0,
        )
        eeg = factory.build([[0.0, 0.0]], ticks=1, sequence=1)
        wrist = SignalFrameFactory(
            stream_id="fast.wrist",
            source_id="fast.source",
            source_kind="replay.fixture",
            channels=[SignalChannel("eda", "eda.conductance", "uS")],
            sample_rate_hz=128,
            epoch_id="fast-epoch",
            simulated=True,
            uncertainty_ns=0,
        )
        reading = wrist.build([[0.0, 2.0]], ticks=1, sequence=1)
        manager.ingest_frame(slow, eeg, owner="alice")
        manager.ingest_frame(slow, reading, owner="alice")
        manager.ingest_frame(fast, reading, owner="alice")
        manager.ingest_frame(other, eeg, owner="bob")
        visible = manager.status(owner="alice")["connections"]
        assert set(visible) == {slow, fast}
        signals = visible[slow]["recent_signals"]
        schema = contract("device-signals")
        schema.validate(signals)
        schema.validate({})
        assert not schema.is_valid({"unknown": signals["eeg"]})
        for invalid in ({"samples": [1]}, {"remaining_ms": 0}, {"channels": 0}):
            assert not schema.is_valid({"eeg": {**signals["eeg"], **invalid}})
        assert signals["eda"]["channels"] == 1
        assert signals["eeg"]["channels"] == 1
        assert signals["eeg"]["simulated"] is True
        assert set(signals["eeg"]) == {"channels", "simulated", "remaining_ms"}
        assert 0 < signals["eeg"]["remaining_ms"] <= 4500
        assert "eeg" not in visible[fast]["recent_signals"]
        assert set(manager.status(owner="bob")["connections"]) == {other}
        signals["eda"]["channels"] = 99
        assert (
            manager.status(owner="alice")["connections"][slow]["recent_signals"]["eda"]["channels"]
            == 1
        )
        empty = wrist.build([[0.0, 0.0]], ticks=2, sequence=2)
        manager.ingest_frame(slow, empty, owner="alice")
        assert "eda" not in manager.status(owner="alice")["connections"][slow]["recent_signals"]
        manager.forget_biometrics("bob")
        assert "eeg" not in manager.status(owner="bob")["connections"][other]["recent_signals"]
        time.sleep(signals["eeg"]["remaining_ms"] / 1000 + 0.05)
        manager.ingest_frame(fast, wrist.build([[1.0]], ticks=3, sequence=3), owner="alice")
        after = manager.status(owner="alice")["connections"]
        assert "eeg" not in after[slow]["recent_signals"]
        assert after[fast]["recent_signals"]["eda"]["channels"] == 1
    finally:
        manager.disconnect(slow, owner="alice")
        manager.disconnect(fast, owner="alice")
        manager.disconnect(other, owner="bob")
    assert manager.status(owner="alice") == {"connections": {}}


def test_heart_rate_counts_only_emitted_intervals() -> None:
    """An empty 100 ms generator tick is not a new R–R measurement."""
    manager = DeviceOrchestrator()
    events: Queue[Any] = Queue(maxsize=128)
    manager.add_listener(events)
    config = SyntheticHRConfig(bpm=60, rr_variability_ms=0)
    key = manager.connect(DeviceType.SYNTHETIC_HR, owner="alice", hr_config=config)["device_id"]
    try:
        beats = 0
        previous = None
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            event = events.get(timeout=120)
            assert event["device_id"] == key
            if "hr_rr_ms" in event:
                assert event["hr_rr_ms"] == 1000
                beats += 1
            state = manager.status(owner="alice")["connections"][key]
            if manager.latest_data(owner="alice") != event:
                continue
            assert state["samples_received"] == beats
            if beats == 0:
                assert state["last_sample_time"] is None
                assert state["recent_signals"] == {}
                continue
            assert state["recent_signals"]["rr"]["simulated"] is True
            assert state["last_sample_time"] is not None
            if previous is not None and previous["samples_received"] == beats:
                assert state["last_sample_time"] == previous["last_sample_time"]
                if beats >= 2:
                    break
            previous = state
        else:
            pytest.fail("No idle tick followed the second generated interval")
    finally:
        manager.disconnect(key, owner="alice")
        manager.remove_listener(events)


def test_heart_rate_does_not_inflate_combined_eeg_batches() -> None:
    """The generated R–R interval shares a batch with a full EEG time series."""
    manager = DeviceOrchestrator()
    events: Queue[Any] = Queue(maxsize=128)
    manager.add_listener(events)
    config = SyntheticHRConfig(bpm=60, rr_variability_ms=0)
    key = manager.connect(DeviceType.SYNTHETIC_EEG, owner="alice", hr_config=config)["device_id"]
    try:
        samples = 0
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            event = events.get(timeout=120)
            samples += len(event["eeg_channels"][0])
            if "hr_rr_ms" not in event:
                continue
            state = manager.status(owner="alice")["connections"][key]
            if manager.latest_data(owner="alice") != event:
                continue
            assert state["samples_received"] == samples
            assert set(state["recent_signals"]) == {"eeg", "rr"}
            break
        else:
            pytest.fail("No combined EEG and R–R batch arrived")
    finally:
        manager.disconnect(key, owner="alice")
        manager.remove_listener(events)
