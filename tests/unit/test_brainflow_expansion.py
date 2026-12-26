# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainFlow board expansion
"""Exercise catalogued devices through BrainFlow playback and synthetic capture."""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from queue import Queue
from typing import Any

import numpy as np
import pytest
from brainflow.board_shim import BoardShim, BrainFlowInputParams
from brainflow.data_filter import DataFilter
from fastapi.testclient import TestClient

from fluctara.api.v1 import devices
from fluctara.contracts.device_bench import (
    BenchVerdict,
    CaptureAuthority,
    CheckOutcome,
    EvidenceTier,
)
from fluctara.contracts.frames import SignalFrame, TimeRole
from fluctara.devices.bench.evaluate import evaluate_capture
from fluctara.devices.bench.replay import replay_brainflow_capture, replay_conformance_receipt
from fluctara.devices.bench.session import bench_device_info, record_brainflow_session
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType, IntegrationStatus
from fluctara.devices.errors import (
    BiometricChoiceRequiredError,
    DeviceNotIntegratedError,
    LocalHardwareRuntimeRequiredError,
)
from fluctara.devices.exg_montage import BrainFlowExgMontage
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.brainflow_adapter import (
    UNIT_NOT_CITED,
    BrainFlowAdapter,
    BrainFlowPlayback,
    describe_brainflow_presets,
    parse_brainflow_descriptor,
)
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.platform.auth import ACCESS_COOKIE, create_token, get_auth_secret

pytestmark = pytest.mark.usefixtures("pro_members")

SERIAL_BOARDS = {
    DeviceType.FREEEEG32: (32, 512),
    DeviceType.FREEEEG128: (128, 256),
    DeviceType.IRONBCI_32: (32, 512),
}
EXPLORE_MODELS = {
    DeviceType.MENTALAB_EXPLORE_4: (4, 250),
    DeviceType.MENTALAB_EXPLORE_8: (8, 250),
    DeviceType.MENTALAB_EXPLORE_PLUS_8: (8, 250),
    DeviceType.MENTALAB_EXPLORE_PLUS_32: (32, 250),
}
SHARED_INPUTS = {**SERIAL_BOARDS, **EXPLORE_MODELS}
KNIGHTS = (DeviceType.NEUROPAWN_KNIGHT, DeviceType.NEUROPAWN_KNIGHT_IMU)
MUSE_BLED = (DeviceType.MUSE_S_BLED, DeviceType.MUSE_2_BLED)
MUSE_HEADSETS = (DeviceType.MUSE_2016, DeviceType.MUSE_2016_BLED, *MUSE_BLED)
MUSE_DONGLES = (*MUSE_BLED, DeviceType.MUSE_2016_BLED)
PORT_ONLY = (
    *SERIAL_BOARDS,
    DeviceType.OPENBCI_CYTON,
    DeviceType.OPENBCI_CYTON_DAISY,
    DeviceType.SHIMMER3_GSR_PLUS,
)
PORT_AND_OPTIONAL_MAC = (DeviceType.OPENBCI_GANGLION, DeviceType.BRAINBIT_BLED)
BRAINBIT = (DeviceType.BRAINBIT, DeviceType.BRAINBIT_BLED)
CALLIBRI = {
    DeviceType.CALLIBRI_EEG: ("eeg", 250),
    DeviceType.CALLIBRI_EMG: ("emg", 1000),
    DeviceType.CALLIBRI_ECG: ("ecg", 125),
}


@pytest.fixture(
    params=[*BRAINBIT, *CALLIBRI, *SHARED_INPUTS, *KNIGHTS, *MUSE_HEADSETS, DeviceType.ENOPHONE],
    ids=[
        "native",
        "bled112",
        "eeg",
        "emg",
        "ecg",
        "freeeeg32",
        "freeeeg128",
        "ironbci32",
        *(model.value for model in EXPLORE_MODELS),
        *(model.value for model in KNIGHTS),
        "muse2016",
        "muse2016_bled",
        "muse_s_bled",
        "muse_2_bled",
        "enophone",
    ],
)
def device(request: pytest.FixtureRequest) -> DeviceType:
    """Select each local transport and signal mode independently."""
    return DeviceType(request.param.value)


def _explore_files(device: DeviceType, primary: Path, start: float) -> BrainFlowPlayback:
    """Record orientation and environment samples on their own clocks."""
    files = {0: primary}
    for preset, rate, values in (
        (1, 20, (61, -122, 0, 8750, -17500, 0, -1.52, 3.04, 0)),
        (2, 1, (26, 82, 120)),
    ):
        descr = BoardShim.get_board_descr(DEVICE_CATALOG[device].board_id, preset)
        assert descr["sampling_rate"] == rate
        data = np.zeros((descr["num_rows"], 6 * rate))
        data[descr["timestamp_channel"]] = start + np.arange(6 * rate) / rate
        data[1 : len(values) + 1] = np.array(values)[:, None]
        files[preset] = primary.with_name(f"explore-{preset}.csv")
        DataFilter.write_file(data, str(files[preset]), "w")
    return BrainFlowPlayback(files)


