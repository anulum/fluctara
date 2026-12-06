# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainFlow ExG, impedance and battery descriptor tests
"""Real-BrainFlow tests for the ExG, impedance and battery rows a board declares.

Every case reads BrainFlow's own board descriptors, streams its synthetic board or replays a
recording through its playback board; nothing stands in for BrainFlow. A replayed recording
uses the real descriptor of the catalogued board it was recorded from (``master_board``).
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from queue import Empty, Queue
from typing import Any

import numpy as np
import pytest
from brainflow.board_shim import BoardIds, BoardShim
from brainflow.data_filter import DataFilter
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import biometric_choice_given, reset_rights_store
from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.config import local_hardware_transports_enabled
from fluctara.contracts.device_bench import (
    BenchTarget,
    CaptureAuthority,
    EvidenceTier,
    LifecycleKind,
    PayloadEncoding,
)
from fluctara.contracts.frames import QualitySeverity, SignalFrame, TimeRole
from fluctara.devices.bench.capture import CaptureRecorder, brainflow_chunk_sink
from fluctara.devices.bench.replay import replay_brainflow_capture
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceCategory,
    DeviceInfo,
    DevicePath,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.errors import DeviceHasNoStreamError, LocalHardwareRuntimeRequiredError
from fluctara.devices.frames import (
    SignalChannel,
    SignalFrameFactory,
    signal_frame_channels,
    signal_frame_to_device_data,
)
from fluctara.devices.neuro.brainflow_adapter import (
    UNIT_NOT_CITED,
    BrainFlowAdapter,
    BrainFlowPlayback,
    BrainFlowPresetLayout,
    describe_brainflow_presets,
)
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app

WAIT_S = 10.0
CAPTURE_FIXTURE = Path(__file__).parents[1] / "fixtures/device_session_capture_v1.json"
IMPEDANCE = "electrode.impedance"
BATTERY = "device.battery_charge"
EXG_MEASURES = ("eeg.potential", "emg.potential", "ecg.potential", "eog.potential")


@pytest.fixture(autouse=True)
def _quiet_brainflow_sessions() -> Iterator[None]:
    BoardShim.disable_board_logger()
    yield
    BoardShim.release_all_sessions()


def _eventually(condition: Callable[[], bool], timeout_s: float = WAIT_S) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def _layout(board: BoardIds, preset: int) -> BrainFlowPresetLayout:
    """Return the adapter's layout of one BrainFlow preset, resolved from BrainFlow itself."""
    return next(
        layout for layout in describe_brainflow_presets(board.value) if layout.preset == preset
    )


def _rows(layout: BrainFlowPresetLayout, measure_id: str) -> tuple[int, ...]:
    return tuple(
        row
        for row, channel in zip(layout.row_indices, layout.channels, strict=True)
        if channel.measure_id == measure_id
    )


def _units(layout: BrainFlowPresetLayout, measure_id: str) -> set[str]:
    return {channel.unit_ucum for channel in layout.channels if channel.measure_id == measure_id}


def _local_board(board: BoardIds, name: str) -> DeviceInfo:
    """A catalogue entry with a local BrainFlow path for a board the catalogue does not list."""
    return DeviceInfo(
        device_type=DeviceType.OPENBCI_CYTON,
        category=DeviceCategory.EEG,
        board_id=board.value,
        eeg_channels=tuple(BoardShim.get_eeg_channels(board.value)),
        sample_rate=BoardShim.get_sampling_rate(board.value),
        display_name=name,
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Replayed BrainFlow recording for descriptor verification.",
            ),
        ),
    )


def _recording(
    path: Path,
    board: BoardIds,
    preset: int,
    seconds: float,
    fill: Callable[[np.ndarray, dict[str, Any]], None],
) -> Path:
    """Write one preset of a recording in the row layout BrainFlow declares for ``board``."""
    descr = BoardShim.get_board_descr(board.value, preset)
    samples = max(2, int(seconds * descr["sampling_rate"]))
    data = np.zeros((descr["num_rows"], samples))
    data[descr["timestamp_channel"]] = time.time() + np.arange(samples) / descr["sampling_rate"]
    fill(data, descr)
    DataFilter.write_file(data, str(path), "w")
    return path


