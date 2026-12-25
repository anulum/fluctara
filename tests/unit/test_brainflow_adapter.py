# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test BrainFlow Neuro Adapter
"""Unit tests for the BrainFlow EEG adapter (devices/neuro/brainflow_adapter).

The BrainFlow SDK and board hardware are unavailable in CI, so the adapter's
board interaction is exercised by swapping the module-level HAS_BRAINFLOW flag
and BoardShim/BrainFlowInputParams symbols for deterministic typed board stubs.
"""

from __future__ import annotations

import importlib.util
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.resources.abc import Traversable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import numpy as np
import pytest

from fluctara.devices.catalog import (
    DeviceCategory,
    DeviceInfo,
    DevicePath,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.neuro import brainflow_adapter
from tests.unit._module_copy import fresh_copy

#: A local BrainFlow path, which is what the adapter requires before it opens a board.
_LOCAL_PATH = DevicePath(
    DeviceTransport.BRAINFLOW_LOCAL,
    IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
    "Local installation with the device's dongle; pass its serial port.",
)


@dataclass
class _StubInputParams:
    """Typed parameter container matching BrainFlowInputParams fields used by the adapter."""

    serial_port: str = ""
    mac_address: str = ""
    file: str = ""
    file_aux: str = ""
    file_anc: str = ""
    master_board: int = -1


class _StubBoardShim:
    """Deterministic board-shim double recording lifecycle calls and serving fixed blocks."""

    def __init__(
        self,
        board_id: int = 0,
        params: _StubInputParams | None = None,
        *,
        data_block: np.ndarray | None = None,
        prepare_error: BaseException | None = None,
    ) -> None:
        """Initialise board counters and optional fault/data configuration."""
        self.board_id = board_id
        self.params = params
        self._data_block = data_block if data_block is not None else np.empty((0,), dtype=float)
        self._prepare_error = prepare_error
        self.prepare_calls = 0
        self.release_calls = 0
        self.start_calls = 0
        self.stop_calls = 0

    def prepare_session(self) -> None:
        """Record session preparation or raise the configured import/transport error."""
        self.prepare_calls += 1
        if self._prepare_error is not None:
            raise self._prepare_error

    def release_session(self) -> None:
        """Record session release."""
        self.release_calls += 1

    def start_stream(self) -> None:
        """Record stream start."""
        self.start_calls += 1

    def stop_stream(self) -> None:
        """Record stream stop."""
        self.stop_calls += 1

    def get_board_data(self, preset: int | None = None) -> np.ndarray:
        """Return the configured deterministic board block."""
        _ = preset
        return self._data_block


@contextmanager
def _swap_attrs(target: object, **overrides: object) -> Iterator[None]:
    """Temporarily replace existing module or object attributes and restore them on exit."""
    saved = {name: getattr(target, name) for name in overrides}
    for name, value in overrides.items():
        setattr(target, name, value)
    try:
        yield
    finally:
        for name, value in saved.items():
            setattr(target, name, value)


def _make_info(dtype: DeviceType = DeviceType.OPENBCI_CYTON, **kw: object) -> DeviceInfo:
    """Construct a local-BrainFlow ``DeviceInfo`` fixture with overridable fields."""
    defaults: dict[str, Any] = {
        "device_type": dtype,
        "category": DeviceCategory.EEG,
        "board_id": 0,
        "sample_rate": 250,
        "eeg_channels": (1, 2, 3, 4),
        "display_name": "Test Device",
        "paths": (_LOCAL_PATH,),
    }
    defaults.update(kw)
    return DeviceInfo(**defaults)


def _connect_stub_adapter(
    board: _StubBoardShim,
    *,
    info: DeviceInfo | None = None,
) -> brainflow_adapter.BrainFlowAdapter:
    """Connect a BrainFlowAdapter through the public ``connect()`` lifecycle with a stub board."""

    def _board_factory(_board_id: int, _params: _StubInputParams) -> _StubBoardShim:
        """Return the caller-supplied stub board instance."""
        return board

    adapter = brainflow_adapter.BrainFlowAdapter(info or _make_info())
    with _swap_attrs(
        brainflow_adapter,
        HAS_BRAINFLOW=True,
        BrainFlowInputParams=_StubInputParams,
        BoardShim=_board_factory,
    ):
        adapter.connect(serial_port="COM7")
    return adapter


# ===================================================================
# 1. BrainFlowAdapter
# ===================================================================


class TestBrainFlowAdapter:
    """Lifecycle, import-fallback, and polling tests for BrainFlowAdapter."""

    def test_connect_raises_without_brainflow(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Absent brainflow degrades HAS_BRAINFLOW to False at import and refuses connect()."""
        copy = fresh_copy(
            brainflow_adapter,
            monkeypatch,
            modules={"brainflow": None, "brainflow.board_shim": None},
        )
        assert copy.HAS_BRAINFLOW is False
        transport_errors = copy._TRANSPORT_ERRORS
        assert transport_errors == (OSError,)
        assert copy.describe_brainflow_presets(0) == []
        with pytest.raises(RuntimeError, match="brainflow not installed"):
            copy.BrainFlowAdapter(_make_info()).connect()

        with _swap_attrs(brainflow_adapter, HAS_BRAINFLOW=False):
            adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
            with pytest.raises(RuntimeError, match="brainflow not installed"):
                adapter.connect()

    @pytest.mark.parametrize("crash_site", ["construction", "prepare_session"])
    def test_connect_degrades_import_crash_inside_brainflow(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        crash_site: str,
    ) -> None:
        """DLL loader import crashes degrade to RuntimeError and Python 3.11 patches files()."""
        # brainflow lazily imports pkg_resources in its DLL-loader singletons
        # (BoardShim.__init__ AND BoardControllerDLL.__init__ reached from
        # prepare_session) and setuptools >= 81 no longer ships it — an
        # importable brainflow can still blow up at either site. The adapter
        # must keep its contract (RuntimeError), not leak ModuleNotFoundError.
        if crash_site == "construction":
            pkg_dir = tmp_path / "brainflow"
            pkg_dir.mkdir()
            init_file = pkg_dir / "__init__.py"
            init_file.write_text("", encoding="utf-8")
            spec = importlib.util.spec_from_file_location(
                "brainflow",
                init_file,
                submodule_search_locations=[str(pkg_dir)],
            )
            assert spec is not None
            fake_pkg = importlib.util.module_from_spec(spec)
            fake_shim = ModuleType("brainflow.board_shim")
            fake_shim.__dict__.update(
                {
                    "BoardIds": SimpleNamespace(PLAYBACK_FILE_BOARD=SimpleNamespace(value=-3)),
                    "BoardShim": _StubBoardShim,
                    "BrainFlowError": RuntimeError,
                    "BrainFlowInputParams": _StubInputParams,
                }
            )
            fake_filter = ModuleType("brainflow.data_filter")
            fake_ml = ModuleType("brainflow.ml_model")
            with (
                _swap_attrs(sys, version_info=(3, 11, 9, "final", 0)),
                monkeypatch.context() as py311_mp,
            ):
                py311_copy = fresh_copy(
                    brainflow_adapter,
                    py311_mp,
                    modules={
                        "brainflow": fake_pkg,
                        "brainflow.board_shim": fake_shim,
                        "brainflow.data_filter": fake_filter,
                        "brainflow.ml_model": fake_ml,
                    },
                )
                assert py311_copy.HAS_BRAINFLOW is True
                package_files: Callable[[str], Traversable] = py311_copy._brainflow_package_files
                assert fake_shim.__dict__["files"] is package_files
                assert fake_filter.__dict__["files"] is package_files
                assert fake_ml.__dict__["files"] is package_files
                py311_mp.setitem(sys.modules, "brainflow", fake_pkg)
                resolved = package_files("brainflow.board_shim")
                assert Path(str(resolved)) == pkg_dir
                assert resolved.joinpath("__init__.py").is_file()

        crash = ModuleNotFoundError("No module named 'pkg_resources'")

        def _crashing_board_factory(board_id: int, params: _StubInputParams) -> _StubBoardShim:
            """Raise the simulated DLL import crash at the requested site."""
            if crash_site == "construction":
                raise crash
            return _StubBoardShim(board_id, params, prepare_error=crash)

        with _swap_attrs(
            brainflow_adapter,
            HAS_BRAINFLOW=True,
            BrainFlowInputParams=_StubInputParams,
            BoardShim=_crashing_board_factory,
        ):
            adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
            with pytest.raises(RuntimeError, match="brainflow unusable"):
                adapter.connect(serial_port="COM7")
            assert adapter.is_connected is False
            assert adapter._board is None

    def test_initial_properties(self) -> None:
        """Fresh BrainFlowAdapter starts disconnected, idle, and with zero received samples."""
        adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
        assert adapter.is_connected is False
        assert adapter.is_streaming is False
        assert adapter.samples_received == 0

    def test_disconnect_when_not_connected(self) -> None:
        """Disconnecting an unconnected adapter is a safe no-op."""
        adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
        adapter.disconnect()
        assert adapter.is_connected is False
        assert adapter._board is None

    def test_disconnect_stops_stream_and_releases(self) -> None:
        """Disconnecting an active session stops streaming and releases the board handle."""
        board = _StubBoardShim()
        adapter = _connect_stub_adapter(board)
        adapter.start_stream(lambda _frame: None)

        adapter.disconnect()
        assert adapter.is_connected is False
        assert adapter.is_streaming is False
        assert adapter._board is None
        assert board.stop_calls == 1
        assert board.release_calls == 1

    def test_stop_stream_when_not_streaming(self) -> None:
        """Stopping an idle adapter succeeds without raising."""
        adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
        adapter.stop_stream()
        assert adapter.is_streaming is False

    def test_stop_stream_with_board_and_thread(self) -> None:
        """Stopping an active stream joins the real poll thread and stops the board stream."""
        board = _StubBoardShim()
        adapter = _connect_stub_adapter(board)
        adapter.start_stream(lambda _frame: None)
        poll_thread = adapter._thread
        assert poll_thread is not None

        adapter.stop_stream()
        assert not poll_thread.is_alive()
        assert board.stop_calls == 1
        assert adapter._thread is None
        assert adapter.is_streaming is False
        adapter.disconnect()

    def test_start_stream_raises_when_not_connected(self) -> None:
        """Starting a stream prior to connect() raises RuntimeError."""
        adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
        with pytest.raises(RuntimeError, match="Not connected"):
            adapter.start_stream(lambda _frame: None)

    def test_connect_with_stub_brainflow(self) -> None:
        """Connecting forwards serial port and MAC address parameters and prepares the session."""
        created_params: list[_StubInputParams] = []
        created_boards: list[_StubBoardShim] = []

        def _params_factory() -> _StubInputParams:
            """Create and record a parameter container."""
            params = _StubInputParams()
            created_params.append(params)
            return params

        def _board_factory(board_id: int, params: _StubInputParams) -> _StubBoardShim:
            """Create and record a stub board instance."""
            board = _StubBoardShim(board_id, params)
            created_boards.append(board)
            return board

        with _swap_attrs(
            brainflow_adapter,
            HAS_BRAINFLOW=True,
            BrainFlowInputParams=_params_factory,
            BoardShim=_board_factory,
        ):
            adapter = brainflow_adapter.BrainFlowAdapter(
                _make_info(DeviceType.OPENBCI_GANGLION, board_id=1)
            )
            adapter.connect(serial_port="/dev/ttyUSB0", mac_address="AA:BB:CC:DD:EE:FF")

        assert adapter.is_connected is True
        assert len(created_params) == 1
        assert created_params[0].serial_port == "/dev/ttyUSB0"
        assert created_params[0].mac_address == "AA:BB:CC:DD:EE:FF"
        assert len(created_boards) == 1
        assert created_boards[0].prepare_calls == 1
        adapter.disconnect()

    def test_start_stream_and_poll_loop(self) -> None:
        """Starting a stream launches the poll loop and emits canonical signal frames."""
        info = _make_info(board_id=999, eeg_channels=(0, 1))
        data_array = np.ones((4, 10), dtype=np.float64)
        board = _StubBoardShim(data_block=data_array)
        adapter = _connect_stub_adapter(board, info=info)

        received: list[Any] = []
        got_frame = threading.Event()

        def _on_frame(frame: Any) -> None:
            """Capture emitted frames and signal arrival."""
            received.append(frame)
            got_frame.set()

        adapter.start_stream(_on_frame)
        assert got_frame.wait(timeout=2.0)
        adapter.stop_stream()
        adapter.disconnect()

        assert board.start_calls == 1
        assert board.stop_calls == 1
        assert len(received) > 0
        assert received[0].frame_type == "signal"
        assert received[0].source.simulated is False
        assert received[0].sample_count == 10
        assert len(received[0].channels) == 2
        assert adapter.samples_received > 0

    def test_poll_loop_no_samples(self) -> None:
        """When the board returns empty data, the callback is not invoked."""
        info = _make_info(board_id=999, eeg_channels=(0, 1))
        board = _StubBoardShim(data_block=np.array([], dtype=np.float64))
        adapter = _connect_stub_adapter(board, info=info)

        received: list[Any] = []
        adapter.start_stream(received.append)
        time.sleep(0.15)
        adapter.stop_stream()
        adapter.disconnect()

        assert board.start_calls == 1
        assert board.stop_calls == 1
        assert received == []
