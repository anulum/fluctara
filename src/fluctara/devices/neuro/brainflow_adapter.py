# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Brainflow Adapter
"""BrainFlow SDK wrapper with graceful degradation when SDK not installed.

A device is opened only when the catalogue records a local BrainFlow path for it. Without
that guard a device whose catalogue entry carries no board — ``board_id`` ``-1`` — would open
BrainFlow's synthetic board and stream generated samples under that device's name.
"""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable
from importlib.resources import files as resource_files
from importlib.resources.abc import Traversable
from uuid import uuid4

from fluctara.contracts.frames import SignalFrame
from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.errors import DeviceNotIntegratedError
from fluctara.devices.frames import SignalChannel, SignalFrameFactory

try:
    import brainflow.board_shim as board_shim
    from brainflow.board_shim import BoardShim, BrainFlowInputParams

    HAS_BRAINFLOW = True
except ImportError:
    HAS_BRAINFLOW = False


def _brainflow_package_files(_module: str) -> Traversable:
    """Resolve BrainFlow's native libraries from its package on Python 3.11."""
    return resource_files("brainflow")


if HAS_BRAINFLOW and sys.version_info < (3, 12):
    # BrainFlow 5.23 passes a module name to files(); Python 3.11 accepts only
    # packages, then BrainFlow falls back to pkg_resources (removed in
    # setuptools 82). Keep the workaround scoped to its three DLL loaders.
    import brainflow.data_filter as data_filter
    import brainflow.ml_model as ml_model

    for _module in (board_shim, data_filter, ml_model):
        _module.files = _brainflow_package_files

FrameSink = Callable[[SignalFrame], None]


class BrainFlowAdapter:
    """A catalogued EEG board read through BrainFlow, delivered as canonical frames."""

    def __init__(self, device_info: DeviceInfo):
        """Prepare an unconnected, non-streaming adapter for ``device_info``."""
        self._info = device_info
        self._board: BoardShim | None = None
        self._params: BrainFlowInputParams | None = None
        self._connected = False
        self._streaming = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._samples_received = 0
        self._session = 0
        self._frame_factory = self._new_frame_factory()
        self._sequence = 0

    @property
    def is_connected(self) -> bool:
        """Whether the board session is open."""
        return self._connected

    @property
    def is_streaming(self) -> bool:
        """Whether the board is streaming."""
        return self._streaming

    @property
    def samples_received(self) -> int:
        """Number of EEG samples polled from the board so far."""
        return self._samples_received

    def connect(self, serial_port: str | None = None, mac_address: str | None = None) -> None:
        """Open the catalogued BrainFlow board for this device.

        Raises
        ------
        DeviceNotIntegratedError
            If the catalogue records no local BrainFlow path for the device. BrainFlow reads
            board ``-1`` as its synthetic board, so opening one here would answer with
            generated samples under the device's name.
        RuntimeError
            If the BrainFlow SDK is absent or unusable in this environment.
        """
        if not self._info.server_connectable:
            raise DeviceNotIntegratedError(self._info)
        if not HAS_BRAINFLOW:
            raise RuntimeError(
                "brainflow not installed. Install with: pip install 'fluctara[devices]'"
            )
        self._params = BrainFlowInputParams()
        if serial_port:
            self._params.serial_port = serial_port
        if mac_address:
            self._params.mac_address = mac_address

        try:
            self._board = BoardShim(self._info.board_id, self._params)
            self._board.prepare_session()
        except ImportError as exc:
            # An importable BrainFlow can still fail while loading native
            # libraries. Keep the adapter fail-closed without hiding genuine
            # BrainFlowError device failures.
            self._board = None
            raise RuntimeError(f"brainflow unusable in this environment: {exc}") from exc
        self._session += 1
        self._frame_factory = self._new_frame_factory()
        self._sequence = 0
        self._connected = True

    def disconnect(self) -> None:
        """Stop the stream, release the board session and forget the board."""
        self.stop_stream()
        if self._board is not None and self._connected:
            self._board.release_session()
        self._connected = False
        self._board = None

    def start_stream(self, callback: FrameSink) -> None:
        """Begin delivering canonical frames on a background polling thread.

        Raises
        ------
        RuntimeError
            If called before a successful :meth:`connect`.
        """
        if not self._connected or self._board is None:
            raise RuntimeError("Not connected")
        self._board.start_stream()
        self._streaming = True
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._poll_loop, args=(callback,), daemon=True)
        self._thread.start()

    def stop_stream(self) -> None:
        """Stop the polling thread (waiting up to 2 s) and the board's stream."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        if self._board is not None and self._streaming:
            self._board.stop_stream()
        self._streaming = False

    def _poll_loop(self, callback: FrameSink) -> None:
        eeg_ch = list(self._info.eeg_channels)
        board = self._board
        assert board is not None
        while not self._stop_event.is_set():
            data = board.get_board_data()
            n_samples = data.shape[1] if data.ndim == 2 else 0
            if n_samples > 0:
                self._samples_received += n_samples
                channels = [data[ch].tolist() for ch in eeg_ch if ch < data.shape[0]]
                factory = self._frame_factory
                if channels and factory is not None:
                    self._sequence += 1
                    callback(
                        factory.build(
                            channels,
                            ticks=time.monotonic_ns(),
                            sequence=self._sequence,
                        )
                    )
            self._stop_event.wait(0.1)

    def _new_frame_factory(self) -> SignalFrameFactory | None:
        if not self._info.eeg_channels:
            return None
        return SignalFrameFactory(
            stream_id=f"brainflow:{self._info.device_type.value}",
            source_id=f"brainflow:{self._info.device_type.value}",
            source_kind="brainflow.eeg",
            channels=[
                SignalChannel(
                    channel_id=f"eeg.channel.{channel}",
                    measure_id="eeg.potential",
                    unit_ucum="uV",
                )
                for channel in self._info.eeg_channels
            ],
            sample_rate_hz=self._info.sample_rate,
            epoch_id=f"brainflow-session-{self._session}-{uuid4().hex}",
            simulated=False,
            model=self._info.display_name,
        )
