# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test BrainFlow Neuro Adapter
"""Unit tests for the BrainFlow EEG adapter (devices/neuro/brainflow_adapter).

The BrainFlow SDK and board hardware are unavailable in CI, so the adapter's
board interaction is fault-injected by swapping the module-level HAS_BRAINFLOW
flag and BoardShim/BrainFlowInputParams symbols for mocks.
"""

from __future__ import annotations

import importlib.util
import sys
import time
from collections.abc import Callable
from importlib.resources.abc import Traversable
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import MagicMock, Mock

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


def _make_info(dtype: DeviceType = DeviceType.OPENBCI_CYTON, **kw: object) -> DeviceInfo:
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

        monkeypatch.setattr(brainflow_adapter, "HAS_BRAINFLOW", False)
        adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
        with pytest.raises(RuntimeError, match="brainflow not installed"):
            adapter.connect()

    @pytest.mark.parametrize("crash_site", ["construction", "prepare_session"])
    def test_connect_degrades_import_crash_inside_brainflow(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        crash_site: Any,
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
                    "BoardIds": MagicMock(),
                    "BoardShim": MagicMock(),
                    "BrainFlowError": RuntimeError,
                    "BrainFlowInputParams": MagicMock(),
                }
            )
            fake_filter = ModuleType("brainflow.data_filter")
            fake_ml = ModuleType("brainflow.ml_model")
            with monkeypatch.context() as py311_mp:
                py311_mp.setattr(sys, "version_info", (3, 11, 9, "final", 0))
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
        if crash_site == "construction":
            mock_board_cls = MagicMock(side_effect=crash)
        else:
            mock_board_instance = MagicMock()
            mock_board_instance.prepare_session.side_effect = crash
            mock_board_cls = MagicMock(return_value=mock_board_instance)

        monkeypatch.setattr(brainflow_adapter, "HAS_BRAINFLOW", True)
        monkeypatch.setattr(brainflow_adapter, "BrainFlowInputParams", MagicMock(), raising=False)
        monkeypatch.setattr(brainflow_adapter, "BoardShim", mock_board_cls, raising=False)

        adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
        with pytest.raises(RuntimeError, match="brainflow unusable"):
            adapter.connect()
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
        # disconnect should not raise even when not connected
        adapter.disconnect()
        assert adapter.is_connected is False
        assert adapter._board is None

    def test_disconnect_stops_stream_and_releases(self) -> None:
        """Disconnecting an active session stops streaming and releases the board handle."""
        adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
        mock_board = MagicMock()
        adapter._board = mock_board
        adapter._connected = True
        adapter._streaming = True
        adapter._stop_event.clear()

        adapter.disconnect()
        assert adapter.is_connected is False
        assert adapter._board is None
        mock_board.release_session.assert_called_once()

    def test_stop_stream_when_not_streaming(self) -> None:
        """Stopping an idle adapter succeeds without raising."""
        adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
        # stop_stream should not raise
        adapter.stop_stream()
        assert adapter.is_streaming is False

    def test_stop_stream_with_board_and_thread(self) -> None:
        """Stopping an active stream joins the poll thread and stops the board stream."""
        adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
        mock_board = MagicMock()
        adapter._board = mock_board
        adapter._streaming = True
        mock_thread = MagicMock()
        adapter._thread = mock_thread

        adapter.stop_stream()
        mock_thread.join.assert_called_once_with(timeout=2.0)
        mock_board.stop_stream.assert_called_once()
        assert adapter._thread is None
        assert adapter.is_streaming is False

    def test_start_stream_raises_when_not_connected(self) -> None:
        """Starting a stream prior to connect() raises RuntimeError."""
        adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
        with pytest.raises(RuntimeError, match="Not connected"):
            adapter.start_stream(lambda d: None)

    def test_connect_with_mocked_brainflow(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Connecting forwards serial port and MAC address parameters and prepares the session."""
        mock_params_cls = MagicMock()
        mock_params_instance = MagicMock()
        mock_params_cls.return_value = mock_params_instance

        mock_board_cls = MagicMock()
        mock_board_instance = MagicMock()
        mock_board_cls.return_value = mock_board_instance

        monkeypatch.setattr(brainflow_adapter, "HAS_BRAINFLOW", True)
        monkeypatch.setattr(
            brainflow_adapter, "BrainFlowInputParams", mock_params_cls, raising=False
        )
        monkeypatch.setattr(brainflow_adapter, "BoardShim", mock_board_cls, raising=False)

        adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
        adapter.connect(serial_port="/dev/ttyUSB0", mac_address="AA:BB:CC:DD:EE:FF")

        assert adapter.is_connected is True
        assert mock_params_instance.serial_port is not None
        mock_board_instance.prepare_session.assert_called_once()

    def test_start_stream_and_poll_loop(self) -> None:
        """Test start_stream launches a thread that calls _poll_loop."""
        import numpy as np

        from fluctara.devices.neuro import brainflow_adapter

        info = _make_info(eeg_channels=(0, 1))
        adapter = brainflow_adapter.BrainFlowAdapter(info)

        mock_board = MagicMock()
        data_array = np.random.randn(4, 10)
        mock_board.get_board_data = MagicMock(return_value=data_array)
        mock_board.start_stream = MagicMock()
        mock_board.stop_stream = MagicMock()

        adapter._board = mock_board
        adapter._connected = True

        received = []
        adapter.start_stream(lambda d: received.append(d))
        time.sleep(0.3)
        adapter.stop_stream()

        assert len(received) > 0
        assert received[0].frame_type == "signal"
        assert received[0].source.simulated is False
        assert received[0].sample_count == 10
        assert len(received[0].channels) == 2
        assert adapter.samples_received > 0

    def test_poll_loop_no_samples(self) -> None:
        """When board returns empty data, callback should not fire for that iteration."""
        import numpy as np

        from fluctara.devices.neuro import brainflow_adapter

        info = _make_info(eeg_channels=(0, 1))
        adapter = brainflow_adapter.BrainFlowAdapter(info)

        mock_board = MagicMock()
        empty_data = np.array([])
        mock_board.get_board_data = MagicMock(return_value=empty_data)
        mock_board.start_stream = MagicMock()
        mock_board.stop_stream = MagicMock()

        adapter._board = mock_board
        adapter._connected = True

        cb = Mock()
        adapter.start_stream(cb)
        time.sleep(0.25)
        adapter.stop_stream()

        # With 1-D empty array, ndim==1, so n_samples == 0, callback not called
        cb.assert_not_called()
