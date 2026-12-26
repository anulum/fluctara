# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audited units of the catalogued BrainFlow boards
"""Every row a catalogued BrainFlow board streams carries a unit an audit proved.

The cases read BrainFlow's own board descriptors and replay recordings through its playback
board with the catalogued board's real descriptor; nothing stands in for BrainFlow.
"""

from __future__ import annotations

import importlib.metadata
import os
import re
import time
import tomllib
from collections.abc import Callable, Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from types import CodeType
from typing import Any

import numpy as np
import pytest
from brainflow.board_shim import BoardIds, BoardShim
from brainflow.data_filter import DataFilter

from fluctara.contracts.frames import SignalFrame
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.errors import BrainFlowVersionUnauditedError, DeviceNotIntegratedError
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.brainflow_adapter import (
    AUDITED_BRAINFLOW_COMMIT,
    AUDITED_BRAINFLOW_VERSION,
    BRAINFLOW_VERSION_UNAUDITED,
    CATALOGUED_ROW_CITATIONS,
    INSTALLED_BRAINFLOW_VERSION,
    LIBRARY_CODE,
    NOT_REPORTED,
    PINNED_HARDWARE_IDS,
    RAW_COUNTS_UNCALIBRATED,
    SOURCED_ROW_UNITS,
    UNIT_NOT_CITED,
    VENDOR_STATEMENT,
    BrainFlowAdapter,
    BrainFlowPlayback,
    describe_brainflow_presets,
    parse_brainflow_descriptor,
    read_installed_brainflow_version,
)
from fluctara.devices.neuro.brainflow_identity import matches_identity
from tests.unit._device_events import at_entry

WAIT_S = 120.0
REPO = Path(__file__).parents[2]

#: The generic descriptor keys in the adapter's order (the first key to list a row takes it),
#: with default units. Explore motion rows use the driver's native milli-scale units.
GENERIC_UNITS: tuple[tuple[str, str], ...] = (
    ("eeg_channels", "uV"),
    ("emg_channels", "uV"),
    ("ecg_channels", "uV"),
    ("eog_channels", "uV"),
    ("ppg_channels", "1"),
    ("eda_channels", "uS"),
    ("temperature_channels", "Cel"),
    ("accel_channels", "g"),
    ("gyro_channels", "deg/s"),
    ("marker_channel", "1"),
)

EXPLORE_DEVICES = frozenset(
    {
        DeviceType.MENTALAB_EXPLORE_4,
        DeviceType.MENTALAB_EXPLORE_8,
        DeviceType.MENTALAB_EXPLORE_PLUS_8,
        DeviceType.MENTALAB_EXPLORE_PLUS_32,
    }
)