def _replay(
    info: DeviceInfo, playback: BrainFlowPlayback, until: Callable[[], bool]
) -> tuple[str, ...]:
    """Replay a recording through the real adapter until ``until`` holds.

    Returns the stream identifiers the replay declared.
    """
    adapter = BrainFlowAdapter(info, playback=playback)
    adapter.connect()
    try:
        assert adapter.is_playback
        stream_ids = adapter.stream_ids
        adapter.start_stream(_FRAMES.append)
        assert _eventually(until), "the replay delivered too little"
    finally:
        adapter.disconnect()
    return stream_ids


_FRAMES: list[SignalFrame] = []


@pytest.fixture(autouse=True)
def _fresh_frames() -> Iterator[None]:
    _FRAMES.clear()
    yield
    _FRAMES.clear()


def _samples_of(measure_id: str) -> int:
    return sum(
        frame.sample_count
        for frame in list(_FRAMES)
        if any(channel.measure_id == measure_id for channel in frame.channels)
    )


def _assert_not_reported_marks_exactly_the_zeros(measure_id: str) -> list[float]:
    """Every channel of ``measure_id`` holding a 0 is marked ``not_reported``; no other is.

    Returns every value the replay delivered on those channels.
    """
    seen: list[float] = []
    for frame in list(_FRAMES):
        values = signal_frame_channels(frame)
        marked = {note.channel_index: note for note in frame.quality if note.code == "not_reported"}
        for index, channel in enumerate(frame.channels):
            if channel.measure_id != measure_id:
                assert index not in marked
                continue
            channel_values = [float(value) for value in values[index]]
            seen.extend(channel_values)
            zeros = sum(1 for value in channel_values if value == 0.0)
            if zeros:
                note = marked[index]
                assert note.severity is QualitySeverity.WARNING
                assert note.detail is not None
                assert note.detail.startswith(f"{zeros} of {frame.sample_count} samples")
            else:
                assert index not in marked
    return seen


# --- ExG rows: first key wins ------------------------------------------------------------


@pytest.mark.parametrize("board", [BoardIds.CYTON_BOARD, BoardIds.SYNTHETIC_BOARD])
def test_a_row_every_exg_key_lists_is_eeg(board: BoardIds) -> None:
    """Rows BrainFlow lists under EEG, EMG, ECG and EOG at once are read as EEG."""
    descr = BoardShim.get_board_descr(board.value, 0)
    eeg_rows = tuple(descr["eeg_channels"])
    for key in ("emg_channels", "ecg_channels", "eog_channels"):
        assert set(eeg_rows) <= set(descr[key]), "premise: every EEG row is a shared ExG row"

    layout = _layout(board, 0)

    assert _rows(layout, "eeg.potential") == eeg_rows
    assert _units(layout, "eeg.potential") == {"uV"}
    assert not {"emg", "ecg", "eog"} & set(layout.modalities)


def test_a_row_only_one_exg_key_lists_keeps_that_modality() -> None:
    """Galea's EMG and EOG rows and Callibri's ECG rows stream as themselves, in microvolts."""
    galea_descr = BoardShim.get_board_descr(BoardIds.GALEA_BOARD.value, 0)
    callibri_descr = BoardShim.get_board_descr(BoardIds.CALLIBRI_ECG_BOARD.value, 0)

    galea = _layout(BoardIds.GALEA_BOARD, 0)
    callibri = _layout(BoardIds.CALLIBRI_ECG_BOARD, 0)

    assert _rows(galea, "eeg.potential") == tuple(galea_descr["eeg_channels"])
    assert _rows(galea, "emg.potential") == tuple(galea_descr["emg_channels"])
    assert _rows(galea, "eog.potential") == tuple(galea_descr["eog_channels"])
    assert _rows(callibri, "ecg.potential") == tuple(callibri_descr["ecg_channels"])
    assert {"eeg", "emg", "eog"} <= set(galea.modalities)
    assert "ecg" in callibri.modalities
    assert _units(galea, "emg.potential") == {"uV"}
    assert _units(galea, "eog.potential") == {"uV"}
    assert _units(callibri, "ecg.potential") == {"uV"}


