# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — In-process BrainFlow recording connections
"""Exercise discovery, ownership, file replay and withdrawal with the native player."""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, suppress
from dataclasses import replace
from pathlib import Path
from queue import Queue
from types import CodeType
from typing import Any

import numpy as np
import pytest
from brainflow.board_shim import BoardIds, BoardShim
from brainflow.data_filter import DataFilter
from fastapi.testclient import TestClient

from fluctara.api.v1 import devices
from fluctara.api.v1.privacy import biometric_choice_given
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.contracts.frames import SignalFrame, TimeRole
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.errors import BiometricChoiceRequiredError, LocalHardwareRuntimeRequiredError
from fluctara.devices.exg_montage import BrainFlowExgMontage
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.brainflow_adapter import (
    BrainFlowAdapter,
    BrainFlowPlayback,
    describe_brainflow_presets,
)
from fluctara.devices.neuro.brainflow_inventory import recording_inventory
from fluctara.devices.neuro.brainflow_playback_markers import PlaybackMarkers
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.refusals import RequestRefusal
from tests.device_choices import device_choices, record_biometric_choice
from tests.unit._device_events import at_entry

pytestmark = pytest.mark.usefixtures("pro_members")


def _wait_for(check: Callable[[], bool]) -> None:
    """Wait for a native playback callback."""
    deadline = time.monotonic() + 120
    while not check():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def _file(tmp_path: Path, board: int, preset: int = 0) -> Path:
    """Write distinct signed values in the exact matrix shape for this model."""
    desc = BoardShim.get_board_descr(board, preset)
    rate = desc["sampling_rate"]
    data = np.zeros((desc["num_rows"], 2 * rate))
    for row in range(1, desc["num_rows"]):
        data[row] = -row
    data[desc["timestamp_channel"]] = 1234 + np.arange(2 * rate) / rate
    path = tmp_path / f"{board}-{preset}.tsv"
    DataFilter.write_file(data, str(path), "w")
    return path


def test_inventory_matches_every_pinned_hardware_descriptor() -> None:
    """Every hardware ID has audited presets or an explanation of the missing path."""
    manager = DeviceOrchestrator()
    rows = manager.list_brainflow_recordings()
    assert [row["board_id"] for row in rows] == sorted(b.value for b in BoardIds if b.value >= 0)
    catalogued = {i.board_id: i for i in DEVICE_CATALOG.values() if i.board_id >= 0}
    standalone = {3, 4, 5, 6, 50, 53, 64, 67}
    for row in rows:
        board = row["board_id"]
        info = catalogued.get(board)
        assert row["device_type"] == (info.device_type.value if info else None)
        assert row["display_name"]
        if board in standalone or (info and info.brainflow_replayable):
            assert row["presets"] == [p.preset for p in describe_brainflow_presets(board)]
            assert 0 in row["presets"] and row["reason"] is None
        else:
            assert row["presets"] == [] and row["reason"]
    assert "polarity" in next(row["reason"] for row in rows if row["board_id"] == 56)
    assert manager.status()["connections"] == {}


@pytest.mark.parametrize("version", [None, "5.23.0"])
def test_inventory_distinguishes_sdk_requirements_from_board_limits(version: str | None) -> None:
    """An unknown or incompatible release blocks playback without masking board-specific limits."""
    current = DeviceOrchestrator().list_brainflow_recordings()
    blocked = recording_inventory(DEVICE_CATALOG, installed_version=version)
    for baseline, row in zip(current, blocked, strict=True):
        if baseline["presets"]:
            assert row["board_id"] == baseline["board_id"]
            assert row["presets"] == []
            reason = (
                "The installed BrainFlow version is unknown."
                if version is None
                else f"BrainFlow {version} is installed."
            )
            assert row["reason"] == f"{reason} Playback requires 5.24.0."
        else:
            assert row == baseline