#: What each catalogued board streams, as (measure, unit), across every preset.
EXPECTED_STREAMS: Mapping[DeviceType, frozenset[tuple[str, str]]] = {
    **{
        device: frozenset(
            {
                ("eeg.potential", "uV"),
                ("imu.acceleration", "m[g]"),
                ("imu.angular_velocity", "10*-3.deg/s"),
                ("imu.magnetic_flux_density", "mG"),
                ("device.temperature", "Cel"),
                ("device.battery_charge", "%"),
                ("ambient.illuminance", "lx"),
                ("event.marker", "1"),
            }
        )
        for device in EXPLORE_DEVICES
    },
    **{
        device: frozenset({("eeg.potential", "uV"), ("ecg.potential", "uV"), ("event.marker", "1")})
        for device in (DeviceType.SYNCHRONI_TRIO, DeviceType.SYNCHRONI_OCTO, DeviceType.OB3000)
    },
    **{
        device: frozenset({("eeg.potential", "uV"), ("event.marker", "1")})
        for device in (DeviceType.OB5000MAX, DeviceType.SYNCHRONI_NEO, DeviceType.SYNCHRONI_UNO)
    },
    DeviceType.NEUROPAWN_KNIGHT: frozenset({("eeg.potential", "uV"), ("event.marker", "1")}),
    DeviceType.NEUROPAWN_KNIGHT_IMU: frozenset(
        {
            ("eeg.potential", "uV"),
            ("imu.acceleration", "m/s2"),
            ("imu.angular_velocity", "rad/s"),
            ("imu.magnetic_flux_density", "uT"),
            ("event.marker", "1"),
        }
    ),
    DeviceType.OPENBCI_CYTON: frozenset(
        {("eeg.potential", "uV"), ("imu.acceleration", "g"), ("event.marker", "1")}
    ),
    DeviceType.OPENBCI_CYTON_DAISY: frozenset(
        {("eeg.potential", "uV"), ("imu.acceleration", "g"), ("event.marker", "1")}
    ),
    **{
        device: frozenset(
            {
                ("eeg.potential", "uV"),
                ("imu.acceleration", "g"),
                ("electrode.impedance", "kOhm"),
                ("event.marker", "1"),
            }
        )
        for device in (DeviceType.OPENBCI_GANGLION, DeviceType.OPENBCI_GANGLION_NATIVE)
    },
    **{
        device: frozenset(
            {
                ("eeg.potential", "uV"),
                ("imu.acceleration", "g"),
                ("imu.angular_velocity", "deg/s"),
                ("event.marker", "1"),
            }
        )
        for device in (DeviceType.MUSE_2016, DeviceType.MUSE_2016_BLED)
    },
    DeviceType.ENOPHONE: frozenset({("eeg.potential", "uV"), ("event.marker", "1")}),
    **{
        device: frozenset(
            {
                ("eeg.potential", "uV"),
                ("imu.acceleration", "g"),
                ("imu.angular_velocity", "deg/s"),
                ("ppg.optical", "1"),
                ("event.marker", "1"),
            }
        )
        for device in (
            DeviceType.MUSE_2,
            DeviceType.MUSE_S,
            DeviceType.MUSE_S_BLED,
            DeviceType.MUSE_2_BLED,
        )
    },
    DeviceType.NEUROSITY_CROWN: frozenset({("eeg.potential", "uV"), ("event.marker", "1")}),
    DeviceType.EMOTIBIT: frozenset(
        {
            ("imu.acceleration", "g"),
            ("imu.angular_velocity", "deg/s"),
            ("ppg.optical", "1"),
            ("eda.conductance", "uS"),
            ("skin.temperature", "Cel"),
            ("device.battery_charge", "%"),
            ("event.marker", "1"),
        }
    ),
    DeviceType.BRAINBIT: frozenset(
        {
            ("eeg.potential", "uV"),
            ("electrode.impedance", "Ohm"),
            ("device.battery_charge", "%"),
            ("event.marker", "1"),
        }
    ),
    DeviceType.FREEEEG32: frozenset({("eeg.potential", "uV"), ("event.marker", "1")}),
    DeviceType.FREEEEG128: frozenset({("eeg.potential", "uV"), ("event.marker", "1")}),
    DeviceType.IRONBCI_32: frozenset({("eeg.potential", "uV"), ("event.marker", "1")}),
    DeviceType.CALLIBRI_EEG: frozenset({("eeg.potential", "uV"), ("event.marker", "1")}),
    DeviceType.CALLIBRI_EMG: frozenset({("emg.potential", "uV"), ("event.marker", "1")}),
    DeviceType.CALLIBRI_ECG: frozenset({("ecg.potential", "uV"), ("event.marker", "1")}),
    DeviceType.BRAINBIT_BLED: frozenset({("eeg.potential", "uV"), ("event.marker", "1")}),
    DeviceType.UNICORN_HYBRID_BLACK: frozenset(
        {
            ("eeg.potential", "uV"),
            ("imu.acceleration", "g"),
            ("imu.angular_velocity", "deg/s"),
            ("device.battery_charge", "%"),
            ("event.marker", "1"),
        }
    ),
    DeviceType.SHIMMER3_GSR_PLUS: frozenset({("eda.conductance", "uS"), ("event.marker", "1")}),
}

#: Rows a catalogued board declares and refuses by design, as (preset, key, reason). Shimmer3
#: stores its accelerometer, gyroscope, temperature, ECG and battery rows as raw ADC counts.
EXPECTED_REFUSED: Mapping[DeviceType, frozenset[tuple[int, str, str]]] = {
    DeviceType.BRAINBIT_BLED: frozenset({(0, "battery_channel", UNIT_NOT_CITED)}),
    DeviceType.SHIMMER3_GSR_PLUS: frozenset(
        {
            (0, "ecg_channels", RAW_COUNTS_UNCALIBRATED),
            (0, "temperature_channels", RAW_COUNTS_UNCALIBRATED),
            (0, "accel_channels", RAW_COUNTS_UNCALIBRATED),
            (0, "gyro_channels", RAW_COUNTS_UNCALIBRATED),
            (0, "battery_channel", UNIT_NOT_CITED),
        }
    ),
}

CATALOGUED = sorted(
    (info for info in DEVICE_CATALOG.values() if info.brainflow_replayable),
    key=lambda info: info.board_id,
)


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


def _presets(board_id: int) -> list[int]:
    return sorted(int(preset) for preset in BoardShim.get_board_presets(board_id))


