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
from pathlib import Path
from types import MappingProxyType
from typing import Any

import numpy as np
import pytest
from brainflow.board_shim import BoardIds, BoardShim
from brainflow.data_filter import DataFilter

from fluctara.contracts.frames import SignalFrame
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.errors import BrainFlowVersionUnauditedError
from fluctara.devices.neuro import brainflow_adapter
from fluctara.devices.neuro.brainflow_adapter import (
    AUDITED_BRAINFLOW_COMMIT,
    AUDITED_BRAINFLOW_VERSION,
    BRAINFLOW_VERSION_UNAUDITED,
    CATALOGUED_ROW_CITATIONS,
    INSTALLED_BRAINFLOW_VERSION,
    LIBRARY_CODE,
    RAW_COUNTS_UNCALIBRATED,
    VENDOR_STATEMENT,
    BrainFlowAdapter,
    BrainFlowPlayback,
    UnitCitation,
    describe_brainflow_presets,
    parse_brainflow_descriptor,
    read_installed_brainflow_version,
)

WAIT_S = 15.0
REPO = Path(__file__).parents[2]

#: The generic descriptor keys in the adapter's order (the first key to list a row takes it),
#: with the unit each streamed in before the audit. The audit found every catalogued row in
#: this unit, so no catalogued stream changes.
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

#: What each catalogued board streams, as (measure, unit), across every preset.
EXPECTED_STREAMS: Mapping[DeviceType, frozenset[tuple[str, str]]] = {
    DeviceType.OPENBCI_CYTON: frozenset(
        {("eeg.potential", "uV"), ("imu.acceleration", "g"), ("event.marker", "1")}
    ),
    DeviceType.OPENBCI_CYTON_DAISY: frozenset(
        {("eeg.potential", "uV"), ("imu.acceleration", "g"), ("event.marker", "1")}
    ),
    DeviceType.OPENBCI_GANGLION: frozenset(
        {
            ("eeg.potential", "uV"),
            ("imu.acceleration", "g"),
            ("electrode.impedance", "kOhm"),
            ("event.marker", "1"),
        }
    ),
    DeviceType.MUSE_2: frozenset(
        {
            ("eeg.potential", "uV"),
            ("imu.acceleration", "g"),
            ("imu.angular_velocity", "deg/s"),
            ("ppg.optical", "1"),
            ("event.marker", "1"),
        }
    ),
    DeviceType.MUSE_S: frozenset(
        {
            ("eeg.potential", "uV"),
            ("imu.acceleration", "g"),
            ("imu.angular_velocity", "deg/s"),
            ("ppg.optical", "1"),
            ("event.marker", "1"),
        }
    ),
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
}