def test_public_directory_distinguishes_replay_from_live_hardware() -> None:
    """Compare the published directory to every hardware ID on the installed SDK."""
    asset = Path(__file__).resolve().parents[2] / "docs/site/js/sensory-data.js"
    snapshot, _ = json.JSONDecoder().raw_decode(asset.read_text().split("Object.freeze(", 1)[1])
    cards = {card["device_type"]: card for card in snapshot["guide"]["device_directory"]}
    vendors = {row["id"]: row for row in snapshot["ecosystem"]["manufacturers"]}
    inventory = DeviceOrchestrator().list_brainflow_recordings()
    hardware = {board.value for board in BoardIds if board.value >= 0}
    assert {row["board_id"] for row in inventory} == hardware
    live = {info.board_id for info in DEVICE_CATALOG.values() if info.brainflow_connectable}
    files = {row["board_id"] for row in inventory if row["presets"]}
    assert live <= files
    assert files - live == {3, 4, 5, 6, 47, 50, 53, 58, 59, 60, 61, 62, 63, 64, 67}
    assert hardware - files == {13, 14, 16, 19, *range(24, 37), 40, 51, 56}
    assert sum(len(row["presets"]) for row in inventory) == 67
    for row in inventory:
        board = row["board_id"]
        if row["device_type"] is None:
            assert board not in live
            continue
        card = cards[row["device_type"]]
        assert (card["public_status"] == "works_today") == (board in live)
        assert card["qualification"]["record_url"] is None
        if board not in live:
            assert card["public_status"] == "planned"
            assert card["loops"] == []
    for vendor, model, board in (("openbci", "Galea", 3), ("interaxon-muse", "Athena", 67)):
        note = vendors[vendor]["qualification_note"]
        assert model in note and f"board {board}" in note and "file playback only" in note