def _contributing_keys(descr: Mapping[str, Any]) -> list[str]:
    """The generic keys that list a row no earlier generic key took."""
    seen: set[int] = set()
    keys: list[str] = []
    for key, _unit in GENERIC_UNITS:
        value = descr.get(key)
        rows = [value] if isinstance(value, int) else list(value or [])
        if any(row not in seen for row in rows):
            keys.append(key)
        seen.update(rows)
    return keys


# --- The table covers the catalogue ---------------------------------------------------------


@pytest.mark.parametrize(
    "board",
    [
        board
        for board in BoardIds
        if board.value >= 0 and board.value not in {info.board_id for info in CATALOGUED}
    ],
    ids=lambda board: board.name,
)
def test_hardware_without_catalogue_replay_cannot_inherit_generic_units(board: BoardIds) -> None:
    """Exercise every real preset and the offline catalogue fallback without opening hardware."""
    expected = {
        3: {0: {"eeg", "emg", "eog", "marker"}, 1: {"eda_voltage", "ppg", "marker"}},
        4: {0: {"eeg", "accel", "impedance", "marker"}},
        5: {0: {"eeg", "accel", "marker"}},
        6: {0: {"eeg", "accel", "marker"}},
        50: {0: {"eeg", "marker"}},
        53: {0: {"eeg", "marker"}},
        64: {0: {"eeg", "marker"}, 1: {"accel", "gyro", "device_temperature", "battery", "marker"}},
        67: {
            0: {"eeg", "exg_aux", "marker"},
            1: {"accel", "gyro", "marker"},
            2: {"optical", "battery", "marker"},
        },
    }.get(board.value, {})
    presets = BoardShim.get_board_presets(board.value)
    assert len(presets) > 0
    for preset in presets:
        descriptor = BoardShim.get_board_descr(board.value, preset)
        assert descriptor["num_rows"] > 0
        layout = parse_brainflow_descriptor(preset, descriptor, board_id=board.value)
        if preset in expected:
            assert layout is not None
            assert set(layout.modalities) == expected[preset]
        else:
            assert layout is None

    assert describe_brainflow_presets(board.value, installed_version="5.23.0") == []
    assert describe_brainflow_presets(board.value, live=True) == []
    # A custom registry can supply plausible fallback EEG rows even for an unlisted board.
    info = replace(DEVICE_CATALOG[DeviceType.OPENBCI_CYTON], board_id=board.value)
    adapter = BrainFlowAdapter(info)
    assert adapter.active_modalities == ()
    streams = adapter.replay_streams()
    assert {stream.layout.preset for stream in streams} == set(expected)
    for stream in streams:
        assert stream.stream_id.split(":")[:3] == ["brainflow", "recording", str(board.value)]
    assert adapter.connection_layouts() == []


def test_every_catalogued_brainflow_board_has_an_audited_table() -> None:
    """A board added to the catalogue without an audit fails here before it can stream."""
    assert {board.value for board in BoardIds if board.value >= 0} == PINNED_HARDWARE_IDS
    assert {info.board_id for info in CATALOGUED} == set(CATALOGUED_ROW_CITATIONS)
    assert {info.device_type for info in CATALOGUED} == set(EXPECTED_STREAMS)


@pytest.mark.parametrize("info", CATALOGUED, ids=lambda info: info.device_type.value)
def test_every_row_a_catalogued_board_declares_is_cited_or_refused(info: Any) -> None:
    """Each generic row of each preset is cited in its expected native unit or refused by design."""
    citations = CATALOGUED_ROW_CITATIONS[info.board_id]
    expected = dict(GENERIC_UNITS)
    if info.device_type in EXPLORE_DEVICES:
        expected.update(accel_channels="m[g]", gyro_channels="10*-3.deg/s")
    refused = EXPECTED_REFUSED.get(info.device_type, frozenset())
    for preset in _presets(info.board_id):
        descr = BoardShim.get_board_descr(info.board_id, preset)
        if info.device_type is DeviceType.NEUROPAWN_KNIGHT_IMU:
            assert descr["other_channels"] == list(range(9, 20))
            for key, unit in (
                ("accel_channels", "m/s2"),
                ("gyro_channels", "rad/s"),
                ("magnetometer_channels", "uT"),
            ):
                assert citations[key].unit_ucum == unit
        for key in _contributing_keys(descr):
            if key in citations:
                assert citations[key].unit_ucum == expected[key], (info.device_type, key)
            else:
                assert (preset, key, RAW_COUNTS_UNCALIBRATED) in refused, (info.device_type, key)
    layouts = describe_brainflow_presets(info.board_id)
    assert layouts
    for layout in layouts:
        excluded = [row for refusal in layout.refused for row in refusal.rows]
        assert len(excluded) == len(set(excluded))
        assert set(layout.row_indices).isdisjoint(excluded)
        assert len(layout.row_indices) == len(set(layout.row_indices))
    declared = {(r.preset, r.descriptor_key, r.reason) for lay in layouts for r in lay.refused}
    assert declared == refused