# --- Impedance and battery: a cited unit or a refusal -------------------------------------


@pytest.mark.parametrize(
    "board",
    [BoardIds.GANGLION_BOARD, BoardIds.GANGLION_WIFI_BOARD, BoardIds.GANGLION_NATIVE_BOARD],
)
def test_ganglion_impedance_rows_stream_in_kilohm(board: BoardIds) -> None:
    """The Ganglion firmware reports each electrode's impedance in whole kilohms."""
    descr = BoardShim.get_board_descr(board.value, 0)

    layout = _layout(board, 0)

    assert _rows(layout, IMPEDANCE) == tuple(descr["resistance_channels"])
    assert _units(layout, IMPEDANCE) == {"kOhm"}
    assert "impedance" in layout.modalities
    assert layout.refused == ()


@pytest.mark.parametrize(
    "board", [BoardIds.MUSE_S_ATHENA_BOARD, BoardIds.EMOTIBIT_BOARD], ids=["athena", "emotibit"]
)
def test_battery_rows_stream_in_percent_where_the_driver_says_so(board: BoardIds) -> None:
    """Muse S Athena and EmotiBit report the battery charge in percent (ancillary preset)."""
    descr = BoardShim.get_board_descr(board.value, 2)

    layout = _layout(board, 2)

    assert _rows(layout, BATTERY) == (descr["battery_channel"],)
    assert _units(layout, BATTERY) == {"%"}
    assert "battery" in layout.modalities


def test_impedance_and_battery_rows_without_a_cited_unit_are_refused() -> None:
    """The synthetic board's impedance and battery rows have no unit, so they never stream.

    ANT Neuro EE-410 streams its EMG rows. BrainFlow lists rows 1-10 as impedance too; rows
    1-8 are already EMG (first key wins) and rows 9-10 have no cited unit, so they are refused.
    """
    synthetic = BoardShim.get_board_descr(BoardIds.SYNTHETIC_BOARD.value, 0)
    ant = BoardShim.get_board_descr(BoardIds.ANT_NEURO_EE_410_BOARD.value, 0)
    unsourced = set(synthetic["resistance_channels"]) | {synthetic["battery_channel"]}

    layout = _layout(BoardIds.SYNTHETIC_BOARD, 0)
    ant_layout = _layout(BoardIds.ANT_NEURO_EE_410_BOARD, 0)

    assert not unsourced & set(layout.row_indices)
    assert [(r.descriptor_key, r.rows, r.reason) for r in layout.refused] == [
        ("resistance_channels", tuple(synthetic["resistance_channels"]), UNIT_NOT_CITED),
        ("battery_channel", (synthetic["battery_channel"],), UNIT_NOT_CITED),
    ]
    assert UNIT_NOT_CITED == "unit_not_cited"
    assert _rows(ant_layout, "emg.potential") == tuple(ant["emg_channels"])
    emg_rows = set(ant["emg_channels"])
    assert [(r.descriptor_key, r.rows) for r in ant_layout.refused] == [
        ("resistance_channels", tuple(r for r in ant["resistance_channels"] if r not in emg_rows))
    ]