@pytest.mark.parametrize("board", [0, 3, 4, 5, 6, 50, 53, 64, 67])
def test_recording_consent_withdrawal_and_real_frame_identity(
    board: int, tmp_path: Path, client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Both catalogue and recording-only models belong to one consenting account."""
    manager = devices._lazy_manager()
    owner = f"offline-board-{board}"
    files = BrainFlowPlayback({0: _file(tmp_path, board)})
    with pytest.raises(BiometricChoiceRequiredError):
        manager.connect_recording(board, files, owner=owner)
    grant_biometrics(owner)
    assignments = (
        BrainFlowExgMontage.model_validate([{"row": 1, "modality": "ecg"}]) if board == 53 else None
    )
    result = manager.connect_recording(board, files, owner=owner, brainflow_exg_montage=assignments)
    did = result["device_id"]
    try:
        assert result["qualification"] == "simulated_unqualified"
        assert result["capability_device_id"] is None
        status = manager.status(owner=owner)["connections"][did]
        assert status["simulated"] and status["device_type"] == result["device_type"]
        assert did not in manager.status(owner="other")["connections"]
        with pytest.raises(KeyError):
            manager.disconnect(did, owner="other")
        _wait_for(lambda: manager.latest_data(owner=owner) is not None)
        sample = manager.latest_data(owner=owner)
        assert sample is not None
        frame = SignalFrame.model_validate(sample["frame"])
        assert frame.source.simulated and frame.time.role is TimeRole.SYNTHETIC_SIMULATION
        assert frame.source.model == status["display_name"]
        assert frame.source.source_kind.startswith("brainflow.playback.")
        if board:
            assert frame.source.source_id == f"brainflow:recording:{board}"
            assert status["device_type"] == frame.source.source_id
        else:
            assert status["device_type"] == DeviceType.OPENBCI_CYTON.value
        if board == 3:
            assert sample["eeg_channels"][0][0] == -9
            assert len(sample["emg_channels"]) == 6 and len(sample["eog_channels"]) == 2
        if board == 53:
            assert sample["ecg_channels"][0][0] == -1 and len(sample["eeg_channels"]) == 7
        with pytest.raises(ValueError, match="recording"):
            manager.ingest_frame(did, frame, owner=owner)
        response = client.post(
            "/api/v1/privacy/consent",
            headers={"Authorization": f"Bearer {create_token(owner, get_auth_secret())}"},
            json={"purpose": "PUR-BIOMETRIC", "granted": False},
        )
        assert response.status_code == 200, response.text
        assert manager.status(owner=owner)["connections"] == {}
        assert manager.latest_data(owner=owner) is None
    finally:
        manager.forget_biometrics(owner)


@pytest.mark.parametrize("preset", [False, True, 0.0, 1.0])
def test_non_integer_playback_keys_are_not_preset_ids(tmp_path: Path, preset: Any) -> None:
    """Numeric equality must not turn a boolean or float into a file selector."""
    files = {preset: tmp_path / "input.tsv"}
    files.setdefault(0, tmp_path / "default.tsv")
    with pytest.raises(ValueError, match="preset"):
        BrainFlowPlayback(files)


@pytest.mark.parametrize("alias", [False, True])
def test_one_recording_file_cannot_supply_two_presets(tmp_path: Path, alias: bool) -> None:
    """BioListener has 13 rows in both files but the electrical rows are not motion."""
    board = BoardIds.BIOLISTENER_BOARD.value
    primary = _file(tmp_path, board)
    auxiliary = primary
    if alias:
        auxiliary = tmp_path / "motion.tsv"
        auxiliary.hardlink_to(primary)
    manager = DeviceOrchestrator(biometric_consent_checker=lambda _: True)
    playback = BrainFlowPlayback({0: primary, 1: auxiliary})
    try:
        with pytest.raises(RequestRefusal, match="distinct files"):
            manager.connect_recording(board, playback, owner="alice")
        assert manager.status()["connections"] == {}
        assert manager.latest_data(owner="alice") is None
        assert manager.lost_devices() == []
    finally:
        manager.forget_biometrics("alice")


def test_cyton_extra_file_refused_before_native_playback(tmp_path: Path) -> None:
    """A valid default file cannot hide an unavailable auxiliary preset on either path."""
    manager = DeviceOrchestrator(biometric_consent_checker=lambda _: True)
    device = DeviceType.OPENBCI_CYTON
    playback = BrainFlowPlayback({0: _file(tmp_path, 0), 1: tmp_path / "unused.tsv"})
    with pytest.raises(RequestRefusal, match="unavailable preset"):
        BrainFlowAdapter(DEVICE_CATALOG[device], playback=playback).connection_layouts()
    with pytest.raises(RequestRefusal, match="unavailable preset"):
        manager.connect(device, owner="alice", brainflow_playback=playback)
    with pytest.raises(RequestRefusal, match="unavailable preset"):
        manager.connect_recording(0, playback, owner="alice")
    assert manager.status()["connections"] == {}
    assert manager.latest_data(owner="alice") is None


@pytest.mark.parametrize("entry", ["catalogue", "numeric", "adapter"])
def test_production_blocks_explicitly_enabled_playback(tmp_path: Path, entry: str) -> None:
    """Even a valid local file and an active grant cannot open replay in production."""
    device = DeviceType.BRAINBIT
    info = DEVICE_CATALOG[device]
    playback = BrainFlowPlayback({0: _file(tmp_path, info.board_id)})
    manager = DeviceOrchestrator(biometric_consent_checker=lambda owner: owner == "alice")
    adapter = BrainFlowAdapter(info, playback=playback)
    settings = {"FLUCTARA_PRODUCTION": "true", "FLUCTARA_LOCAL_HARDWARE_ENABLED": "true"}
    previous = {key: os.environ.get(key) for key in settings}
    try:
        os.environ.update(settings)
        with pytest.raises(LocalHardwareRuntimeRequiredError):
            if entry == "catalogue":
                manager.connect(device, owner="alice", brainflow_playback=playback)
            elif entry == "numeric":
                manager.connect_recording(info.board_id, playback, owner="alice")
            else:
                adapter.connect()
        assert not adapter.is_connected
        assert manager.status()["connections"] == {}
        assert manager.latest_data(owner="alice") is None
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        manager.forget_biometrics("alice")
        adapter.disconnect()


def test_invalid_recording_cannot_fall_back_to_hardware(tmp_path: Path) -> None:
    """Reject unsupported IDs and presets, absent grants and the hosted profile before opening."""
    playback = BrainFlowPlayback({0: tmp_path / "missing.tsv"})
    with pytest.raises(BiometricChoiceRequiredError):
        DeviceOrchestrator().connect_recording(3, playback, owner="alice")
    manager = DeviceOrchestrator(biometric_consent_checker=lambda owner: True)
    with pytest.raises(BiometricChoiceRequiredError):
        manager.connect_recording(3, playback, owner="")
    for board in (-1, True, 13, 14, 40, 56, 999):
        with pytest.raises(ValueError):
            manager.connect_recording(board, playback, owner="alice")
    with pytest.raises(ValueError, match="preset"):
        manager.connect_recording(
            0, BrainFlowPlayback({0: tmp_path / "a", 1: tmp_path / "b"}), owner="alice"
        )
    key = "FLUCTARA_LOCAL_HARDWARE_ENABLED"
    previous = os.environ.get(key)
    os.environ[key] = "false"
    try:
        with pytest.raises(LocalHardwareRuntimeRequiredError):
            manager.connect_recording(3, playback, owner="alice")
    finally:
        if previous is None:
            del os.environ[key]
        else:
            os.environ[key] = previous
    assert manager.status()["connections"] == {}


def test_custom_catalogue_cannot_promote_unaudited_voltage(tmp_path: Path) -> None:
    """A registry that adds a local path for PiEEG still lacks a usable EEG preset."""
    cyton = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
    custom = replace(cyton, device_type=DeviceType.PIEEG, board_id=56, display_name="PiEEG")
    manager = DeviceOrchestrator(
        catalog={DeviceType.PIEEG: custom}, biometric_consent_checker=lambda _: True
    )
    rows = {row["board_id"]: row for row in manager.list_brainflow_recordings()}
    assert not rows[56]["presets"] and "No audited default" in rows[56]["reason"]
    assert "Absent" in rows[0]["reason"]
    with pytest.raises(ValueError, match="preset"):
        manager.connect_recording(
            56, BrainFlowPlayback({0: tmp_path / "missing.csv"}), owner="alice"
        )


@pytest.mark.parametrize("entry", ["numeric", "catalogue"])
def test_stale_grant_cannot_start_a_detached_recording(tmp_path: Path, entry: str) -> None:
    """Withdrawal takes precedence over an earlier grant returned after disconnection."""
    checking = threading.Event()
    resume = threading.Event()
    grants = {"alice"}

    def consent(owner: str) -> bool:
        """Delay the response to the first post-registration consent query."""
        granted = owner in grants
        if not checking.is_set() and manager.physical_count(owner):
            checking.set()
            assert resume.wait(120)
        return granted

    manager = DeviceOrchestrator(biometric_consent_checker=consent)
    events: Queue[dict[str, Any]] = Queue()
    manager.add_listener(events, owner="alice")
    playback = BrainFlowPlayback({0: _file(tmp_path, 0)})

    def connect() -> dict[str, Any]:
        """Open the same native Cyton file through either public entry point."""
        if entry == "numeric":
            return manager.connect_recording(0, playback, owner="alice")
        return manager.connect(DeviceType.OPENBCI_CYTON, owner="alice", brainflow_playback=playback)

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            opening = pool.submit(connect)
            try:
                assert checking.wait(120)
                grants.clear()
                assert manager.forget_biometrics("alice") == 1
            finally:
                resume.set()
            with pytest.raises(RequestRefusal, match="disconnected"):
                opening.result(timeout=120)
        assert manager.status()["connections"] == {}
        assert manager.latest_data(owner="alice") is None
        assert manager.lost_devices(owner="alice") == []
        assert events.empty()
        grants.add("alice")
        result = connect()
        assert events.get(timeout=120)["device_id"] == result["device_id"]
    finally:
        manager.remove_listener(events)
        manager.forget_biometrics("alice")


def test_grant_lost_during_open_releases_the_native_session(tmp_path: Path) -> None:
    """Withdrawal before the first poll closes the session so a new grant can replay it."""
    decisions = iter([True, False])
    manager = DeviceOrchestrator(biometric_consent_checker=lambda _: next(decisions, True))
    playback = BrainFlowPlayback({0: _file(tmp_path, 3)})
    with pytest.raises(BiometricChoiceRequiredError):
        manager.connect_recording(3, playback, owner="alice")
    assert manager.status()["connections"] == {}
    assert manager.latest_data(owner="alice") is None
    result = manager.connect_recording(3, playback, owner="alice")
    try:
        _wait_for(lambda: manager.latest_data(owner="alice") is not None)
    finally:
        manager.disconnect(result["device_id"], owner="alice")


def _connect_before_first_read(
    manager: DeviceOrchestrator, board: int, playback: BrainFlowPlayback
) -> dict[str, Any]:
    """Hold the polling thread until the caller has the recording receipt."""
    replied = threading.Event()

    def wait_for_receipt(_code: CodeType) -> None:
        assert replied.wait(120)

    with at_entry(wait_for_receipt, BoardShim.get_board_data.__code__, include_workers=True):
        try:
            return manager.connect_recording(board, playback, owner="alice")
        finally:
            replied.set()


@pytest.mark.parametrize("early", [True, False], ids=["before-reply", "after-reply"])
def test_recording_loss_reports_model_and_forgets_frames(tmp_path: Path, early: bool) -> None:
    """A malformed first row cannot transfer its event to the next native sample."""
    path = _file(tmp_path, 3)
    path.write_bytes(b"1,2\n" + path.read_bytes())
    manager = DeviceOrchestrator(biometric_consent_checker=lambda _: True)
    playback = BrainFlowPlayback({0: path})
    poll = BoardShim.get_board_data.__code__
    result = DeviceOrchestrator._connection_result.__code__
    registered: list[str] = []

    def wait_for_loss(code: CodeType) -> None:
        if code is poll:
            if not registered:
                registered.extend(manager.status(owner="alice")["connections"])
        else:
            _wait_for(lambda: bool(manager.lost_devices(owner="alice")))

    try:
        if early:
            with (
                at_entry(wait_for_loss, poll, result, include_workers=True),
                pytest.raises(RuntimeError, match="disconnected during startup"),
            ):
                manager.connect_recording(3, playback, owner="alice")
            (device_id,) = registered
        else:
            device_id = _connect_before_first_read(manager, 3, playback)["device_id"]
        _wait_for(lambda: bool(manager.lost_devices(owner="alice")))
        (loss,) = manager.lost_devices(owner="alice")
        assert loss["device_id"] == device_id
        assert loss["reason"] == "transport_error"
        assert loss["device_type"] == "brainflow:recording:3"
        assert manager.lost_devices(owner="other") == []
        assert manager.latest_data(owner="alice") is None
        assert manager.status()["connections"] == {}
    finally:
        manager.forget_biometrics("alice")


@pytest.mark.parametrize(
    "board",
    sorted(
        {i.board_id for i in DEVICE_CATALOG.values() if i.brainflow_replayable and i.board_id >= 0}
        | {3, 4, 5, 6, 50, 53, 64, 67}
    ),
)
def test_every_advertised_preset_delivers_an_owned_simulated_frame(
    board: int, tmp_path: Path
) -> None:
    """Open all files for a model together and observe every preset at the listener."""
    manager = DeviceOrchestrator(biometric_consent_checker=lambda account: account == "alice")
    entry = next(item for item in manager.list_brainflow_recordings() if item["board_id"] == board)
    files = BrainFlowPlayback({p: _file(tmp_path, board, p) for p in entry["presets"]})
    events: Queue[dict[str, Any]] = Queue()
    manager.add_listener(events)
    result = manager.connect_recording(board, files, owner="alice")
    try:
        expected = {layout.preset_label for layout in describe_brainflow_presets(board)}
        seen: set[str] = set()
        deadline = time.monotonic() + 120
        while seen != expected:
            remaining = deadline - time.monotonic()
            assert remaining > 0
            event = events.get(timeout=remaining)
            assert event["device_id"] == result["device_id"]
            frame = SignalFrame.model_validate(event["frame"])
            assert frame.source.simulated and frame.source.model == entry["display_name"]
            assert frame.time.role is TimeRole.SYNTHETIC_SIMULATION
            seen.add(
                "default"
                if frame.stream_id == frame.source.source_id
                else frame.stream_id.rsplit(":", 1)[1]
            )
            assert seen <= expected
    finally:
        manager.remove_listener(events)
        manager.disconnect(result["device_id"], owner="alice")


def test_withdrawal_detaches_all_recordings_before_waiting_for_a_worker(tmp_path: Path) -> None:
    """A concurrent close must not interrupt withdrawal or strand the third recording."""
    checking = threading.Event()
    resume = threading.Event()
    caller = threading.current_thread()

    def granted(owner: str) -> bool:
        """Hold the first playback callback inside the consent query until withdrawal."""
        if owner == "alice" and threading.current_thread() is not caller and not checking.is_set():
            checking.set()
            return resume.wait(120)
        return True

    manager = DeviceOrchestrator(biometric_consent_checker=granted)

    def start(board: int, owner: str) -> str:
        """Give each native playback session a distinct file."""
        playback = BrainFlowPlayback({0: _file(tmp_path, board)})
        return str(manager.connect_recording(board, playback, owner=owner)["device_id"])

    try:
        first = start(3, "alice")
        assert checking.wait(120)
        second = start(0, "alice")
        third = start(64, "alice")
        other = start(7, "bob")
        _wait_for(lambda: manager.latest_data(owner="bob") is not None)
        _wait_for(lambda: manager.latest_data(owner="alice") is not None)
        with ThreadPoolExecutor(max_workers=1) as pool:
            withdrawal = pool.submit(manager.forget_biometrics, "alice")
            try:
                _wait_for(lambda: manager.owner_of(first) is None)
                with suppress(KeyError):
                    manager.disconnect(second, owner="alice")
                remaining = manager.owner_of(third)
                latest = manager.latest_data(owner="alice")
            finally:
                resume.set()
            assert withdrawal.result(timeout=120) == 3
        assert remaining is None and latest is None
        assert manager.physical_count("alice") == 0
        assert manager.latest_data(owner="alice") is None
        assert manager.forget_biometrics("alice") == 0
        assert manager.owner_of(other) == "bob"
        assert manager.latest_data(owner="bob") is not None
    finally:
        resume.set()
        manager.forget_biometrics("alice")
        manager.forget_biometrics("bob")


def test_scoped_listener_does_not_evict_another_accounts_recording(tmp_path: Path) -> None:
    """A full one-slot queue retains its owner's sample while another recording plays."""
    manager = DeviceOrchestrator(biometric_consent_checker={"alice", "bob"}.__contains__)
    alice: Queue[dict[str, Any]] = Queue(maxsize=1)
    second: Queue[dict[str, Any]] = Queue(maxsize=1)
    bob: Queue[dict[str, Any]] = Queue(maxsize=1)
    trusted: Queue[dict[str, Any]] = Queue(maxsize=1)
    lagging: Queue[dict[str, Any]] = Queue(maxsize=1)
    manager.add_listener(alice, owner="alice")
    manager.add_listener(second, owner="alice")
    manager.add_listener(bob, owner="bob")
    manager.add_listener(trusted)
    manager.add_listener(lagging)
    with pytest.raises(ValueError, match="owner"):
        manager.add_listener(alice, owner="bob")
    with pytest.raises(ValueError, match="owner"):
        manager.add_listener(alice)
    files = BrainFlowPlayback({0: _file(tmp_path, 3)})
    first = manager.connect_recording(3, files, owner="alice")
    try:
        _wait_for(lambda: not alice.empty() and not second.empty() and not trusted.empty())
        assert bob.empty()
    finally:
        manager.disconnect(first["device_id"], owner="alice")
    assert trusted.get_nowait()["device_id"] == first["device_id"]
    assert second.get_nowait()["device_id"] == first["device_id"]
    # Leave one trusted subscription full across the switch. Unlike Alice's
    # queue, it must replace her last sample with Bob's even on a single poll.
    assert lagging.full()
    manager.remove_listener(second)
    manager.add_listener(second, owner="bob")
    other = manager.connect_recording(3, files, owner="bob")
    try:
        _wait_for(lambda: not bob.empty() and not trusted.empty() and not second.empty())
    finally:
        manager.disconnect(other["device_id"], owner="bob")
    assert alice.get_nowait()["device_id"] == first["device_id"]
    for listener in (trusted, lagging, bob, second):
        sample = listener.get_nowait()
        assert sample["device_id"] == other["device_id"]
        assert "owner" not in sample
        manager.remove_listener(listener)
    manager.remove_listener(alice)


def test_galea_replay_cannot_command_the_closed_loop(tmp_path: Path) -> None:
    """Check a real Galea file at the coordinator and stop processing after withdrawal."""
    manager = DeviceOrchestrator(biometric_consent_checker=biometric_choice_given)
    coordinator = ClosedLoopCoordinator()
    manager.set_coordinator(coordinator)
    presets = describe_brainflow_presets(3)
    assert len(presets) > 1
    playback = BrainFlowPlayback({p.preset: _file(tmp_path, 3, p.preset) for p in presets})
    with device_choices(":memory:") as store:
        record_biometric_choice(store, "alice", granted=True)
        manager.connect_recording(3, playback, owner="alice")
        try:
            _wait_for(
                lambda: coordinator.sensor_bus_summary()["active_stream_count"] == len(presets)
            )
            assert coordinator.status()["replay_command_refusals"] > 0
            record_biometric_choice(store, "alice", granted=False)
            _wait_for(lambda: manager.biometric_refusals > 0)
            receipts = coordinator.trust_receipts(50)
            assert receipts and all(row["source_simulated"] for row in receipts)
            assert not coordinator.history()
        finally:
            manager.forget_biometrics("alice")
    assert manager.latest_data(owner="alice") is None
    assert coordinator.sensor_bus_summary()["active_stream_count"] == 0


@pytest.mark.parametrize("damage", ["only", "last", "auxiliary"])
def test_native_skipped_rows_end_playback_as_lost(tmp_path: Path, damage: str) -> None:
    """An invalid row is still a loss when the native board has no later sample."""
    primary = _file(tmp_path, 64)
    files = {0: primary}
    if damage == "auxiliary":
        files[1] = _file(tmp_path, 64, 1)
    target = files[max(files)]
    valid = target.read_bytes().splitlines(keepends=True)[:8]
    target.write_bytes((b"" if damage == "only" else b"".join(valid)) + b"1,2\n")
    manager = DeviceOrchestrator(biometric_consent_checker=lambda _: True)
    receipt = _connect_before_first_read(manager, 64, BrainFlowPlayback(files))
    try:
        _wait_for(lambda: bool(manager.lost_devices(owner="alice")))
        (loss,) = manager.lost_devices(owner="alice")
        assert loss["reason"] == "transport_error"
        assert loss["device_id"] == receipt["device_id"]
        assert manager.status(owner="alice")["connections"] == {}
        assert manager.latest_data(owner="alice") is None
    finally:
        manager.forget_biometrics("alice")


def test_playback_survives_idle_polls_and_clean_end_without_final_newline(tmp_path: Path) -> None:
    """A gap and clean EOF do not duplicate markers or signal loss."""
    descriptor = BoardShim.get_board_descr(3)
    data = np.zeros((2, descriptor["num_rows"]))
    data[:, descriptor["timestamp_channel"]] = [100, 100.35]
    data[:, descriptor["marker_channel"]] = [5, -9]
    path = tmp_path / "gapped.csv"
    np.savetxt(path, data, delimiter=",", fmt="%.6f")
    path.write_bytes(path.read_bytes().rstrip(b"\n"))
    manager = DeviceOrchestrator(biometric_consent_checker=lambda _: True)
    events: Queue[dict[str, Any]] = Queue()
    manager.add_listener(events)
    result = manager.connect_recording(3, BrainFlowPlayback({0: path}), owner="alice")
    try:
        did = result["device_id"]
        _wait_for(lambda: manager.status()["connections"][did]["samples_received"] == 2)
        markers: list[float] = []
        while len(markers) < 2:
            frame = SignalFrame.model_validate(events.get(timeout=120)["frame"])
            index = next(
                i for i, ch in enumerate(frame.channels) if ch.measure_id == "event.marker"
            )
            markers.extend(signal_frame_channels(frame)[index])
        assert markers == [5, -9]
        assert manager.lost_devices() == []
    finally:
        manager.remove_listener(events)
        manager.forget_biometrics("alice")


def test_recording_cannot_supply_events_past_its_end(tmp_path: Path) -> None:
    """A shorter source file invalidates the entire block before marker restoration."""
    path = _file(tmp_path, 3)
    block = DataFilter.read_file(str(path))
    marker = BoardShim.get_marker_channel(3)
    block[marker] = 0
    path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[:-1]))
    with ExitStack() as stack, pytest.raises(OSError, match="ended before"):
        PlaybackMarkers(stack).restore(0, path, marker, block)
    assert np.count_nonzero(block[marker]) == 0