def _citations_of(board_id: int) -> dict[str, Any]:
    """A board's generic-row citations and its sourced impedance and battery rows."""
    rows: dict[str, Any] = dict(CATALOGUED_ROW_CITATIONS[board_id])
    rows.update({key: unit for (bid, key), unit in SOURCED_ROW_UNITS.items() if bid == board_id})
    return rows


@pytest.mark.parametrize("info", CATALOGUED, ids=lambda info: info.device_type.value)
def test_every_citation_names_its_kind_and_source(info: Any) -> None:
    """Library code is cited by commit and file:line; a vendor statement by URL and quote."""
    line = re.compile(r"\w+\.(?:cpp|h):\d+")
    for key, citation in _citations_of(info.board_id).items():
        if citation.kind == LIBRARY_CODE:
            assert AUDITED_BRAINFLOW_COMMIT[:8] in citation.source, key
            assert line.search(citation.source), key
            assert citation.claim is None, key
        else:
            assert citation.kind == VENDOR_STATEMENT, key
            assert citation.source.startswith("https://"), key
            assert "retrieved" in citation.source, key
            assert citation.claim, key
            assert len(citation.claim.split()) < 15, key


def test_vendor_statements_cover_only_the_reviewed_rows() -> None:
    """The weaker kind is visible: these units are the vendor's words, not read in code."""
    vendor = {
        (info.board_id, key): citation.claim
        for info in CATALOGUED
        for key, citation in _citations_of(info.board_id).items()
        if citation.kind == VENDOR_STATEMENT
    }
    crown = BoardIds.CROWN_BOARD.value
    unicorn = BoardIds.UNICORN_BOARD.value
    brainbit = BoardIds.BRAINBIT_BOARD.value
    knight = BoardIds.NEUROPAWN_KNIGHT_BOARD_IMU.value
    assert set(vendor) == {
        *((board, "eeg_channels") for board in range(58, 64)),
        *((board, "ecg_channels") for board in (58, 59, 63)),
        (knight, "accel_channels"),
        (knight, "gyro_channels"),
        (knight, "magnetometer_channels"),
        (brainbit, "resistance_channels"),
        (brainbit, "battery_channel"),
        (crown, "eeg_channels"),
        (unicorn, "eeg_channels"),
        (unicorn, "accel_channels"),
        (unicorn, "gyro_channels"),
        (unicorn, "battery_channel"),
    }
    assert vendor[(knight, "accel_channels")] == "Accelerometer X, Y, Z in m/s2"
    assert vendor[(knight, "gyro_channels")] == "Gyroscope X, Y, Z in rad/s"
    assert vendor[(knight, "magnetometer_channels")] == "Magnetometer X, Y, Z in microtesla"
    assert "Ohm" in vendor[(brainbit, "resistance_channels")]
    assert "0 to 100%" in vendor[(brainbit, "battery_channel")]
    assert "Microvolt readings" in vendor[(crown, "eeg_channels")]
    assert vendor[(unicorn, "eeg_channels")] == "EEG channel 1 in microvolts"
    assert vendor[(unicorn, "accel_channels")] == "Accelerometer X in g"
    assert vendor[(unicorn, "gyro_channels")] == "Gyroscope X in deg/s"
    assert vendor[(unicorn, "battery_channel")] == "Battery Level in percent"


#: Every file that pins BrainFlow, found by content. A new lock that pins it must be added here
#: (and pin the audited version), so no install path can escape the gate.
BRAINFLOW_PINNING_FILES = frozenset(
    {
        "requirements/ci/requirements-ci-py3.14.txt",
        "requirements/ci/requirements-ci-py3.15.txt",
        "pylock.toml",
        "pylock.ci-py315.toml",
        "requirements/ci/requirements-ci-browser-py3.14.txt",
        "requirements/ci/requirements-ci-sphinx-py3.14.txt",
        "docs/trust/sbom/requirements-runtime-py3.14.txt",
    }
)
_NOT_SOURCE = frozenset({"node_modules", "target", "dist", "build", "__pycache__", "site"})