@pytest.fixture
def playback(device: DeviceType, tmp_path: Path) -> BrainFlowPlayback:
    """Use the board's actual dimensions and distinct values for each electrode."""
    descr = BoardShim.get_board_descr(DEVICE_CATALOG[device].board_id, 0)
    rate = descr["sampling_rate"]
    samples = 6 * rate
    data = np.zeros((descr["num_rows"], samples))
    data[descr["timestamp_channel"]] = time.time() + np.arange(samples) / rate
    if device in CALLIBRI:
        mode, expected_rate = CALLIBRI[device]
        assert rate == expected_rate
        assert descr[mode + "_channels"] == [1]
        data[1] = -25.5
    else:
        for row in descr["eeg_channels"]:
            data[row] = row * 10
        if device is DeviceType.ENOPHONE:
            data[1:5] = np.array([-23.5, 11.25, -7.75, 3.125])[:, None]
        if device in BRAINBIT:
            data[descr["battery_channel"]] = -1
        if device is DeviceType.BRAINBIT:
            data[6:9] = np.array([5200, 6100, 7300])[:, None]
    path = tmp_path / "board.csv"
    DataFilter.write_file(data, str(path), "w")
    if device in EXPLORE_MODELS:
        return _explore_files(device, path, float(data[descr["timestamp_channel"], 0]))
    if device in MUSE_HEADSETS:
        aux = BoardShim.get_board_descr(DEVICE_CATALOG[device].board_id, 1)
        motion = np.zeros((aux["num_rows"], 6 * 52))
        motion[aux["timestamp_channel"]] = (
            data[descr["timestamp_channel"], 0] + np.arange(6 * 52) / 52
        )
        for row in (*aux["accel_channels"], *aux["gyro_channels"]):
            motion[row] = -row
        auxiliary = tmp_path / "motion.csv"
        DataFilter.write_file(motion, str(auxiliary), "w")
        files = {0: path, 1: auxiliary}
        if device in MUSE_BLED:
            optical = BoardShim.get_board_descr(DEVICE_CATALOG[device].board_id, 2)
            assert optical["sampling_rate"] == 64
            assert optical["ppg_channels"] == [1, 2, 3]
            counts = np.zeros((optical["num_rows"], 6 * 64))
            counts[optical["timestamp_channel"]] = (
                data[descr["timestamp_channel"], 0] + np.arange(6 * 64) / 64
            )
            counts[1:4] = np.array([-8388608, 17, 8388607])[:, None]
            files[2] = tmp_path / "optical.csv"
            DataFilter.write_file(counts, str(files[2]), "w")
        return BrainFlowPlayback(files)
    return BrainFlowPlayback({0: path})


@pytest.mark.parametrize("headset", [*MUSE_BLED, DeviceType.MUSE_S, DeviceType.MUSE_2])
def test_muse_default_command_limits_live_streams_only(headset: DeviceType) -> None:
    """A recorded ancillary stream remains replayable despite the live p21 default."""
    info = DEVICE_CATALOG[headset]
    adapter = BrainFlowAdapter(info)
    layouts = adapter.connection_layouts(serial_port="COM7" if headset in MUSE_BLED else None)
    assert [(layout.preset, layout.sample_rate_hz) for layout in layouts] == [(0, 256), (1, 52)]
    assert all("ppg" not in layout.modalities for layout in layouts)
    streams = adapter.replay_streams()
    assert [stream.layout.preset for stream in streams] == [0, 1, 2]
    assert "ppg" in streams[2].layout.modalities


@pytest.mark.parametrize("board", [*PORT_ONLY, *PORT_AND_OPTIONAL_MAC])
def test_serial_selector_precedes_hardware_access(board: DeviceType) -> None:
    """Only dongles with address selection may pair a port with a MAC."""
    adapter = BrainFlowAdapter(DEVICE_CATALOG[board])
    for port in (None, "", "   "):
        with pytest.raises(ValueError, match="serial port"):
            adapter.connection_layouts(serial_port=port)
    layouts = adapter.connection_layouts(serial_port="COM7")
    assert layouts
    address = "02:1B:2C:3D:4E:5F"
    if board in PORT_AND_OPTIONAL_MAC:
        assert adapter.connection_layouts(serial_port="COM7", mac_address=address) == layouts
    else:
        with pytest.raises(ValueError, match="MAC address"):
            adapter.connection_layouts(serial_port="COM7", mac_address=address)


@pytest.mark.parametrize("headset", MUSE_DONGLES)
def test_muse_dongle_refuses_missing_port_and_unsupported_address(headset: DeviceType) -> None:
    """A MAC must never be silently ignored when selecting a physical headset."""
    adapter = BrainFlowAdapter(DEVICE_CATALOG[headset])
    with pytest.raises(ValueError, match="serial port"):
        adapter.connect()
    with pytest.raises(ValueError, match="serial port"):
        adapter.connect(serial_port="   ")
    with pytest.raises(ValueError, match="MAC address"):
        adapter.connect(serial_port="COM7", mac_address="00:00:00:00:00:00")