CATALOGUED = sorted(
    (info for info in DEVICE_CATALOG.values() if info.brainflow_connectable),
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


def test_every_catalogued_brainflow_board_has_an_audited_table() -> None:
    """A board added to the catalogue without an audit fails here before it can stream."""
    assert {info.board_id for info in CATALOGUED} == set(CATALOGUED_ROW_CITATIONS)
    assert {info.device_type for info in CATALOGUED} == set(EXPECTED_STREAMS)


@pytest.mark.parametrize("info", CATALOGUED, ids=lambda info: info.device_type.value)
def test_every_row_a_catalogued_board_declares_is_cited_in_its_old_unit(info: Any) -> None:
    """Each generic row of each preset has a citation, and it proves the unit it streamed in."""
    citations = CATALOGUED_ROW_CITATIONS[info.board_id]
    generic = dict(GENERIC_UNITS)
    for preset in _presets(info.board_id):
        descr = BoardShim.get_board_descr(info.board_id, preset)
        for key in _contributing_keys(descr):
            assert key in citations, (info.device_type, preset, key)
            assert citations[key].unit_ucum == generic[key], (info.device_type, key)
    layouts = describe_brainflow_presets(info.board_id)
    assert layouts
    assert [r for layout in layouts for r in layout.refused] == []


@pytest.mark.parametrize("info", CATALOGUED, ids=lambda info: info.device_type.value)
def test_every_citation_names_its_kind_and_source(info: Any) -> None:
    """Library code is cited by commit and file:line; a vendor statement by URL and quote."""
    line = re.compile(r"\w+\.(?:cpp|h):\d+")
    for key, citation in CATALOGUED_ROW_CITATIONS[info.board_id].items():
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


def test_only_the_crown_eeg_rests_on_a_vendor_statement() -> None:
    """The weaker kind is visible: the Crown's microvolts are Neurosity's statement."""
    vendor = {
        (board_id, key)
        for board_id, citations in CATALOGUED_ROW_CITATIONS.items()
        for key, citation in citations.items()
        if citation.kind == VENDOR_STATEMENT
    }
    crown = CATALOGUED_ROW_CITATIONS[BoardIds.CROWN_BOARD.value]["eeg_channels"]
    assert vendor == {(BoardIds.CROWN_BOARD.value, "eeg_channels")}
    assert crown.claim is not None
    assert "Microvolt readings" in crown.claim


#: Every file that pins BrainFlow, found by content. A new lock that pins it must be added here
#: (and pin the audited version), so no install path can escape the gate.
BRAINFLOW_PINNING_FILES = frozenset(
    {
        "requirements-ci-py3.11.txt",
        "requirements-ci-py3.12.txt",
        "requirements-ci-py3.13.txt",
        "requirements-ci-browser-py3.12.txt",
        "requirements-ci-sphinx-py3.12.txt",
        "docs/trust/sbom/requirements-runtime-py3.12.txt",
    }
)
_NOT_SOURCE = frozenset({"node_modules", "target", "dist", "build", "__pycache__", "site"})


def _brainflow_pins() -> dict[str, list[str]]:
    """Every ``brainflow==`` pin in the repository's text files, by repository path."""
    pins: dict[str, list[str]] = {}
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


def test_the_installed_version_is_read_from_the_distribution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reader reports the distribution's version, or None without BrainFlow."""

    def missing(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    assert read_installed_brainflow_version() == importlib.metadata.version("brainflow")
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "5.23.0")
    assert read_installed_brainflow_version() == "5.23.0"
    monkeypatch.setattr(importlib.metadata, "version", missing)
    assert read_installed_brainflow_version() is None


@pytest.mark.parametrize("info", CATALOGUED, ids=lambda info: info.device_type.value)
def test_an_unaudited_brainflow_refuses_every_catalogued_board(info: Any) -> None:
    """Under another BrainFlow release no audited row streams, and the board is never opened."""
    descr = BoardShim.get_board_descr(info.board_id, 0)

    assert describe_brainflow_presets(info.board_id, installed_version="5.23.0") == []
    assert (
        parse_brainflow_descriptor(0, descr, board_id=info.board_id, installed_version="5.23.0")
        is None
    )
    adapter = BrainFlowAdapter(info, installed_version="5.23.0")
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


def test_a_missing_brainflow_is_named_in_the_refusal() -> None:
    """With no BrainFlow distribution at all the refusal says so."""
    adapter = BrainFlowAdapter(DEVICE_CATALOG[DeviceType.OPENBCI_CYTON], installed_version=None)

    with pytest.raises(BrainFlowVersionUnauditedError, match="no BrainFlow is installed"):
        adapter.connect()


def test_an_unaudited_brainflow_leaves_unlisted_boards_on_the_generic_table() -> None:
    """Only the audited boards depend on the audited release."""
    assert describe_brainflow_presets(BoardIds.SYNTHETIC_BOARD.value, installed_version="5.23.0")


# --- An uncited row is refused --------------------------------------------------------------


def test_an_uncited_generic_row_of_a_catalogued_board_is_refused_as_raw_counts() -> None:
    """A generic key the audit never cited does not stream on a catalogued board."""
    cyton = BoardIds.CYTON_BOARD.value
    real = BoardShim.get_board_descr(cyton, 0)
    spare = real["other_channels"][0]
    descr = {**real, "eda_channels": [spare]}

    audited = parse_brainflow_descriptor(0, descr, board_id=cyton)
    unaudited = parse_brainflow_descriptor(0, descr, board_id=None)
    before = parse_brainflow_descriptor(0, real, board_id=cyton)

    assert audited is not None
    assert unaudited is not None
    assert before is not None
    assert [(r.descriptor_key, r.rows, r.reason) for r in audited.refused] == [
        ("eda_channels", (spare,), RAW_COUNTS_UNCALIBRATED)
    ]
    assert RAW_COUNTS_UNCALIBRATED == "raw_counts_uncalibrated"
    assert (audited.row_indices, audited.channels) == (before.row_indices, before.channels)
    # A board the catalogue does not list keeps the generic table.
    assert spare in unaudited.row_indices
    assert unaudited.refused == ()


def test_a_cited_row_streams_in_the_unit_its_citation_proves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The citation, not the generic table, sets a catalogued row's unit."""
    cyton = BoardIds.CYTON_BOARD.value
    cited = dict(CATALOGUED_ROW_CITATIONS)
    cited[cyton] = MappingProxyType(
        {
            **CATALOGUED_ROW_CITATIONS[cyton],
            "accel_channels": UnitCitation("m/s2", LIBRARY_CODE, "a driver scaling to m/s2"),
        }
    )
    monkeypatch.setattr(brainflow_adapter, "CATALOGUED_ROW_CITATIONS", cited)
    descr = BoardShim.get_board_descr(cyton, 0)

    layout = parse_brainflow_descriptor(0, descr, board_id=cyton)

    assert layout is not None
    units = {
        row: channel.unit_ucum
        for row, channel in zip(layout.row_indices, layout.channels, strict=True)
    }
    assert {units[row] for row in descr["accel_channels"]} == {"m/s2"}
    assert {units[row] for row in descr["eeg_channels"]} == {"uV"}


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
    assert adapter.refused_rows == ()


def test_a_withdrawn_citation_keeps_its_rows_out_of_a_real_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the gyro citation, a Muse 2 replay streams everything but the gyro rows."""
    muse = DEVICE_CATALOG[DeviceType.MUSE_2]
    withdrawn = dict(CATALOGUED_ROW_CITATIONS)
    withdrawn[muse.board_id] = MappingProxyType(
        {k: v for k, v in CATALOGUED_ROW_CITATIONS[muse.board_id].items() if k != "gyro_channels"}
    )
    monkeypatch.setattr(brainflow_adapter, "CATALOGUED_ROW_CITATIONS", withdrawn)
    expected = EXPECTED_STREAMS[DeviceType.MUSE_2] - {("imu.angular_velocity", "deg/s")}
    gyro = BoardShim.get_board_descr(muse.board_id, 1)["gyro_channels"]

    adapter, frames = _replay(muse, tmp_path, lambda seen: _streamed(seen) >= expected)

    assert _streamed(frames) == expected
    assert [(r.preset, r.descriptor_key, r.rows, r.reason) for r in adapter.refused_rows] == [
        (1, "gyro_channels", tuple(gyro), RAW_COUNTS_UNCALIBRATED)
    ]