def _brainflow_pins() -> dict[str, list[str]]:
    """Find BrainFlow pins in requirements files and structured Python locks."""
    pins: dict[str, list[str]] = {}
    for lock in REPO.glob("pylock*.toml"):
        packages = tomllib.loads(lock.read_text(encoding="utf-8"))["packages"]
        versions = [pkg["version"] for pkg in packages if pkg["name"] == "brainflow"]
        if versions:
            pins[lock.name] = versions
    for root, dirs, names in os.walk(REPO):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in _NOT_SOURCE]
        for name in names:
            if not name.endswith(".txt"):
                continue
            path = Path(root) / name
            found = re.findall(
                r"^brainflow==(\S+)",
                path.read_text(encoding="utf-8", errors="replace"),
                re.MULTILINE,
            )
            if found:
                pins[path.relative_to(REPO).as_posix()] = found
    return pins


def test_the_unit_audit_is_pinned_to_the_installed_brainflow() -> None:
    """An intentional gate: a BrainFlow bump fails here until the table is audited again."""
    assert importlib.metadata.version("brainflow") == AUDITED_BRAINFLOW_VERSION
    # The default every check uses is the installed release, read once at import.
    assert INSTALLED_BRAINFLOW_VERSION == AUDITED_BRAINFLOW_VERSION


def test_every_lock_that_pins_brainflow_pins_the_audited_version() -> None:
    """Locks are found by content, so a lock the gate does not know about fails here."""
    pins = _brainflow_pins()

    assert set(pins) == BRAINFLOW_PINNING_FILES
    for lock, versions in pins.items():
        assert versions == [AUDITED_BRAINFLOW_VERSION], lock


def test_the_devices_extras_install_the_audited_brainflow() -> None:
    """A normal install gets the audited release; a bump is a deliberate re-audit."""
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    requirements = [
        req
        for group in project["optional-dependencies"].values()
        for req in group
        if req.replace(" ", "").lower().startswith("brainflow")
    ]
    assert requirements
    assert set(requirements) == {f"brainflow=={AUDITED_BRAINFLOW_VERSION}"}


def test_the_installed_version_is_read_from_the_distribution() -> None:
    """The reader and the native controller must agree on the audited release."""
    assert read_installed_brainflow_version() == importlib.metadata.version("brainflow")
    assert BoardShim.get_version() == AUDITED_BRAINFLOW_VERSION


@pytest.mark.parametrize("info", CATALOGUED, ids=lambda info: info.device_type.value)
def test_an_unaudited_brainflow_refuses_every_catalogued_board(info: Any, tmp_path: Path) -> None:
    """Under another BrainFlow release no audited row streams, and the board is never opened."""
    descr = BoardShim.get_board_descr(info.board_id, 0)

    assert describe_brainflow_presets(info.board_id, installed_version="5.23.0") == []
    assert (
        parse_brainflow_descriptor(0, descr, board_id=info.board_id, installed_version="5.23.0")
        is None
    )
    adapter = BrainFlowAdapter(info, installed_version="5.23.0")
    if not info.brainflow_connectable:
        refusal = (
            "EmotiBit packet"
            if info.device_type is DeviceType.EMOTIBIT
            else "Local file replay only"
        )
        with pytest.raises(DeviceNotIntegratedError, match=refusal):
            BrainFlowAdapter(info).connect()
        # The catalogue hold takes priority even when the runtime is unaudited.
        with pytest.raises(DeviceNotIntegratedError, match=refusal):
            adapter.connect()
        assert not adapter.is_connected
        # Playback remains subject to the same unit version check as every other board.
        adapter = BrainFlowAdapter(
            info,
            playback=BrainFlowPlayback({0: tmp_path / "recording.csv"}),
            installed_version="5.23.0",
        )
    with pytest.raises(BrainFlowVersionUnauditedError) as refused:
        adapter.connect()
    assert refused.value.reason == BRAINFLOW_VERSION_UNAUDITED == "brainflow_version_unaudited"
    assert refused.value.installed == "5.23.0"
    assert refused.value.audited == AUDITED_BRAINFLOW_VERSION
    assert "BrainFlow 5.23.0 is installed" in str(refused.value)
    assert AUDITED_BRAINFLOW_VERSION in str(refused.value)
    assert not adapter.is_connected
    # The same boards stream under the default, the installed (audited) release.
    assert describe_brainflow_presets(info.board_id)


def test_an_uncited_board_cannot_replay_a_file(tmp_path: Path) -> None:
    """A transport hold with audited units does not make unaudited boards replayable."""
    info = DEVICE_CATALOG[DeviceType.PIEEG]
    adapter = BrainFlowAdapter(info, playback=BrainFlowPlayback({0: tmp_path / "board.csv"}))
    with pytest.raises(DeviceNotIntegratedError, match="PiEEG"):
        adapter.connect()
    assert not adapter.is_connected


