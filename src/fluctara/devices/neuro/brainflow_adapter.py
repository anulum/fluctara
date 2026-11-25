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

A transport failure while streaming (a USB or radio drop, or a board session released
underneath the adapter) ends the stream instead of leaving it frozen: the adapter marks
itself disconnected, records the reason and reports the loss once, so a closed loop never
keeps running on the last samples it received.
"""

from __future__ import annotations

import contextlib
import sys
import threading
import time
from collections.abc import Callable
from importlib.resources import files as resource_files
from importlib.resources.abc import Traversable
from uuid import uuid4

from fluctara.contracts.frames import SignalFrame
from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.errors import STREAM_LOST_TRANSPORT_ERROR, DeviceNotIntegratedError
from fluctara.devices.frames import SignalChannel, SignalFrameFactory

try:
    import brainflow.board_shim as board_shim
    from brainflow.board_shim import BoardShim, BrainFlowError, BrainFlowInputParams

    HAS_BRAINFLOW = True
except ImportError:
    HAS_BRAINFLOW = False

#: Errors a board's transport raises while streaming; each ends the stream as lost.
_TRANSPORT_ERRORS: tuple[type[Exception], ...] = (
    (BrainFlowError, OSError) if HAS_BRAINFLOW else (OSError,)
)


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
LossSink = Callable[[str], None]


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
        self._lost_reason: str | None = None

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

    @property
    def lost_reason(self) -> str | None:
        """Why the last stream ended on its own, or ``None`` while none has been lost."""
        return self._lost_reason

    @property
    def stream_id(self) -> str:
        """The ``stream_id`` every frame of this adapter carries."""
        return f"brainflow:{self._info.device_type.value}"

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
        self._lost_reason = None
        self._connected = True

    def disconnect(self) -> None:
        """Stop the stream, release the board session and forget the board.

        A board lost mid-stream may already be released by its transport, so releasing
        it is best effort; a board that was never lost releases normally and raises.
        """
        self.stop_stream()
        board = self._board
        if board is not None and self._connected:
            board.release_session()
        elif board is not None and self._lost_reason is not None:
            with contextlib.suppress(*_TRANSPORT_ERRORS):
                board.release_session()
        self._connected = False
        self._board = None

    def start_stream(self, callback: FrameSink, on_lost: LossSink | None = None) -> None:
        """Begin delivering canonical frames on a background polling thread.

        Parameters
        ----------
        callback:
            Receives every frame.
        on_lost:
            Called once, with the loss reason, when the board's transport fails while
            streaming. It runs on the polling thread after the adapter has marked itself
            disconnected. A failure that races a deliberate stop is still reported,
            because the transport did fail.

        Raises
        ------
        RuntimeError
            If called before a successful :meth:`connect`.
        BrainFlowError, OSError
            If the board's transport fails as the stream starts. The adapter is then lost
            (:attr:`lost_reason` is ``"transport_error"``); ``on_lost`` is not called,
            because the caller learns of the loss from the exception.
        """
        if not self._connected or self._board is None:
            raise RuntimeError("Not connected")
        try:
            self._board.start_stream()
        except _TRANSPORT_ERRORS:
            self._lost_reason = STREAM_LOST_TRANSPORT_ERROR
            self._connected = False
            raise
        self._streaming = True
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._poll_loop, args=(callback, on_lost), daemon=True
        )
        self._thread.start()

    def stop_stream(self) -> None:
        """Stop the polling thread (waiting up to 2 s) and the board's stream.

        Called from ``on_lost`` on the polling thread itself, it does not wait for that
        thread, which is already ending.
        """
        self._stop_event.set()
        if self._thread is not None:
            if self._thread is not threading.current_thread():
                self._thread.join(timeout=2.0)
            self._thread = None
        if self._board is not None and self._streaming:
            self._board.stop_stream()
        self._streaming = False

    def _mark_lost(self, reason: str, on_lost: LossSink | None) -> None:
        """End the stream as lost, record why, and report it to ``on_lost`` once."""
        self._lost_reason = reason
        self._connected = False
        self._streaming = False
        if on_lost is not None:
            on_lost(reason)

    def _poll_loop(self, callback: FrameSink, on_lost: LossSink | None) -> None:
        eeg_ch = list(self._info.eeg_channels)
        board = self._board
        assert board is not None
        while not self._stop_event.is_set():
            try:
                data = board.get_board_data()
            except _TRANSPORT_ERRORS:
                self._mark_lost(STREAM_LOST_TRANSPORT_ERROR, on_lost)
                return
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
            stream_id=self.stream_id,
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
