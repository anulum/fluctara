# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""BrainFlow SDK wrapper with graceful degradation when SDK not installed."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

try:
    from brainflow.board_shim import BoardShim, BrainFlowInputParams

    HAS_BRAINFLOW = True
except ImportError:
    HAS_BRAINFLOW = False

from fluctara.devices.catalog import DeviceInfo


class BrainFlowAdapter:
    def __init__(self, device_info: DeviceInfo):
        self._info = device_info
        self._board: BoardShim | None = None
        self._params: BrainFlowInputParams | None = None
        self._connected = False
        self._streaming = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._samples_received = 0

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def is_streaming(self) -> bool:
        return self._streaming

    @property
    def samples_received(self) -> int:
        return self._samples_received

    def connect(self, serial_port: str | None = None, mac_address: str | None = None) -> None:
        if not HAS_BRAINFLOW:
            raise RuntimeError(
                "brainflow not installed. Install with: pip install 'fluctara[devices]'"
            )
        self._params = BrainFlowInputParams()
        if serial_port:
            self._params.serial_port = serial_port
        if mac_address:
            self._params.mac_address = mac_address

        self._board = BoardShim(self._info.board_id, self._params)
        self._board.prepare_session()
        self._connected = True

    def disconnect(self) -> None:
        self.stop_stream()
        if self._board is not None and self._connected:
            self._board.release_session()
        self._connected = False
        self._board = None

    def start_stream(self, callback: Callable[[dict[str, Any]], None]) -> None:
        if not self._connected or self._board is None:
            raise RuntimeError("Not connected")
        self._board.start_stream()
        self._streaming = True
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._poll_loop, args=(callback,), daemon=True)
        self._thread.start()

    def stop_stream(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        if self._board is not None and self._streaming:
            self._board.stop_stream()
        self._streaming = False

    def _poll_loop(self, callback: Callable[[dict[str, Any]], None]) -> None:
        eeg_ch = list(self._info.eeg_channels)
        board = self._board
        assert board is not None
        while not self._stop_event.is_set():
            data = board.get_board_data()
            n_samples = data.shape[1] if data.ndim == 2 else 0
            if n_samples > 0:
                self._samples_received += n_samples
                channels = [data[ch].tolist() for ch in eeg_ch if ch < data.shape[0]]
                callback(
                    {
                        "eeg_channels": channels,
                        "sample_rate": self._info.sample_rate,
                        "timestamp": time.time(),
                    }
                )
            self._stop_event.wait(0.1)