def test_an_unknown_brainflow_version_is_named_in_the_refusal() -> None:
    """The native library can load even when the package version is unknown."""
    adapter = BrainFlowAdapter(DEVICE_CATALOG[DeviceType.OPENBCI_CYTON], installed_version=None)

    with pytest.raises(
        BrainFlowVersionUnauditedError, match="the installed BrainFlow version is unknown"
    ):
        adapter.connect()


def test_an_unaudited_brainflow_leaves_the_synthetic_board_on_the_generic_table() -> None:
    """The synthetic source has no hardware units to audit."""
    assert describe_brainflow_presets(BoardIds.SYNTHETIC_BOARD.value, installed_version="5.23.0")


# --- An uncited row is refused --------------------------------------------------------------


def test_descriptor_identity_precedes_unit_selection() -> None:
    """Named hardware must never borrow units from generic or unrelated profiles."""
    for board in sorted(PINNED_HARDWARE_IDS):
        for preset in BoardShim.get_board_presets(board):
            descriptor = BoardShim.get_board_descr(board, preset)
            assert matches_identity(board, preset, descriptor)
            assert parse_brainflow_descriptor(preset, descriptor) is None
            for wrong in (-1, 999_999, 0 if board else 7):
                assert parse_brainflow_descriptor(preset, descriptor, board_id=wrong) is None
            assert parse_brainflow_descriptor(preset + 1, descriptor, board_id=board) is None


def test_descriptor_identity_rejects_ambiguous_ids_and_altered_layout() -> None:
    """Boolean selectors and mismatched timing or dimensions do not qualify a board."""
    cyton = BoardShim.get_board_descr(0)
    assert parse_brainflow_descriptor(False, cyton, board_id=0) is None
    assert parse_brainflow_descriptor(0, cyton, board_id=False) is None
    for change in ({"name": "Custom"}, {"num_rows": 1}, {"sampling_rate": 0}):
        assert parse_brainflow_descriptor(0, cyton | change, 250, board_id=0) is None
    assert parse_brainflow_descriptor(0, cyton | {"name": " cyton "}) is None


def test_an_uncited_generic_row_of_a_catalogued_board_is_refused_as_raw_counts() -> None:
    """A generic key the audit never cited does not stream on a catalogued board."""
    cyton = BoardIds.CYTON_BOARD.value
    real = BoardShim.get_board_descr(cyton, 0)
    spare = real["other_channels"][0]
    descr = {**real, "eda_channels": [spare]}

    audited = parse_brainflow_descriptor(0, descr, board_id=cyton)
    anonymous = {key: value for key, value in descr.items() if key != "name"}
    unaudited = parse_brainflow_descriptor(0, anonymous, board_id=None)
    before = parse_brainflow_descriptor(0, real, board_id=cyton)

    assert audited is not None
    assert unaudited is not None
    assert before is not None
    assert [(r.descriptor_key, r.rows, r.reason) for r in audited.refused] == [
        ("eda_channels", (spare,), RAW_COUNTS_UNCALIBRATED)
    ]
    assert RAW_COUNTS_UNCALIBRATED == "raw_counts_uncalibrated"
    assert (audited.row_indices, audited.channels) == (before.row_indices, before.channels)
    # Only an anonymous descriptor or an independent custom model keeps the generic table.
    assert spare in unaudited.row_indices
    assert unaudited.refused == ()
    custom = descr | {"name": "Custom recorder"}
    assert parse_brainflow_descriptor(0, custom, board_id=999_999) == unaudited
    assert parse_brainflow_descriptor(0, descr, board_id=None) is None
    assert parse_brainflow_descriptor(0, descr, board_id=999_999) is None


def test_a_cited_row_streams_in_the_unit_its_citation_proves() -> None:
    """Cyton and Knight share EEG units but their accelerometers use different scales."""
    for device, expected in (
        (DeviceType.OPENBCI_CYTON, "g"),
        (DeviceType.NEUROPAWN_KNIGHT_IMU, "m/s2"),
    ):
        board = DEVICE_CATALOG[device].board_id
        descr = BoardShim.get_board_descr(board, 0)
        layout = parse_brainflow_descriptor(0, descr, board_id=board)
        assert layout is not None
        units = {
            row: channel.unit_ucum
            for row, channel in zip(layout.row_indices, layout.channels, strict=True)
        }
        acceleration = (
            descr["accel_channels"] if device is DeviceType.OPENBCI_CYTON else [11, 12, 13]
        )
        assert CATALOGUED_ROW_CITATIONS[board]["accel_channels"].unit_ucum == expected
        assert {units[row] for row in acceleration} == {expected}
        assert {units[row] for row in descr["eeg_channels"]} == {"uV"}