def test_the_synthetic_stream_carries_no_refused_row() -> None:
    """A live synthetic session lists its refusals and streams none of the refused rows."""
    adapter = BrainFlowAdapter(_local_board(BoardIds.SYNTHETIC_BOARD, "Synthetic board"))
    adapter.connect()
    try:
        refused_keys = {(r.preset, r.descriptor_key) for r in adapter.refused_rows}
        assert {(0, "resistance_channels"), (0, "battery_channel")} <= refused_keys
        adapter.start_stream(_FRAMES.append)
        assert _eventually(lambda: _samples_of("eeg.potential") >= 50)
    finally:
        adapter.disconnect()
    streamed = {channel.measure_id for frame in _FRAMES for channel in frame.channels}
    assert not {IMPEDANCE, BATTERY} & streamed


def test_a_board_with_no_streamable_row_is_refused_before_it_opens() -> None:
    """A board whose descriptor maps no row is refused at connect, never opened empty."""
    info = DeviceInfo(
        device_type=DeviceType.OPENBCI_CYTON,
        category=DeviceCategory.EEG,
        board_id=BoardIds.PLAYBACK_FILE_BOARD.value,
        eeg_channels=(),
        sample_rate=250,
        display_name="A board without a streamable row",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "A descriptor that declares no row the adapter can stream.",
            ),
        ),
    )
    adapter = BrainFlowAdapter(info)

    with pytest.raises(DeviceHasNoStreamError, match="no row"):
        adapter.connect()
    assert not adapter.is_connected


# --- "Not reported" values, replayed through the real adapter ------------------------------