@pytest.mark.parametrize("headset", EXPLORE_MODELS)
def test_explore_connection_requires_a_paired_unit(headset: DeviceType) -> None:
    """A paired address resolves all three streams without opening hardware."""
    adapter = BrainFlowAdapter(DEVICE_CATALOG[headset])
    layouts = adapter.connection_layouts(mac_address="02:1B:2C:3D:4E:5F")
    assert [(layout.preset, layout.sample_rate_hz) for layout in layouts] == [
        (0, 250),
        (1, 20),
        (2, 1),
    ]


def test_ganglion_native_uses_the_ble_address_and_four_shared_inputs() -> None:
    """Resolve a firmware 3 connection with one electrode per measurement."""
    info = DEVICE_CATALOG[DeviceType.OPENBCI_GANGLION_NATIVE]
    assert info.board_id == 46
    assert len(info.paths) == 1 and info.brainflow_connectable
    montage = BrainFlowExgMontage.model_validate(
        [
            {"row": 2, "modality": "ecg"},
            {"row": 3, "modality": "emg"},
            {"row": 4, "modality": "eog"},
        ]
    )
    adapter = BrainFlowAdapter(info, exg_montage=montage)
    (layout,) = adapter.connection_layouts(mac_address="02:1B:2C:3D:4E:5F")
    assert layout.sample_rate_hz == 200
    assert "accel" not in layout.modalities
    assert "accel" in adapter.replay_streams()[0].layout.modalities
    assert layout.row_indices[:4] == (1, 2, 3, 4)
    assert [c.measure_id for c in layout.channels[:4]] == [
        "eeg.potential",
        "ecg.potential",
        "emg.potential",
        "eog.potential",
    ]
    assert all(c.unit_ucum == "uV" and c.body_site is None for c in layout.channels[:4])


