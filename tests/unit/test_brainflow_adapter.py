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

import time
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
    def test_connect_raises_without_brainflow(self) -> None:
        from fluctara.devices.neuro import brainflow_adapter
        from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter

        original = brainflow_adapter.HAS_BRAINFLOW
        try:
            brainflow_adapter.HAS_BRAINFLOW = False
            adapter = BrainFlowAdapter(_make_info())
            with pytest.raises(RuntimeError, match="brainflow not installed"):
                adapter.connect()
        finally:
            brainflow_adapter.HAS_BRAINFLOW = original

    @pytest.mark.parametrize("crash_site", ["construction", "prepare_session"])
    def test_connect_degrades_import_crash_inside_brainflow(self, crash_site: Any) -> None:
        # brainflow lazily imports pkg_resources in its DLL-loader singletons
        # (BoardShim.__init__ AND BoardControllerDLL.__init__ reached from
        # prepare_session) and setuptools >= 81 no longer ships it — an
        # importable brainflow can still blow up at either site. The adapter
        # must keep its contract (RuntimeError), not leak ModuleNotFoundError.
        from fluctara.devices.neuro import brainflow_adapter

        _brainflow_adapter_any: Any = brainflow_adapter

        crash = ModuleNotFoundError("No module named 'pkg_resources'")
        if crash_site == "construction":
            mock_board_cls = MagicMock(side_effect=crash)
        else:
            mock_board_instance = MagicMock()
            mock_board_instance.prepare_session.side_effect = crash
            mock_board_cls = MagicMock(return_value=mock_board_instance)
        original_has = brainflow_adapter.HAS_BRAINFLOW
        original_params = getattr(brainflow_adapter, "BrainFlowInputParams", None)
        original_board = getattr(brainflow_adapter, "BoardShim", None)
        try:
            brainflow_adapter.HAS_BRAINFLOW = True
            _brainflow_adapter_any.BrainFlowInputParams = MagicMock()
            _brainflow_adapter_any.BoardShim = mock_board_cls

            adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
            with pytest.raises(RuntimeError, match="brainflow unusable"):
                adapter.connect()
            assert adapter.is_connected is False
            assert adapter._board is None
        finally:
            brainflow_adapter.HAS_BRAINFLOW = original_has
            if original_params is not None:
                _brainflow_adapter_any.BrainFlowInputParams = original_params
            if original_board is not None:
                _brainflow_adapter_any.BoardShim = original_board

    def test_initial_properties(self) -> None:
        from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter

        adapter = BrainFlowAdapter(_make_info())
        assert adapter.is_connected is False
        assert adapter.is_streaming is False
        assert adapter.samples_received == 0

    def test_disconnect_when_not_connected(self) -> None:
        from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter

        adapter = BrainFlowAdapter(_make_info())
        # disconnect should not raise even when not connected
        adapter.disconnect()
        assert adapter.is_connected is False
        assert adapter._board is None

    def test_disconnect_stops_stream_and_releases(self) -> None:
        from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter

        adapter = BrainFlowAdapter(_make_info())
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
        from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter

        adapter = BrainFlowAdapter(_make_info())
        # stop_stream should not raise
        adapter.stop_stream()
        assert adapter.is_streaming is False

    def test_stop_stream_with_board_and_thread(self) -> None:
        from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter

        adapter = BrainFlowAdapter(_make_info())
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
        from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter

        adapter = BrainFlowAdapter(_make_info())
        with pytest.raises(RuntimeError, match="Not connected"):
            adapter.start_stream(lambda d: None)

    def test_connect_with_mocked_brainflow(self) -> None:
        from fluctara.devices.neuro import brainflow_adapter

        _brainflow_adapter_any: Any = brainflow_adapter

        mock_params_cls = MagicMock()
        mock_params_instance = MagicMock()
        mock_params_cls.return_value = mock_params_instance

        mock_board_cls = MagicMock()
        mock_board_instance = MagicMock()
        mock_board_cls.return_value = mock_board_instance

        original_has = brainflow_adapter.HAS_BRAINFLOW
        original_params = getattr(brainflow_adapter, "BrainFlowInputParams", None)
        original_board = getattr(brainflow_adapter, "BoardShim", None)

        try:
            brainflow_adapter.HAS_BRAINFLOW = True
            _brainflow_adapter_any.BrainFlowInputParams = mock_params_cls
            _brainflow_adapter_any.BoardShim = mock_board_cls

            adapter = brainflow_adapter.BrainFlowAdapter(_make_info())
            adapter.connect(serial_port="/dev/ttyUSB0", mac_address="AA:BB:CC:DD:EE:FF")

            assert adapter.is_connected is True
            assert mock_params_instance.serial_port is not None
            mock_board_instance.prepare_session.assert_called_once()
        finally:
            brainflow_adapter.HAS_BRAINFLOW = original_has
            if original_params is not None:
                _brainflow_adapter_any.BrainFlowInputParams = original_params
            if original_board is not None:
                _brainflow_adapter_any.BoardShim = original_board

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