def test_a_ganglion_impedance_of_zero_is_marked_not_reported(tmp_path: Path) -> None:
    """Ganglion writes 0 until an impedance check measures a channel; 0 is never contact."""

    def fill(data: np.ndarray, descr: dict[str, Any]) -> None:
        for row in descr["eeg_channels"]:
            data[row] = 20.0 * np.sin(np.arange(data.shape[1]) / 10.0)
        # The first electrode is measured halfway through; the others never are.
        data[descr["resistance_channels"][0], data.shape[1] // 2 :] = 12.0

    recording = _recording(tmp_path / "ganglion.csv", BoardIds.GANGLION_BOARD, 0, 2.0, fill)
    total = BoardShim.get_sampling_rate(BoardIds.GANGLION_BOARD.value) * 2

    _replay(
        DEVICE_CATALOG[DeviceType.OPENBCI_GANGLION],
        BrainFlowPlayback({0: recording}),
        until=lambda: _samples_of(IMPEDANCE) >= total,
    )

    seen = _assert_not_reported_marks_exactly_the_zeros(IMPEDANCE)
    assert {0.0, 12.0} <= set(seen), "the replay carries both unmeasured and measured values"
    assert any(
        not any(note.code == "not_reported" and note.channel_index == index for note in f.quality)
        for f in _FRAMES
        for index, channel in enumerate(f.channels)
        if channel.measure_id == IMPEDANCE
    ), "a measured channel stays unmarked"


def _not_reported_marks(frame: SignalFrame) -> list[tuple[int | None, str | None]]:
    return [
        (note.channel_index, note.detail) for note in frame.quality if note.code == "not_reported"
    ]


def test_bench_recorded_frames_and_their_replay_carry_not_reported(tmp_path: Path) -> None:
    """The bench recorder digests marked frames, and replaying its capture rebuilds the marks.

    The adapter is wired as ``record_brainflow_session`` wires it: the recorder takes every
    frame, and the ``on_chunk`` sink records every BrainFlow block as a capture packet. It
    streams a Ganglion recording whose impedance rows hold the driver's 0 until the first
    electrode is measured.
    """

    def fill(data: np.ndarray, descr: dict[str, Any]) -> None:
        for row in descr["eeg_channels"]:
            data[row] = 20.0 * np.sin(np.arange(data.shape[1]) / 10.0)
        data[descr["resistance_channels"][0], data.shape[1] // 2 :] = 12.0

    board = BoardIds.GANGLION_BOARD
    recording = _recording(tmp_path / "ganglion.csv", board, 0, 2.0, fill)
    total = BoardShim.get_sampling_rate(board.value) * 2
    info = DEVICE_CATALOG[DeviceType.OPENBCI_GANGLION]
    counter_row = BoardShim.get_board_descr(board.value, 0)["package_num_channel"]
    recorder = CaptureRecorder(
        payload_encoding=PayloadEncoding.BRAINFLOW_ROWS_F64LE, start_ns=time.monotonic_ns()
    )

    def record(frame: SignalFrame) -> None:
        _FRAMES.append(frame)
        recorder.add_frame(frame)

    adapter = BrainFlowAdapter(info, playback=BrainFlowPlayback({0: recording}))
    adapter.connect()
    recorder.add_lifecycle(LifecycleKind.CONNECTED, arrival_ns=time.monotonic_ns())
    try:
        adapter.start_stream(
            record, on_chunk=brainflow_chunk_sink(recorder, counter_row=counter_row)
        )
        assert _eventually(lambda: _samples_of(IMPEDANCE) >= total)
    finally:
        adapter.disconnect()
        recorder.add_lifecycle(LifecycleKind.DISCONNECTED, arrival_ns=time.monotonic_ns())
    fixture = json.loads(CAPTURE_FIXTURE.read_text(encoding="utf-8"))
    capture = recorder.seal(
        capture_id="bench-not-reported",
        target=BenchTarget.model_validate(
            {**fixture["target"], "device_type": DeviceType.OPENBCI_GANGLION.value}
        ),
        tier=EvidenceTier(fixture["tier"]),
        authority=CaptureAuthority.SYNTHETIC_FIXTURE,
        procedure_id=fixture["procedure_id"],
        procedure_version=fixture["procedure_version"],
        started_at_utc_us=time.time_ns() // 1_000,
    )

    seen = _assert_not_reported_marks_exactly_the_zeros(IMPEDANCE)
    assert {0.0, 12.0} <= set(seen)
    replayed = replay_brainflow_capture(capture, info).frames
    assert len(replayed) == len(_FRAMES)
    assert [_not_reported_marks(frame) for frame in replayed] == [
        _not_reported_marks(frame) for frame in _FRAMES
    ]
    assert any(_not_reported_marks(frame) for frame in replayed)


@pytest.mark.parametrize(
    ("info", "board"),
    [
        (_local_board(BoardIds.MUSE_S_ATHENA_BOARD, "Muse S Athena"), BoardIds.MUSE_S_ATHENA_BOARD),
        (DEVICE_CATALOG[DeviceType.EMOTIBIT], BoardIds.EMOTIBIT_BOARD),
    ],
    ids=["athena", "emotibit"],
)
def test_a_battery_of_zero_before_the_first_report_is_marked_not_reported(
    tmp_path: Path, info: DeviceInfo, board: BoardIds
) -> None:
    """The driver holds the battery at 0 until the device first reports it."""

    def battery(data: np.ndarray, descr: dict[str, Any]) -> None:
        data[descr["battery_channel"], data.shape[1] // 2 :] = 87.5

    default = _recording(tmp_path / "default.csv", board, 0, 2.0, lambda data, descr: None)
    ancillary = _recording(tmp_path / "ancillary.csv", board, 2, 2.0, battery)
    total = int(BoardShim.get_board_descr(board.value, 2)["sampling_rate"] * 2)

    stream_ids = _replay(
        info,
        BrainFlowPlayback({0: default, 2: ancillary}),
        until=lambda: _samples_of(BATTERY) >= total,
    )

    seen = _assert_not_reported_marks_exactly_the_zeros(BATTERY)
    assert {0.0, 87.5} <= set(seen)
    # A replay declares only the presets it has recordings for: no auxiliary stream here.
    assert len(stream_ids) == 2
    assert not any(stream_id.endswith(":auxiliary") for stream_id in stream_ids)


# --- An unmeasured row never holds the measured channels of its frame ----------------------


def _closed_loop_receipts(info: DeviceInfo, playback: BrainFlowPlayback, frames: int) -> Any:
    """Stream a replay into a running closed loop with its real engines; return the coordinator."""
    orchestrator = DeviceOrchestrator(catalog={info.device_type: info})
    coordinator = ClosedLoopCoordinator()
    coordinator.configure(loop_engine=ClosedLoopController(), bio=BiometricsAnalyzer())
    orchestrator.set_coordinator(coordinator)
    coordinator.start()
    conn = orchestrator.connect(info.device_type, brainflow_playback=playback)
    try:
        assert _eventually(lambda: len(coordinator.trust_receipts(500)) >= frames)
    finally:
        orchestrator.disconnect(conn["device_id"])
        coordinator.stop()
    return coordinator


def _assert_every_frame_admitted(coordinator: Any) -> None:
    receipts = coordinator.trust_receipts(500)
    assert {(r["admission"], r["state"]) for r in receipts} == {("admit", "contiguous")}
    assert coordinator.status()["control_admission_off"] is False


def test_ganglion_eeg_still_reaches_the_closed_loop_while_impedance_is_unmeasured(
    tmp_path: Path,
) -> None:
    """Outside an impedance check every impedance row is 0; the EEG beside it stays admitted."""

    def fill(data: np.ndarray, descr: dict[str, Any]) -> None:
        for row in descr["eeg_channels"]:
            data[row] = 20.0 * np.sin(2 * np.pi * 6.0 * np.arange(data.shape[1]) / 200.0)

    recording = _recording(tmp_path / "ganglion.csv", BoardIds.GANGLION_BOARD, 0, 3.0, fill)

    coordinator = _closed_loop_receipts(
        DEVICE_CATALOG[DeviceType.OPENBCI_GANGLION], BrainFlowPlayback({0: recording}), 20
    )

    _assert_every_frame_admitted(coordinator)


def test_emotibit_eda_still_reaches_the_closed_loop_before_its_battery_reports(
    tmp_path: Path,
) -> None:
    """EDA and temperature share the ancillary preset with the battery row that is still 0."""

    def ancillary(data: np.ndarray, descr: dict[str, Any]) -> None:
        data[descr["eda_channels"][0]] = 2.0 + 0.1 * np.sin(np.arange(data.shape[1]) / 5.0)
        data[descr["temperature_channels"][0]] = 33.5

    board = BoardIds.EMOTIBIT_BOARD
    default = _recording(tmp_path / "default.csv", board, 0, 3.0, lambda data, descr: None)
    battery_unreported = _recording(tmp_path / "ancillary.csv", board, 2, 3.0, ancillary)

    coordinator = _closed_loop_receipts(
        DEVICE_CATALOG[DeviceType.EMOTIBIT],
        BrainFlowPlayback({0: default, 2: battery_unreported}),
        20,
    )

    _assert_every_frame_admitted(coordinator)


# --- A replay is simulated on every path ---------------------------------------------------


def test_a_replayed_recording_is_simulated_on_every_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A replay needs the biometric choice and is never counted as live device data."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    user_id = "playback-user"

    def fill(data: np.ndarray, descr: dict[str, Any]) -> None:
        for row in descr["eeg_channels"]:
            data[row] = 20.0 * np.sin(np.arange(data.shape[1]) / 10.0)

    recording = _recording(tmp_path / "ganglion.csv", BoardIds.GANGLION_BOARD, 0, 6.0, fill)
    playback = BrainFlowPlayback({0: recording})
    try:
        orchestrator = DeviceOrchestrator(
            catalog={DeviceType.OPENBCI_GANGLION: DEVICE_CATALOG[DeviceType.OPENBCI_GANGLION]},
            biometric_consent_checker=biometric_choice_given,
        )
        coordinator = ClosedLoopCoordinator()
        orchestrator.set_coordinator(coordinator)
        listener: Queue[dict[str, Any]] = Queue(maxsize=256)
        orchestrator.add_listener(listener)

        refused = orchestrator.connect(
            DeviceType.OPENBCI_GANGLION, owner=user_id, brainflow_playback=playback
        )
        assert _eventually(lambda: orchestrator.biometric_refusals > 0)
        assert orchestrator.latest_data(owner=user_id) is None
        assert listener.empty()
        orchestrator.disconnect(refused["device_id"], owner=user_id)

        client = TestClient(create_app())
        token = create_token(user_id, get_auth_secret())
        granted = client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "PUR-BIOMETRIC", "granted": True},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert granted.status_code == 200, granted.text

        conn = orchestrator.connect(
            DeviceType.OPENBCI_GANGLION, owner=user_id, brainflow_playback=playback
        )
        device_id = conn["device_id"]
        try:
            assert conn["qualification"] == IntegrationStatus.SIMULATED.value
            status = orchestrator.status(owner=user_id)["connections"][device_id]
            assert status["simulated"] is True

            delivered: list[dict[str, Any]] = []
            deadline = time.monotonic() + WAIT_S
            while len(delivered) < 4 and time.monotonic() < deadline:
                try:
                    delivered.append(listener.get(timeout=0.1))
                except Empty:
                    continue
            assert len(delivered) >= 4
            latest = orchestrator.latest_data(owner=user_id)
            assert latest is not None
            receipts = coordinator.trust_receipts(50)
            assert receipts
        finally:
            orchestrator.disconnect(device_id, owner=user_id)

        for projected in [*delivered, latest]:
            frame = SignalFrame.model_validate(projected["frame"])
            assert frame.source.simulated is True
            assert frame.time.role is TimeRole.SYNTHETIC_SIMULATION
            assert frame.source.source_kind.startswith("brainflow.playback.")
        for receipt in receipts:
            assert receipt["source_simulated"] is True
            assert receipt["source_kind"].startswith("brainflow.playback.")
    finally:
        reset_rights_store()


def test_a_replay_is_refused_on_the_hosted_production_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Playback opens BrainFlow, so the hosted production service refuses it like hardware."""
    recording = _recording(
        tmp_path / "ganglion.csv", BoardIds.GANGLION_BOARD, 0, 1.0, lambda d, x: None
    )
    playback = BrainFlowPlayback({0: recording})
    monkeypatch.setenv("FLUCTARA_LOCAL_HARDWARE_ENABLED", "false")
    assert not local_hardware_transports_enabled(), "premise: the hosted production profile"
    orchestrator = DeviceOrchestrator(
        catalog={DeviceType.OPENBCI_GANGLION: DEVICE_CATALOG[DeviceType.OPENBCI_GANGLION]}
    )
    with pytest.raises(LocalHardwareRuntimeRequiredError):
        orchestrator.connect(DeviceType.OPENBCI_GANGLION, brainflow_playback=playback)
    with pytest.raises(LocalHardwareRuntimeRequiredError):
        BrainFlowAdapter(DEVICE_CATALOG[DeviceType.OPENBCI_GANGLION], playback=playback).connect()


def test_a_replay_needs_a_catalogued_brainflow_path(tmp_path: Path) -> None:
    """A device without a BrainFlow path cannot replay a recording; it is refused, not ignored."""
    recording = _recording(
        tmp_path / "ganglion.csv", BoardIds.GANGLION_BOARD, 0, 1.0, lambda d, x: None
    )
    orchestrator = DeviceOrchestrator(
        catalog={DeviceType.SYNTHETIC_EEG: DEVICE_CATALOG[DeviceType.SYNTHETIC_EEG]}
    )
    with pytest.raises(ValueError, match="no BrainFlow path"):
        orchestrator.connect(
            DeviceType.SYNTHETIC_EEG, brainflow_playback=BrainFlowPlayback({0: recording})
        )
    assert orchestrator.status() == {"connections": {}}


def test_a_playback_needs_a_default_preset_recording_and_known_presets(tmp_path: Path) -> None:
    """BrainFlow replays the default preset from ``file``; presets are 0, 1 and 2 only."""
    recording = tmp_path / "default.csv"
    with pytest.raises(ValueError, match="default preset"):
        BrainFlowPlayback({2: recording})
    with pytest.raises(ValueError, match="preset"):
        BrainFlowPlayback({0: recording, 3: recording})


# --- Projection: only EEG rows reach EEG consumers -----------------------------------------


def test_exg_impedance_and_battery_rows_project_to_their_own_keys() -> None:
    """EMG, ECG and EOG rows never reach ``eeg_channels``; each modality keeps its own key."""
    factory = SignalFrameFactory(
        stream_id="brainflow:projection",
        source_id="brainflow:projection",
        source_kind="brainflow.multimodal",
        channels=[
            *(
                SignalChannel(f"exg.channel.{i}", measure, "uV")
                for i, measure in enumerate(EXG_MEASURES)
            ),
            SignalChannel("impedance.channel.8", IMPEDANCE, "kOhm"),
            SignalChannel("battery.channel.9", BATTERY, "%"),
        ],
        sample_rate_hz=250,
        epoch_id="projection-epoch",
        simulated=False,
    )
    frame = factory.build(
        [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0], [7.0, 8.0], [12.0, 12.0], [87.5, 87.5]],
        ticks=time.monotonic_ns(),
        sequence=1,
    )

    projected = signal_frame_to_device_data(frame)

    assert projected["eeg_channels"] == [[1.0, 2.0]]
    assert projected["emg_channels"] == [[3.0, 4.0]]
    assert projected["ecg_channels"] == [[5.0, 6.0]]
    assert projected["eog_channels"] == [[7.0, 8.0]]
    assert projected["impedance_channels"] == [[12.0, 12.0]]
    assert projected["battery_channels"] == [[87.5, 87.5]]


SAMPLE_RATE_HZ = 256
PACKET_SAMPLES = 25


def _focus_rule_fires(measure_id: str) -> bool:
    """Feed twelve 25-sample theta packets on one ``measure_id`` row to a running loop."""
    samples = [
        20.0 * math.sin(2 * math.pi * 6.0 * n / SAMPLE_RATE_HZ) for n in range(12 * PACKET_SAMPLES)
    ]
    factory = SignalFrameFactory(
        stream_id=f"brainflow:band-power:{measure_id}",
        source_id="brainflow:band-power",
        source_kind="brainflow.multimodal",
        channels=[SignalChannel("exg.channel.1", measure_id, "uV")],
        sample_rate_hz=SAMPLE_RATE_HZ,
        epoch_id=f"band-power-{measure_id}",
        simulated=False,
    )
    coordinator = ClosedLoopCoordinator()
    # The engines /ws/closedloop attaches to every account's loop (fluctara.ws.closedloop).
    coordinator.configure(loop_engine=ClosedLoopController(), bio=BiometricsAnalyzer())
    coordinator.start()
    fired = False
    try:
        for sequence, start in enumerate(range(0, len(samples), PACKET_SAMPLES), start=1):
            frame = factory.build(
                [samples[start : start + PACKET_SAMPLES]],
                ticks=time.monotonic_ns(),
                sequence=sequence,
            )
            event = coordinator.ingest_sensor_frame(frame)["event"]
            outcomes = (event or {}).get("outcomes") or []
            fired = fired or any(o.get("rule_name") == "focus_low_smr" for o in outcomes)
    finally:
        coordinator.stop()
    return fired


@pytest.mark.parametrize("measure_id", ["emg.potential", "ecg.potential", "eog.potential"])
def test_theta_on_a_non_eeg_exg_row_drives_no_band_power_rule(measure_id: str) -> None:
    """The same theta packets fire the focus rule on an EEG row and nothing on other ExG rows."""
    assert _focus_rule_fires("eeg.potential"), "positive control: the chain computes band powers"
    assert not _focus_rule_fires(measure_id)