def test_refused_rows_cannot_reenter_through_a_cited_alias() -> None:
    """An earlier uncalibrated field takes precedence over a later angular velocity label."""
    board = DEVICE_CATALOG[DeviceType.MUSE_2].board_id
    descr = BoardShim.get_board_descr(board, 1)
    gyro = tuple(descr["gyro_channels"])
    conflict = {**descr, "temperature_channels": list(gyro)}
    layout = parse_brainflow_descriptor(1, conflict, board_id=board)
    assert layout is not None
    assert [(r.preset, r.descriptor_key, r.rows, r.reason) for r in layout.refused] == [
        (1, "temperature_channels", gyro, RAW_COUNTS_UNCALIBRATED)
    ]
    assert layout.row_indices == (*descr["accel_channels"], descr["marker_channel"])
    assert layout.modalities == ("accel", "marker")
    # Resolving a conflicting descriptor must leave the installed layout intact.
    original = parse_brainflow_descriptor(1, descr, board_id=board)
    assert original is not None
    assert original.row_indices == (*descr["accel_channels"], *gyro, descr["marker_channel"])


def test_uncited_impedance_cannot_reappear_as_a_battery_reading() -> None:
    """A board-specific unit cannot reinstate the same row after refusal."""
    board = BoardIds.UNICORN_BOARD.value
    descr = BoardShim.get_board_descr(board, 0)
    battery = descr["battery_channel"]
    original = parse_brainflow_descriptor(0, descr, board_id=board)
    assert original is not None and battery in original.row_indices
    conflict = {**descr, "resistance_channels": [battery, battery]}
    layout = parse_brainflow_descriptor(0, conflict, board_id=board)
    assert layout is not None
    assert layout.row_indices == tuple(row for row in original.row_indices if row != battery)
    assert [(r.descriptor_key, r.rows, r.reason) for r in layout.refused] == [
        ("resistance_channels", (battery,), UNIT_NOT_CITED)
    ]


# --- Real replays ---------------------------------------------------------------------------


def _recording(path: Path, board_id: int, preset: int, seconds: float) -> Path:
    """Write one preset of a recording in the row layout BrainFlow declares for the board."""
    descr = BoardShim.get_board_descr(board_id, preset)
    samples = max(2, int(seconds * descr["sampling_rate"]))
    data = np.zeros((descr["num_rows"], samples))
    data[descr["timestamp_channel"]] = time.time() + np.arange(samples) / descr["sampling_rate"]
    for key, _unit in GENERIC_UNITS[:-1]:
        for row in descr.get(key, []):
            data[row] = 10.0 + np.sin(np.arange(samples) / 7.0)
    DataFilter.write_file(data, str(path), "w")
    return path


def _replay(info: Any, tmp_path: Path, until: Callable[[list[SignalFrame]], bool]) -> Any:
    """Replay every preset of a recording through the real adapter until ``until`` holds."""
    frames: list[SignalFrame] = []
    playback = BrainFlowPlayback(
        {
            preset: _recording(tmp_path / f"preset{preset}.csv", info.board_id, preset, 2.0)
            for preset in _presets(info.board_id)
        }
    )
    adapter = BrainFlowAdapter(info, playback=playback)
    adapter.connect()
    try:
        adapter.start_stream(frames.append)
        assert _eventually(lambda: until(list(frames))), "the replay delivered too little"
    finally:
        adapter.disconnect()
    return adapter, frames


def _streamed(frames: list[SignalFrame]) -> set[tuple[str, str]]:
    return {(c.measure_id, c.unit_ucum) for frame in frames for c in frame.channels}


@pytest.mark.parametrize("info", CATALOGUED, ids=lambda info: info.device_type.value)
def test_a_replay_of_each_catalogued_board_streams_only_cited_units(
    info: Any, tmp_path: Path
) -> None:
    """Every preset replays through the board's real descriptor in the audited units."""
    expected = EXPECTED_STREAMS[info.device_type]

    adapter, frames = _replay(info, tmp_path, lambda seen: _streamed(seen) >= expected)

    assert _streamed(frames) == expected
    for frame in frames:
        assert any(note.code == "osc_sender_unverified" for note in frame.quality) == (
            info.device_type == DeviceType.NEUROSITY_CROWN
        )
    assert {
        (r.preset, r.descriptor_key, r.reason) for r in adapter.refused_rows
    } == EXPECTED_REFUSED.get(info.device_type, frozenset())


