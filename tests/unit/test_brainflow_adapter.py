# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test BrainFlow Neuro Adapter
"""Unit tests for the BrainFlow EEG adapter (devices/neuro/brainflow_adapter).

Polling uses native serial and synthetic boards. Only the loader fault tests
substitute imports. SDK absence is exercised in test_brainflow_unavailable.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from importlib.resources.abc import Traversable
from pathlib import Path
from queue import Queue
from types import CodeType, ModuleType, SimpleNamespace
from typing import Any

import numpy as np
import pytest
from brainflow.board_shim import BoardShim, BrainFlowInputParams

from fluctara.contracts.frames import SignalFrame
from fluctara.devices.bench.session import synthetic_board_stand_in
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceCategory,
    DeviceInfo,
    DevicePath,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.errors import STREAM_LOST_TRANSPORT_ERROR
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro import brainflow_adapter
from tests.unit._device_events import at_entry
from tests.unit._module_copy import fresh_copy

#: A local BrainFlow path, which is what the adapter requires before it opens a board.
_LOCAL_PATH = DevicePath(
    DeviceTransport.BRAINFLOW_LOCAL,
    IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
    "Local installation with the device's dongle; pass its serial port.",
)


class _PreparationFailure:
    """Expose the delayed import failure of a driver that loads at prepare time."""

    def __init__(self, error: ImportError) -> None:
        self.error = error

    def prepare_session(self) -> None:
        """Propagate the missing native dependency."""
        raise self.error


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


@pytest.fixture
def serial_board() -> Iterator[tuple[brainflow_adapter.BrainFlowAdapter, int, BoardShim]]:
    """Attach the native FreeEEG32 driver to a local serial endpoint."""
    with ExitStack() as cleanup:
        master, slave = os.openpty()
        cleanup.callback(os.close, master)
        cleanup.callback(os.close, slave)
        info = DEVICE_CATALOG[DeviceType.FREEEEG32]
        params = BrainFlowInputParams()
        params.serial_port = os.ttyname(slave)
        board = BoardShim(info.board_id, params)
        adapter = brainflow_adapter.BrainFlowAdapter(info)
        adapter.connect(serial_port=params.serial_port)
        cleanup.callback(adapter.disconnect)
        yield adapter, master, board


@pytest.fixture
def native_session() -> Iterator[tuple[brainflow_adapter.BrainFlowAdapter, BoardShim]]:
    """Open a synthetic rehearsal and observe its session using both connection selectors."""
    info = DEVICE_CATALOG[DeviceType.OPENBCI_GANGLION]
    params = BrainFlowInputParams()
    params.serial_port = "ganglion-bench"
    params.mac_address = "AA:BB:CC:DD:EE:FF"
    # Check the actual dongle's selector rules before rehearsing on board -1.
    assert brainflow_adapter.BrainFlowAdapter(info).connection_layouts(
        params.serial_port, params.mac_address
    )
    rehearsal = synthetic_board_stand_in(info)
    adapter = brainflow_adapter.BrainFlowAdapter(rehearsal)
    board = BoardShim(rehearsal.board_id, params)
    assert not board.is_prepared()
    prepared: list[CodeType] = []
    prepare = BoardShim.prepare_session.__code__
    try:
        with at_entry(prepared.append, prepare):
            adapter.connect(serial_port=params.serial_port, mac_address=params.mac_address)
        assert prepared == [prepare]
        assert board.is_prepared()
        yield adapter, board
    finally:
        adapter.disconnect()
        if board.is_prepared():
            board.release_session()


class TestBrainFlowAdapter:
    """Lifecycle, import-fallback, and polling tests for BrainFlowAdapter."""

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
                    "BoardShim": BoardShim,
                    "BrainFlowError": RuntimeError,
                    "BrainFlowInputParams": BrainFlowInputParams,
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

        def _crashing_board_factory(
            _board_id: int, _params: BrainFlowInputParams
        ) -> _PreparationFailure:
            """Raise the simulated DLL import crash at the requested site."""
            if crash_site == "construction":
                raise crash
            return _PreparationFailure(crash)

        with _swap_attrs(
            brainflow_adapter,
            HAS_BRAINFLOW=True,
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

    def test_disconnect_stops_stream_and_releases(
        self, native_session: tuple[brainflow_adapter.BrainFlowAdapter, BoardShim]
    ) -> None:
        """An active disconnect stops the native stream before releasing its session."""
        adapter, board = native_session
        adapter.start_stream(lambda _frame: None)
        assert adapter.is_streaming
        calls: list[CodeType] = []
        stop = BoardShim.stop_stream.__code__
        release = BoardShim.release_session.__code__
        with at_entry(calls.append, stop, release):
            adapter.disconnect()
        assert calls == [stop, release]
        assert not board.is_prepared()
        assert adapter.is_connected is False
        assert adapter.is_streaming is False
        assert adapter._board is None

    def test_stop_stream_when_not_streaming(self) -> None:
        """Stopping an idle adapter succeeds without raising."""
        adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
        adapter.stop_stream()
        assert adapter.is_streaming is False

    def test_stop_stream_with_board_and_thread(
        self, native_session: tuple[brainflow_adapter.BrainFlowAdapter, BoardShim]
    ) -> None:
        """Stopping joins the poll worker and keeps the prepared session usable."""
        adapter, board = native_session
        adapter.start_stream(lambda _frame: None)
        poll_thread = adapter._thread
        assert poll_thread is not None and poll_thread.is_alive()
        stopped: list[CodeType] = []
        stop = BoardShim.stop_stream.__code__
        with at_entry(stopped.append, stop):
            adapter.stop_stream()
        assert not poll_thread.is_alive()
        assert stopped == [stop]
        assert adapter._thread is None
        assert adapter.is_streaming is False
        assert board.is_prepared()
        received = threading.Event()
        adapter.start_stream(lambda _frame: received.set())
        assert received.wait(timeout=10)

    def test_start_stream_raises_when_not_connected(self) -> None:
        """Starting a stream prior to connect() raises RuntimeError."""
        adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
        with pytest.raises(RuntimeError, match="Not connected"):
            adapter.start_stream(lambda _frame: None)

    def test_connect_with_both_selectors(
        self, native_session: tuple[brainflow_adapter.BrainFlowAdapter, BoardShim]
    ) -> None:
        """BrainFlow keys the prepared session by the serial port and MAC address together."""
        adapter, board = native_session
        assert adapter.is_connected
        assert board.is_prepared()
        adapter.disconnect()
        assert not board.is_prepared()

    def test_start_stream_and_poll_loop(
        self, serial_board: tuple[brainflow_adapter.BrainFlowAdapter, int, BoardShim]
    ) -> None:
        """Decode ten signed samples per electrode, independently of poll boundaries."""
        adapter, master, board = serial_board
        frames: Queue[SignalFrame] = Queue()
        # The first packet aligns the decoder. A new header terminates each packet.
        packets = bytearray(b"\xa0\x00" + bytes(96) + b"\xc0\xa0")
        for sample in range(1, 11):
            packets.append(sample)
            for electrode in range(-16, 16):
                packets.extend((electrode * 100 + sample).to_bytes(3, "big", signed=True))
            packets.extend(b"\xc0\xa0")

        calls: list[CodeType] = []
        start, stop = BoardShim.start_stream.__code__, BoardShim.stop_stream.__code__
        with at_entry(calls.append, start, stop):
            adapter.start_stream(frames.put)
            board.insert_marker(42.0)
            assert os.write(master, packets) == len(packets)
            blocks = []
            count = 0
            while count < 10:
                frame = frames.get(timeout=10)
                assert frame.frame_type == "signal"
                assert frame.source.simulated is False
                assert [channel.measure_id for channel in frame.channels] == [
                    "eeg.potential"
                ] * 32 + ["event.marker"]
                assert frame.sample_count > 0
                blocks.append(signal_frame_channels(frame))
                count += frame.sample_count
            adapter.stop_stream()
        assert calls == [start, stop]
        assert frames.empty()
        assert count == adapter.samples_received == 10
        decoded = np.concatenate(blocks, axis=1)
        scale = 2.5 / 8 * 1e6 / (2**23 - 1)
        expected = (np.arange(-16, 16)[:, None] * 100 + np.arange(1, 11)) * scale
        np.testing.assert_allclose(decoded[:32], expected, rtol=1e-6)
        np.testing.assert_array_equal(decoded[32], [42.0] + [0.0] * 9)

        # A custom catalogue can select two EEG rows even without an SDK descriptor.
        custom = brainflow_adapter.BrainFlowAdapter(_make_info(board_id=999, eeg_channels=(0, 1)))
        (stream,) = custom.replay_streams()
        projected = custom.build_frame(stream, decoded, arrival_ns=1)
        assert projected.frame_type == "signal"
        assert projected.source.simulated is False
        assert projected.sample_count == 10
        assert len(projected.channels) == 2
        np.testing.assert_allclose(signal_frame_channels(projected), expected[:2], rtol=1e-6)

    def test_poll_loop_no_samples(
        self, serial_board: tuple[brainflow_adapter.BrainFlowAdapter, int, BoardShim]
    ) -> None:
        """Two completed empty reads must leave the stream live and emit no frame."""
        adapter, _, _ = serial_board
        frames: list[SignalFrame] = []
        empty_reads = threading.Event()
        count = 0

        def read(_code: CodeType, _offset: int, block: Any) -> None:
            nonlocal count
            if threading.current_thread() is adapter._thread and block.shape[1] == 0:
                count += 1
                if count >= 2:
                    empty_reads.set()

        monitor = sys.monitoring
        tool = next(i for i in (3, 4) if monitor.get_tool(i) is None)
        monitor.use_tool_id(tool, "empty serial reads")
        try:
            monitor.register_callback(tool, monitor.events.PY_RETURN, read)
            monitor.set_local_events(
                tool, BoardShim.get_board_data.__code__, monitor.events.PY_RETURN
            )
            calls: list[CodeType] = []
            start, stop = BoardShim.start_stream.__code__, BoardShim.stop_stream.__code__
            with at_entry(calls.append, start, stop):
                adapter.start_stream(frames.append)
                assert empty_reads.wait(timeout=10)
                assert adapter.is_streaming
                adapter.stop_stream()
        finally:
            monitor.clear_tool_id(tool)
            monitor.free_tool_id(tool)
        assert calls == [start, stop]
        assert adapter.samples_received == 0
        assert frames == []

    def test_session_loss_after_first_block(
        self, native_session: tuple[brainflow_adapter.BrainFlowAdapter, BoardShim]
    ) -> None:
        """Loss after a successful read delivers that block and reports the next failure once."""
        adapter, board = native_session
        losses: Queue[str] = Queue()
        frames: list[SignalFrame] = []

        def release(_preset: str, _data: Any, _arrival: int) -> None:
            board.release_session()

        adapter.start_stream(frames.append, on_lost=losses.put, on_chunk=release)
        assert losses.get(timeout=10) == STREAM_LOST_TRANSPORT_ERROR
        assert not adapter.is_connected and not adapter.is_streaming
        assert adapter.lost_reason == STREAM_LOST_TRANSPORT_ERROR
        adapter.disconnect()
        assert losses.empty()
        assert len(frames) == 1
        assert frames[0].source.simulated is True
        assert frames[0].sample_count == adapter.samples_received > 0
        assert not board.is_prepared()