def test_native_line_limit_is_checked_before_parsing_fields(tmp_path: Path) -> None:
    """An otherwise numeric sample split by the native line buffer must be refused."""
    path = _file(tmp_path, 3)
    sample = DataFilter.read_file(str(path))[:, :1]
    marker = BoardShim.get_marker_channel(3)
    line = path.read_bytes().splitlines(keepends=True)[0]
    path.write_bytes(line.rjust(8191, b" "))
    with ExitStack() as stack:
        PlaybackMarkers(stack).restore(0, path, marker, sample)
    path.write_bytes(line.rjust(8192, b" "))
    with ExitStack() as stack, pytest.raises(OSError, match="native line limit"):
        PlaybackMarkers(stack).restore(0, path, marker, sample)


@pytest.mark.parametrize("owner", [None, "", "alice"])
def test_catalogue_requires_grant_before_opening_any_file(
    tmp_path: Path, owner: str | None
) -> None:
    """Refuse absent accounts and missing consent services before touching a recording."""
    playback = BrainFlowPlayback({0: tmp_path / "missing.tsv"})
    for manager in (
        DeviceOrchestrator(),
        DeviceOrchestrator(biometric_consent_checker=lambda account: account != "alice"),
    ):
        with pytest.raises(BiometricChoiceRequiredError):
            manager.connect(DeviceType.OPENBCI_CYTON, owner=owner, brainflow_playback=playback)
        assert manager.status()["connections"] == {}
        assert manager.latest_data() is None