def test_uncalibrated_motion_stays_out_of_a_real_shimmer_replay(tmp_path: Path) -> None:
    """Gyro ADC counts cannot be delivered as angular velocity or leak into EDA."""
    info = DEVICE_CATALOG[DeviceType.SHIMMER3_GSR_PLUS]
    descr = BoardShim.get_board_descr(info.board_id, 0)
    rows = tuple(descr["gyro_channels"])
    assert rows and "gyro_channels" not in CATALOGUED_ROW_CITATIONS[info.board_id]
    data = np.zeros((descr["num_rows"], 12))
    data[descr["timestamp_channel"]] = 100 + np.arange(12) / descr["sampling_rate"]
    data[list(rows)] = 12345.0
    data[descr["eda_channels"][0]] = 4.25
    data[descr["marker_channel"], -1] = 7.0
    path = tmp_path / "shimmer-motion.csv"
    DataFilter.write_file(data, str(path), "w")
    frames: list[SignalFrame] = []
    adapter = BrainFlowAdapter(info, playback=BrainFlowPlayback({0: path}))
    adapter.connect()
    try:
        adapter.start_stream(frames.append)
        assert _eventually(lambda: sum(f.sample_count for f in list(frames)) >= 12)
    finally:
        adapter.disconnect()
    assert _streamed(frames) == EXPECTED_STREAMS[info.device_type]
    assert [
        (r.preset, r.rows, r.reason)
        for r in adapter.refused_rows
        if r.descriptor_key == "gyro_channels"
    ] == [(0, rows, RAW_COUNTS_UNCALIBRATED)]
    assert [v for f in frames for v in signal_frame_channels(f)[0]] == [4.25] * 12
    assert [v for f in frames for v in signal_frame_channels(f)[1]] == [0.0] * 11 + [7.0]


# --- Shimmer3 writes 0 uS when it has no conductance to report -------------------------------


def _shimmer_eda_marks(
    tmp_path: Path, eda: Callable[[int], np.ndarray]
) -> list[tuple[float, bool]]:
    """Replay a Shimmer3 recording with ``eda(samples)`` on its EDA row.

    Returns each EDA sample with whether its frame marks the EDA channel ``not_reported``.
    """
    info = DEVICE_CATALOG[DeviceType.SHIMMER3_GSR_PLUS]
    descr = BoardShim.get_board_descr(info.board_id, 0)
    samples = int(2.0 * descr["sampling_rate"])
    data = np.zeros((descr["num_rows"], samples))
    data[descr["timestamp_channel"]] = time.time() + np.arange(samples) / descr["sampling_rate"]
    data[descr["eda_channels"][0]] = eda(samples)
    path = tmp_path / "shimmer3.csv"
    DataFilter.write_file(data, str(path), "w")
    frames: list[SignalFrame] = []
    adapter = BrainFlowAdapter(info, playback=BrainFlowPlayback({0: path}))
    tail_polls = 0

    def count_tail_polls(_code: CodeType) -> None:
        nonlocal tail_polls
        if adapter.samples_received >= samples:
            tail_polls += 1

    adapter.connect()
    try:
        # Entering the second poll after the last sample proves the first
        # empty read completed without treating clean EOF as a transport loss.
        with at_entry(count_tail_polls, BoardShim.get_board_data.__code__, include_workers=True):
            adapter.start_stream(frames.append)
            assert _eventually(lambda: tail_polls >= 2)
    finally:
        adapter.disconnect()
    assert adapter.lost_reason is None
    assert sum(f.sample_count for f in frames) == adapter.samples_received == samples
    seen: list[tuple[float, bool]] = []
    for frame in frames:
        index = next(i for i, c in enumerate(frame.channels) if c.measure_id == "eda.conductance")
        marked = any(
            note.code == NOT_REPORTED and note.channel_index == index for note in frame.quality
        )
        seen.extend((float(v), marked) for v in signal_frame_channels(frame)[index])
    return seen


def test_a_shimmer3_eda_of_zero_is_marked_not_reported(tmp_path: Path) -> None:
    """0 uS is what the driver writes for an invalid range or a non-positive fit."""

    def half_zero(samples: int) -> np.ndarray:
        values = np.full(samples, 4.2)
        values[: samples // 2] = 0.0
        return values

    seen = _shimmer_eda_marks(tmp_path, half_zero)

    assert {value for value, _marked in seen} == {0.0, 4.2}
    assert all(marked for value, marked in seen if value == 0.0)


def test_a_positive_shimmer3_eda_is_never_marked(tmp_path: Path) -> None:
    """A real conductance reading streams unmarked."""
    seen = _shimmer_eda_marks(tmp_path, lambda samples: 1.5 + np.sin(np.arange(samples) / 9.0) ** 2)

    assert seen
    assert all(value > 0.0 for value, _marked in seen)
    assert not any(marked for _value, marked in seen)