@pytest.mark.parametrize(
    "headset",
    [
        *MUSE_DONGLES,
        *EXPLORE_MODELS,
        *PORT_ONLY,
        *PORT_AND_OPTIONAL_MAC,
        DeviceType.OPENBCI_GANGLION_NATIVE,
        DeviceType.NEUROSITY_CROWN,
    ],
)
def test_brainflow_connection_reports_selection_errors(
    headset: DeviceType, client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Reject unusable selectors after consent and discovery without opening a board."""
    owner = "selector-" + headset.value
    headers = {"Authorization": f"Bearer {create_token(owner, get_auth_secret())}"}
    grant_biometrics(owner)
    choice = client.post(
        "/api/v1/privacy/consent", headers=headers, json={"purpose": "PUR-DEVICE", "granted": True}
    )
    assert choice.status_code == 200
    examples = Path("tests/fixtures/capability_descriptor_v1_examples.json")
    descriptor = json.loads(examples.read_text(encoding="utf-8"))["known"]
    descriptor["identity"]["catalogue_type"] = headset.value
    registered = client.post("/api/v1/capabilities/devices", headers=headers, json=descriptor)
    assert registered.status_code == 200, registered.text
    request = {
        "device_type": headset.value,
        "discovery_device_id": descriptor["descriptor_id"],
        "allow_unqualified_device": True,
    }
    failures: tuple[tuple[dict[str, str], str], ...]
    if headset in MUSE_DONGLES:
        failures = (
            ({"serial_port": "  "}, "Muse BLED112 requires the dongle serial port"),
            (
                {"serial_port": "COM7", "mac_address": "00:00:00:00:00:00"},
                "Muse BLED112 does not select a headset by MAC address",
            ),
        )
    elif headset is DeviceType.NEUROSITY_CROWN:
        message = "Crown OSC cannot select a headset by serial port or MAC address"
        failures = (
            ({"serial_port": "COM7"}, message),
            ({"mac_address": "02:1B:2C:3D:4E:5F"}, message),
        )
    elif headset is DeviceType.OPENBCI_GANGLION_NATIVE:
        required = "Ganglion native BLE requires the exact Bluetooth MAC address"
        failures = (
            ({}, required),
            ({"mac_address": "02:1B:2C:3D:4E:5G"}, required),
            (
                {"serial_port": "COM7", "mac_address": "02:1B:2C:3D:4E:5F"},
                "Ganglion native BLE does not use a serial port",
            ),
        )
    elif headset in EXPLORE_MODELS:
        failures = (
            ({}, "Mentalab Explore requires a paired Bluetooth MAC address"),
            (
                {"mac_address": "02:1B:2C:3D:4E:5G"},
                "Mentalab Explore requires a paired Bluetooth MAC address",
            ),
            (
                {"serial_port": "COM7", "mac_address": "02:1B:2C:3D:4E:5F"},
                "Mentalab Explore uses classic Bluetooth, not a serial port",
            ),
        )
    else:
        failures = (({"serial_port": "  "}, "This device requires a serial port"),)
    for selectors, detail in failures:
        response = client.post(
            "/api/v1/devices/connect", headers=headers, json={**request, **selectors}
        )
        assert response.status_code == 400, response.text
        assert response.json()["detail"] == detail
        if headset is DeviceType.NEUROSITY_CROWN:
            token = create_token(owner, get_auth_secret())
            with client.websocket_connect(
                "/ws/devices", headers={"cookie": f"{ACCESS_COOKIE}={token}"}
            ) as socket:
                socket.send_json({"action": "connect", **request, **selectors})
                assert socket.receive_json() == {"type": "error", "msg": detail}
    status = client.get("/api/v1/devices/status", headers=headers)
    assert status.json()["connections"] == {}


@pytest.mark.parametrize("headset", BRAINBIT, ids=["native", "bled112"])
def test_brainbit_auxiliary_rows_require_driver_specific_units(headset: DeviceType) -> None:
    """The legacy dongle provides a battery byte with no cited unit."""
    board = DEVICE_CATALOG[headset].board_id
    assert board is not None
    (layout,) = describe_brainflow_presets(board)
    rows = {
        row: (channel.measure_id, channel.unit_ucum)
        for row, channel in zip(layout.row_indices, layout.channels, strict=True)
    }
    assert [rows[i] for i in range(1, 5)] == [("eeg.potential", "uV")] * 4
    if headset is DeviceType.BRAINBIT:
        assert [rows[i] for i in range(5, 9)] == [("electrode.impedance", "Ohm")] * 4
        assert rows[9] == ("device.battery_charge", "%")
        assert rows[11] == ("event.marker", "1")
        assert not layout.refused
    else:
        assert rows[7] == ("event.marker", "1")
        assert 5 not in rows
        assert [(r.descriptor_key, r.rows, r.reason) for r in layout.refused] == [
            ("battery_channel", (5,), UNIT_NOT_CITED)
        ]


def _await_sample(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 120
    while not condition():
        assert time.monotonic() < deadline, "no BrainFlow sample within ten seconds"
        time.sleep(0.01)


def _check_frame(device: DeviceType, frame: SignalFrame) -> None:
    assert frame.source.simulated
    assert frame.time.role is TimeRole.SYNTHETIC_SIMULATION
    assert frame.source.source_kind.startswith("brainflow.playback.")
    values = signal_frame_channels(frame)
    if device in SHARED_INPUTS:
        count, rate = SHARED_INPUTS[device]
        assert frame.sampling_rate.numerator_hz == rate * frame.sampling_rate.denominator
        assert [(c.measure_id, c.unit_ucum) for c in frame.channels] == [
            ("emg.potential", "uV"),
            *[("eeg.potential", "uV")] * (count - 2),
            ("ecg.potential", "uV"),
            ("event.marker", "1"),
        ]
        assert all(c.body_site is None for c in frame.channels)
        assert [v[0] for v in values] == [*range(10, 10 * count + 1, 10), 0]
        return
    if device in CALLIBRI:
        mode, rate = CALLIBRI[device]
        assert frame.sampling_rate.numerator_hz == rate * frame.sampling_rate.denominator
        assert [(c.measure_id, c.unit_ucum) for c in frame.channels] == [
            (f"{mode}.potential", "uV"),
            ("event.marker", "1"),
        ]
        assert all(c.body_site is None for c in frame.channels)
        assert values[0][0] == -25.5
        return
    sites = [
        (c.body_site.site_id, float(values[i][0]))
        for i, c in enumerate(frame.channels)
        if c.body_site is not None
    ]
    if device is DeviceType.ENOPHONE:
        assert sites == [("A2", -23.5), ("A1", 11.25), ("C4", -7.75), ("C3", 3.125)]
        assert [(c.measure_id, c.unit_ucum) for c in frame.channels] == [
            ("eeg.potential", "uV")
        ] * 4 + [("event.marker", "1")]
        assert frame.sampling_rate.numerator_hz == 250 * frame.sampling_rate.denominator
        return
    assert sites == [("T3", 10), ("T4", 20), ("O1", 30), ("O2", 40)]
    missing = {n.channel_index for n in frame.quality if n.code == "not_reported"}
    if device is DeviceType.BRAINBIT:
        impedance = [
            i for i, c in enumerate(frame.channels) if c.measure_id == "electrode.impedance"
        ]
        (battery,) = [
            i for i, c in enumerate(frame.channels) if c.measure_id == "device.battery_charge"
        ]
        assert [frame.channels[i].unit_ucum for i in impedance] == ["Ohm"] * 4
        assert [values[i][0] for i in impedance] == [0, 5200, 6100, 7300]
        assert missing == {impedance[0], battery}
    else:
        assert not missing
        assert all(c.measure_id != "device.battery_charge" for c in frame.channels)


def _recorded_presets(
    events: Queue[dict[str, Any]], device_id: str, expected: set[int]
) -> dict[int, dict[str, Any]]:
    """Collect one simulated payload per rate without relying on delivery order."""
    packets: dict[int, dict[str, Any]] = {}
    deadline = time.monotonic() + 120
    while packets.keys() != expected:
        assert time.monotonic() < deadline
        data = events.get(timeout=120)
        if data["device_id"] != device_id:
            continue
        frame = SignalFrame.model_validate(data["frame"])
        assert frame.source.simulated and frame.time.role is TimeRole.SYNTHETIC_SIMULATION
        assert frame.source.source_kind.startswith("brainflow.playback.")
        assert frame.sampling_rate.denominator == 1
        assert frame.sampling_rate.numerator_hz in expected
        packets[frame.sampling_rate.numerator_hz] = data
    assert len({packet["frame"]["stream_id"] for packet in packets.values()}) == len(expected)
    return packets


def _check_explore_streams(
    events: Queue[dict[str, Any]], device_id: str, device: DeviceType
) -> None:
    """Retain assigned electrode values alongside separate orientation and device readings."""
    packets = _recorded_presets(events, device_id, {250, 20, 1})
    exg, motion, environment = packets[250], packets[20], packets[1]
    _check_frame(device, SignalFrame.model_validate(exg["frame"]))
    count, _ = EXPLORE_MODELS[device]
    assert [row[0] for row in exg["eeg_channels"]] == list(range(20, count * 10, 10))
    assert [row[0] for row in exg["emg_channels"]] == [10]
    assert [row[0] for row in exg["ecg_channels"]] == [count * 10]
    assert [row[0] for row in motion["accel_channels"]] == [0.061, -0.122, 0]
    assert [row[0] for row in motion["gyro_channels"]] == [8.75, -17.5, 0]
    assert [row[0] for row in motion["magnetometer_channels"]] == [-1.52, 3.04, 0]
    assert environment["device_temperature_channels"][0][0] == 26
    assert environment["battery_channels"][0][0] == 82
    assert environment["light_channels"][0][0] == 120
    assert "temperature_channels" not in environment
    for packet in (motion, environment):
        assert not packet["eeg_channels"]
        assert {"emg_channels", "ecg_channels"}.isdisjoint(packet)


def _check_muse_streams(events: Queue[dict[str, Any]], device_id: str, *, optical: bool) -> None:
    """Verify the recorded EEG, motion and optional optical channels independently."""
    expected = {256, 52, 64} if optical else {256, 52}
    packets = _recorded_presets(events, device_id, expected)
    frames = {rate: SignalFrame.model_validate(data["frame"]) for rate, data in packets.items()}
    eeg, motion = frames[256], frames[52]
    if optical:
        ppg = frames[64]
        assert [(c.measure_id, c.unit_ucum) for c in ppg.channels] == [("ppg.optical", "1")] * 3 + [
            ("event.marker", "1")
        ]
        assert [v[0] for v in signal_frame_channels(ppg)] == [-8388608, 17, 8388607, 0]
    assert [c.body_site.site_id for c in eeg.channels if c.body_site] == [
        "TP9",
        "AF7",
        "AF8",
        "TP10",
    ]
    assert [(c.measure_id, c.unit_ucum) for c in eeg.channels] == [("eeg.potential", "uV")] * 4 + [
        ("event.marker", "1")
    ]
    assert [(c.measure_id, c.unit_ucum) for c in motion.channels] == [
        ("imu.acceleration", "g")
    ] * 3 + [("imu.angular_velocity", "deg/s")] * 3 + [("event.marker", "1")]
    assert [v[0] for v in signal_frame_channels(eeg)] == [10, 20, 30, 40, 0]
    assert [v[0] for v in signal_frame_channels(motion)] == [-1, -2, -3, -4, -5, -6, 0]


def test_board_playback_respects_consent_and_withdrawal(
    device: DeviceType,
    playback: BrainFlowPlayback,
    client: TestClient,
    grant_biometrics: Callable[[str], None],
) -> None:
    """Withdrawal disconnects the replay and clears the account's last frame."""
    owner = "replay-" + device.value
    manager = devices._lazy_manager()
    events: Queue[dict[str, Any]] = Queue(maxsize=256)
    manager.add_listener(events)
    try:
        with pytest.raises(BiometricChoiceRequiredError):
            manager.connect(device, owner=owner, brainflow_playback=playback)
        assert manager.status(owner=owner)["connections"] == {}
        assert manager.latest_data(owner=owner) is None
        assert events.empty()
        montage = None
        if device in SHARED_INPUTS:
            count, _ = SHARED_INPUTS[device]
            montage = BrainFlowExgMontage.model_validate(
                [{"row": 1, "modality": "emg"}, {"row": count, "modality": "ecg"}]
            )
            with pytest.raises(BiometricChoiceRequiredError):
                manager.connect(
                    device, owner=owner, brainflow_playback=playback, brainflow_exg_montage=montage
                )
            assert manager.status(owner=owner)["connections"] == {}
            assert events.empty()
        grant_biometrics(owner)
        conn = manager.connect(
            device, owner=owner, brainflow_playback=playback, brainflow_exg_montage=montage
        )
        assert conn["qualification"] == IntegrationStatus.SIMULATED.value
        _await_sample(lambda: manager.latest_data(owner=owner) is not None)
        data = manager.latest_data(owner=owner)
        assert data is not None
        if device in KNIGHTS:
            frame = SignalFrame.model_validate(data["frame"])
            assert frame.source.simulated and frame.time.role is TimeRole.SYNTHETIC_SIMULATION
            assert frame.sampling_rate.numerator_hz == 125 * frame.sampling_rate.denominator
            assert all(c.body_site is None for c in frame.channels)
            assert [v[0] for v in data["eeg_channels"]] == list(range(10, 81, 10))
            assert not {"accel_channels", "gyro_channels", "magnetometer_channels"}.intersection(
                data
            )
            missing = {q.channel_index for q in frame.quality if q.code == "not_reported"}
            assert missing == (
                set(range(8, 17)) if device is DeviceType.NEUROPAWN_KNIGHT_IMU else set()
            )
        elif device in EXPLORE_MODELS:
            _check_explore_streams(events, conn["device_id"], device)
        elif device in MUSE_HEADSETS:
            _check_muse_streams(events, conn["device_id"], optical=device in MUSE_BLED)
        else:
            _check_frame(device, SignalFrame.model_validate(data["frame"]))
        if device is DeviceType.BRAINBIT:
            assert [row[0] for row in data["impedance_channels"]] == [0, 5200, 6100, 7300]
            assert [row[0] for row in data["eeg_channels"]] == [10, 20, 30, 40]
        elif device is DeviceType.BRAINBIT_BLED:
            assert "impedance_channels" not in data
        if device in SERIAL_BOARDS:
            assert len(data["eeg_channels"]) == SERIAL_BOARDS[device][0] - 2
            assert len(data["emg_channels"]) == len(data["ecg_channels"]) == 1
        response = client.post(
            "/api/v1/privacy/consent",
            headers={"Authorization": f"Bearer {create_token(owner, get_auth_secret())}"},
            json={"purpose": "PUR-BIOMETRIC", "granted": False},
        )
        assert response.status_code == 200, response.text
        assert manager.status(owner=owner)["connections"] == {}
        assert manager.latest_data(owner=owner) is None
    finally:
        manager.remove_listener(events)
        manager.forget_biometrics(owner)


def test_hosted_profile_refuses_device_replay(
    device: DeviceType, playback: BrainFlowPlayback
) -> None:
    """Both entry points enforce the hosted runtime boundary before opening playback."""
    key = "FLUCTARA_LOCAL_HARDWARE_ENABLED"
    previous = os.environ.get(key)
    os.environ[key] = "false"
    try:
        manager = DeviceOrchestrator()
        with pytest.raises(LocalHardwareRuntimeRequiredError):
            manager.connect(device, brainflow_playback=playback)
        with pytest.raises(LocalHardwareRuntimeRequiredError):
            BrainFlowAdapter(DEVICE_CATALOG[device], playback=playback).connect()
        assert manager.status()["connections"] == {}
    finally:
        if previous is None:
            del os.environ[key]
        else:
            os.environ[key] = previous


def test_board_synthetic_bench_cannot_qualify_hardware(device: DeviceType) -> None:
    """A replayable synthetic capture can prove the declared rate alone."""
    capture = record_brainflow_session(
        device,
        synthetic=True,
        tier=EvidenceTier.SIGNAL_PATH,
        capture_id="bench.board.synthetic",
        duration_s=0.5,
        unit_serial_sha256="sha256:" + hashlib.sha256(b"synthetic-unit").hexdigest(),
        firmware_version="synthetic",
        site_id="bench.test",
    )
    assert capture.authority is CaptureAuthority.SYNTHETIC_FIXTURE
    mode, rate = CALLIBRI.get(device, ("eeg", 250))
    family = "callibri" if device in CALLIBRI else "brainbit"
    if device in SERIAL_BOARDS:
        family = device.value
        rate = SERIAL_BOARDS[device][1]
    if device in EXPLORE_MODELS:
        family = "mentalab"
    if device in KNIGHTS:
        family = "neuropawn_knight"
        rate = 125
    if device is DeviceType.ENOPHONE:
        family = device.value
    if device in MUSE_HEADSETS:
        family = "muse_bled" if device in MUSE_BLED else "muse_2016"
        rate = 256
    assert capture.procedure_id == f"bench.{mode}.{family}.signal_path"
    replay = replay_brainflow_capture(capture, bench_device_info(capture))
    assert replay.matches
    record = evaluate_capture(
        capture,
        info=DEVICE_CATALOG[device],
        replay=replay,
        receipt=replay_conformance_receipt(capture, replay),
        record_id="bench.board.record",
        operator_id="bench.operator",
        evaluator_version="test",
        evaluated_at_utc_us=time.time_ns() // 1000,
        limitations=("Synthetic session only.",),
    )
    checks = {c.check_id: c.outcome for c in record.checks}
    # BrainFlow's synthetic board always runs at 250 Hz, regardless of the target.
    matching_rate = rate == 250
    if device in EXPLORE_MODELS:
        assert checks["default_rate_hz"] is CheckOutcome.PASS
        assert checks["auxiliary_rate_hz"] is CheckOutcome.NOT_MEASURED
        assert checks["ancillary_rate_hz"] is CheckOutcome.NOT_MEASURED
    elif device in MUSE_HEADSETS:
        assert checks["default_rate_hz"] is CheckOutcome.FAIL
        # Synthetic motion shares the default frame, so there is no second stream.
        assert {packet.channel for packet in capture.packets} == {"brainflow:default"}
        assert checks["auxiliary_rate_hz"] is CheckOutcome.NOT_MEASURED
    else:
        assert checks["declared_rate_hz"] is (
            CheckOutcome.PASS if matching_rate else CheckOutcome.FAIL
        )
    assert checks["signal_path_reference"] is CheckOutcome.NOT_MEASURED
    assert record.verdict is (BenchVerdict.INCOMPLETE if matching_rate else BenchVerdict.FAIL)


@pytest.mark.parametrize("device", SERIAL_BOARDS, ids=lambda d: d.value)
def test_serial_inputs_are_shared_without_duplicating_samples(device: DeviceType) -> None:
    """Default to EEG once per physical row even when the descriptor lists three uses."""
    count, rate = SERIAL_BOARDS[device]
    info = DEVICE_CATALOG[device]
    descr = BoardShim.get_board_descr(info.board_id, 0)
    rows = tuple(range(1, count + 1))
    for key in ("eeg_channels", "ecg_channels", "emg_channels"):
        assert tuple(descr[key]) == rows
    assert info.eeg_channels == rows
    assert info.sample_rate == descr["sampling_rate"] == rate
    (layout,) = describe_brainflow_presets(info.board_id)
    assert layout.row_indices == (*rows, count + 2)
    assert [c.measure_id for c in layout.channels] == ["eeg.potential"] * count + ["event.marker"]


@pytest.mark.parametrize("device", SERIAL_BOARDS, ids=lambda d: d.value)
def test_serial_decoder_reads_signed_samples_and_counter_wrap(device: DeviceType) -> None:
    """Send generated packets to BrainFlow's serial decoder without attaching a device."""
    count, _ = SERIAL_BOARDS[device]
    # BrainFlow 5.24.0 freeeeg/freeeeg.cpp:137-178 discards the first packet for alignment.
    counts = [-8388608, *range(2, count), 8388607]
    payload = b"".join(value.to_bytes(3, "big", signed=True) for value in counts)
    stream = b"".join(
        bytes([0xA0, counter]) + payload + bytes([0xC0]) for counter in (254, 255, 0, 1)
    ) + bytes([0xA0])
    master, slave = os.openpty()
    try:
        params = BrainFlowInputParams()
        params.serial_port = os.ttyname(slave)
        board = BoardShim(DEVICE_CATALOG[device].board_id, params)
        board.prepare_session()
        try:
            board.start_stream()
            assert os.write(master, stream) == len(stream)
            _await_sample(lambda: board.get_board_data_count() >= 3)
            data = board.get_board_data()
            assert list(data[0]) == [255, 0, 1]
            expected = np.array(counts) * (2.5 / 8 * 1e6 / (2**23 - 1))
            for sample in data[1 : count + 1].T:
                np.testing.assert_allclose(sample, expected, rtol=1e-6)
        finally:
            board.release_session()
    finally:
        os.close(slave)
        os.close(master)


@pytest.mark.parametrize(
    ("device", "key", "channels", "rate"),
    [
        (DeviceType.GFORCE_PRO, "emg_channels", 8, 500),
        (DeviceType.GFORCE_DUAL, "emg_channels", 2, 500),
        (DeviceType.ANT_NEURO_EE_410, "emg_channels", 8, 2000),
        (DeviceType.ANT_NEURO_EE_411, "eeg_channels", 8, 2000),
        (DeviceType.ANT_NEURO_EE_430, "eeg_channels", 8, 512),
        (DeviceType.ANT_NEURO_EE_211, "eeg_channels", 64, 2000),
        (DeviceType.ANT_NEURO_EE_212, "eeg_channels", 32, 2000),
        (DeviceType.ANT_NEURO_EE_213, "eeg_channels", 16, 2000),
        (DeviceType.ANT_NEURO_EE_214, "eeg_channels", 32, 2000),
        (DeviceType.ANT_NEURO_EE_215, "eeg_channels", 64, 2000),
        (DeviceType.ANT_NEURO_EE_221, "eeg_channels", 16, 16000),
        (DeviceType.ANT_NEURO_EE_222, "eeg_channels", 32, 16000),
        (DeviceType.ANT_NEURO_EE_223, "eeg_channels", 32, 16000),
        (DeviceType.ANT_NEURO_EE_224, "eeg_channels", 64, 16000),
        (DeviceType.ANT_NEURO_EE_225, "eeg_channels", 64, 16000),
        (DeviceType.ANT_NEURO_EE_511, "eeg_channels", 24, 4096),
        (DeviceType.PIEEG, "eeg_channels", 8, 250),
    ],
)
def test_unavailable_board_refuses_voltage_and_replay(
    device: DeviceType, key: str, channels: int, rate: int, tmp_path: Path
) -> None:
    """A real descriptor does not establish that the driver supplies signed microvolts."""
    info = DEVICE_CATALOG[device]
    descriptor = BoardShim.get_board_descr(info.board_id, 0)
    assert descriptor[key] == list(range(1, channels + 1))
    assert list(info.eeg_channels) == descriptor.get("eeg_channels", [])
    if device.value.startswith("ant_neuro_"):
        assert set(descriptor[key]).intersection(descriptor["resistance_channels"])
        assert info.category.value == ("eeg" if key == "eeg_channels" else "biofeedback")
        assert "impedance" in info.paths[0].requirement
    assert descriptor["sampling_rate"] == info.sample_rate == rate
    assert parse_brainflow_descriptor(0, descriptor, board_id=info.board_id) is None
    assert describe_brainflow_presets(info.board_id, fallback_rate_hz=rate) == []

    adapter = BrainFlowAdapter(info)
    assert adapter.active_modalities == ()
    assert adapter.replay_streams() == []
    with pytest.raises(DeviceNotIntegratedError):
        adapter.connect()

    manager = DeviceOrchestrator()
    row = next(item for item in manager.list_catalog() if item["device_type"] == device.value)
    assert row["integration"] == IntegrationStatus.NOT_INTEGRATED.value
    assert row["server_connectable"] is False
    with pytest.raises(DeviceNotIntegratedError):
        manager.connect(device, owner="alice", capability_device_id="device_alpha")
    with pytest.raises(ValueError, match="no BrainFlow path to replay"):
        manager.connect(
            device,
            owner="alice",
            capability_device_id="device_alpha",
            brainflow_playback=BrainFlowPlayback({0: tmp_path / "recording.tsv"}),
        )
    assert manager.status()["connections"] == {}


def test_gforce_packet_limits_match_the_recording_inventory() -> None:
    """The two Windows profiles share raw units but differ in packet accounting."""
    manager = DeviceOrchestrator(biometric_consent_checker=lambda owner: owner == "alice")
    inventory = {row["board_id"]: row for row in manager.list_brainflow_recordings()}
    for model, board, channels in ((DeviceType.GFORCE_PRO, 16, 8), (DeviceType.GFORCE_DUAL, 19, 2)):
        info = DEVICE_CATALOG[model]
        assert info.board_id == board
        desc = BoardShim.get_board_descr(board)
        assert desc["emg_channels"] == list(range(1, channels + 1))
        assert desc["timestamp_channel"] == channels + 1
        assert desc["sampling_rate"] == info.sample_rate == 500
        row = inventory[board]
        assert row["presets"] == []
        reason = row["reason"]
        assert reason == info.paths[0].requirement
        assert "raw EMG counts" in reason and "microvolts" in reason
        assert ("32-byte" in reason) == (model is DeviceType.GFORCE_DUAL)
        with pytest.raises(ValueError, match="No audited recording"):
            manager.connect_recording(
                board, BrainFlowPlayback({0: Path("unused.tsv")}), owner="alice"
            )


def test_eego_impedance_positions_match_the_catalogue_refusals() -> None:
    """Check all amplifier layouts and the two repeated resistance positions in the SDK."""
    manager = DeviceOrchestrator()
    devices_by_id = {row["board_id"]: row for row in manager.list_catalog()}
    inventory = {row["board_id"]: row for row in manager.list_brainflow_recordings()}
    repeated = set()
    for board in (*range(24, 37), 51):
        descriptor = BoardShim.get_board_descr(board)
        assert descriptor["name"].startswith("AntNeuroEE")
        primary = descriptor.get("eeg_channels") or descriptor["emg_channels"]
        resistance = descriptor["resistance_channels"]
        # The last two separate positions precede trigger, timestamp and marker.
        reference = descriptor["other_channels"][0] - 2
        expected = [*primary, reference, reference + 1]
        assert list(dict.fromkeys(resistance)) == expected
        if len(resistance) != len(expected):
            assert resistance == [*expected[:55], 55, *expected[55:]]
            assert resistance[len(primary) : len(primary) + 2] == [64, 89]
            repeated.add(board)
        else:
            assert resistance[len(primary) :] == [reference, reference + 1]
        device = devices_by_id[board]
        assert not device["server_connectable"]
        assert device["integration"] == IntegrationStatus.NOT_INTEGRATED.value
        reason = device["paths"][0]["requirement"]
        assert ("row 55" in reason) == (board in repeated)
        assert "impedance" in reason
        assert inventory[board]["reason"] == reason
        assert inventory[board]["presets"] == []
    assert repeated == {31, 36}