def test_catalogue_rechecks_consent_before_stream_start(tmp_path: Path) -> None:
    """A grant withdrawn while opening must release the board before the next replay."""
    decisions = iter([True, False])
    manager = DeviceOrchestrator(biometric_consent_checker=lambda _: next(decisions, True))
    playback = BrainFlowPlayback({0: _file(tmp_path, 0)})
    with pytest.raises(BiometricChoiceRequiredError):
        manager.connect(DeviceType.OPENBCI_CYTON, owner="alice", brainflow_playback=playback)
    assert manager.status()["connections"] == {}
    assert manager.latest_data(owner="alice") is None
    result = manager.connect(DeviceType.OPENBCI_CYTON, owner="alice", brainflow_playback=playback)
    try:
        _wait_for(lambda: manager.latest_data(owner="alice") is not None)
    finally:
        manager.disconnect(result["device_id"], owner="alice")


def test_catalogue_recording_takes_precedence_over_live_lsl(tmp_path: Path) -> None:
    """A second live transport must never change the origin of a requested recording."""
    cyton = DEVICE_CATALOG[DeviceType.OPENBCI_CYTON]
    combined = replace(cyton, paths=cyton.paths + DEVICE_CATALOG[DeviceType.LSL_STREAM].paths)
    assert combined.lsl_connectable and combined.brainflow_replayable
    manager = DeviceOrchestrator(
        catalog={DeviceType.OPENBCI_CYTON: combined},
        biometric_consent_checker=lambda owner: owner == "alice",
    )
    result = manager.connect(
        DeviceType.OPENBCI_CYTON,
        owner="alice",
        brainflow_playback=BrainFlowPlayback({0: _file(tmp_path, 0)}),
    )
    try:
        _wait_for(lambda: manager.latest_data(owner="alice") is not None)
        sample = manager.latest_data(owner="alice")
        assert sample is not None
        frame = SignalFrame.model_validate(sample["frame"])
        assert frame.source.simulated and frame.source.source_kind.startswith("brainflow.playback.")
    finally:
        manager.disconnect(result["device_id"], owner="alice")
