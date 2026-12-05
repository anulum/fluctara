# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Brainflow Adapter
"""BrainFlow SDK wrapper with multi-modal descriptors, adaptive polling and hardware timestamps.

A device is opened only on a user-local runtime (never on the hosted production service) and
only when the catalogue records a local BrainFlow path for it. Without that guard a device
whose catalogue entry carries no board — ``board_id`` ``-1`` — would open BrainFlow's
synthetic board and stream generated samples under that device's name.

Multi-modal boards expose EEG, PPG, EDA, skin temperature, accelerometer, gyroscope and
marker channels across one or more BrainFlow presets, together with BrainFlow's
``timestamp_channel``. Each emitted canonical :class:`~fluctara.contracts.frames.SignalFrame`
retains host-monotonic receipt time alongside hardware ``source_timestamp_ns`` and measured
``clock_drift_ns`` extensions.

A transport failure while streaming (a USB or radio drop, or a board session released
underneath the adapter) ends the stream instead of leaving it frozen: the adapter marks
itself disconnected, records the reason and reports the loss once, so a closed loop never
keeps running on the last samples it received.
"""

from __future__ import annotations

import contextlib
import logging
import math
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from importlib.resources import files as resource_files
from importlib.resources.abc import Traversable
from typing import Any
from uuid import uuid4

from fluctara.config import local_hardware_transports_enabled
from fluctara.contracts.frames import QualityAnnotation, QualitySeverity, SignalFrame
from fluctara.devices.catalog import DeviceInfo
from fluctara.devices.errors import (
    STREAM_LOST_TRANSPORT_ERROR,
    DeviceNotIntegratedError,
    LocalHardwareRuntimeRequiredError,
)
from fluctara.devices.frames import SignalChannel, SignalFrameFactory

try:
    import brainflow.board_shim as board_shim
    from brainflow.board_shim import BoardShim, BrainFlowError, BrainFlowInputParams

    HAS_BRAINFLOW = True
except ImportError:
    HAS_BRAINFLOW = False

logger = logging.getLogger(__name__)

#: Errors a board's transport raises while streaming; each ends the stream as lost.
_TRANSPORT_ERRORS: tuple[type[Exception], ...] = (
    (BrainFlowError, OSError) if HAS_BRAINFLOW else (OSError,)
)

#: Minimum permitted adaptive poll interval (4 ms) to bound CPU wakeups.
MIN_POLL_INTERVAL_S = 0.004
#: Maximum permitted poll interval (250 ms).
MAX_POLL_INTERVAL_S = 0.250
#: Sample-rate threshold at or above which the low-latency poll interval applies.
HIGH_RATE_THRESHOLD_HZ = 250.0
#: Default adaptive poll interval (6 ms, inside 4–8 ms) when ``sampling_rate >= 250 Hz``.
HIGH_RATE_DEFAULT_POLL_S = 0.006
#: Default poll interval when no positive sample rate is declared.
FALLBACK_POLL_INTERVAL_S = 0.050

#: BrainFlow board-descriptor keys mapped to canonical channel metadata.
_BRAINFLOW_MODALITIES: tuple[tuple[str, str, str, str], ...] = (
    ("eeg_channels", "eeg", "eeg.potential", "uV"),
    ("ppg_channels", "ppg", "ppg.optical", "1"),
    ("eda_channels", "eda", "eda.conductance", "uS"),
    ("temperature_channels", "temperature", "skin.temperature", "Cel"),
    ("accel_channels", "accel", "imu.acceleration", "g"),
    ("gyro_channels", "gyro", "imu.angular_velocity", "deg/s"),
    ("marker_channel", "marker", "event.marker", "1"),
)

_PRESET_LABELS: dict[int, str] = {
    0: "default",
    1: "auxiliary",
    2: "ancillary",
}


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
ChunkSink = Callable[[str, Any, int], None]
"""Receives ``(preset_label, board_block, arrival_ns)`` for every block a frame is built from."""


@dataclass(frozen=True)
class BrainFlowPresetLayout:
    """Resolved channel layout for one BrainFlow board preset.

    Attributes
    ----------
    preset : int
        BrainFlow preset index (``0`` default, ``1`` auxiliary, ``2`` ancillary).
    preset_label : str
        Stable human-readable preset tag used in secondary stream identifiers.
    sample_rate_hz : float
        Nominal sampling rate reported by BrainFlow for this preset.
    row_indices : tuple[int, ...]
        Data matrix row indices mapped into canonical signal channels.
    channels : tuple[SignalChannel, ...]
        Canonical channel descriptors corresponding one-to-one with ``row_indices``.
    modalities : tuple[str, ...]
        Unique modality tags carried by this preset (e.g. ``"eeg"``, ``"ppg"``, ``"accel"``).
    timestamp_channel : int | None
        Row index of BrainFlow's hardware/driver timestamp channel, if declared.
    """

    preset: int
    preset_label: str
    sample_rate_hz: float
    row_indices: tuple[int, ...]
    channels: tuple[SignalChannel, ...]
    modalities: tuple[str, ...]
    timestamp_channel: int | None


@dataclass
class _PresetStreamState:
    """Mutable per-preset framing and clock-drift state for one active board session."""

    layout: BrainFlowPresetLayout
    stream_id: str
    factory: SignalFrameFactory
    sequence: int = 0
    anchor_source_ns: int | None = None
    anchor_monotonic_ns: int | None = None
    last_source_ts_ns: int | None = None


def default_poll_interval_s(sample_rate_hz: float) -> float:
    """Return the bounded adaptive poll interval in seconds for ``sample_rate_hz``.

    Boards sampling at ``>= 250 Hz`` default to ``6 ms`` (inside the ``4–8 ms``
    low-latency band); slower boards scale proportionally within ``[8 ms, 50 ms]``.
    """
    if not math.isfinite(sample_rate_hz) or sample_rate_hz <= 0.0:
        return FALLBACK_POLL_INTERVAL_S
    if sample_rate_hz >= HIGH_RATE_THRESHOLD_HZ:
        return HIGH_RATE_DEFAULT_POLL_S
    return round(max(0.008, min(FALLBACK_POLL_INTERVAL_S, 2.0 / sample_rate_hz)), 4)


def _extract_channel_rows(raw: object) -> list[int]:
    """Normalise a scalar or sequence BrainFlow descriptor entry to non-negative row indices."""
    if isinstance(raw, int) and not isinstance(raw, bool):
        return [raw] if raw >= 0 else []
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        return [
            idx for idx in raw if isinstance(idx, int) and not isinstance(idx, bool) and idx >= 0
        ]
    return []


def parse_brainflow_descriptor(
    preset: int,
    descr: Mapping[str, Any],
    fallback_rate_hz: float = 0.0,
) -> BrainFlowPresetLayout | None:
    """Convert one BrainFlow board descriptor mapping into a :class:`BrainFlowPresetLayout`."""
    raw_rate = descr.get("sampling_rate", fallback_rate_hz)
    rate_hz = (
        float(raw_rate)
        if isinstance(raw_rate, (int, float))
        and not isinstance(raw_rate, bool)
        and math.isfinite(float(raw_rate))
        and float(raw_rate) > 0.0
        else fallback_rate_hz
    )
    if rate_hz <= 0.0:
        return None

    row_indices: list[int] = []
    channels: list[SignalChannel] = []
    modalities: list[str] = []
    seen_rows: set[int] = set()
    for descr_key, modality, measure_id, unit_ucum in _BRAINFLOW_MODALITIES:
        rows = _extract_channel_rows(descr.get(descr_key))
        added_any = False
        for row in rows:
            if row in seen_rows:
                continue
            seen_rows.add(row)
            row_indices.append(row)
            channels.append(
                SignalChannel(
                    channel_id=f"{modality}.channel.{row}",
                    measure_id=measure_id,
                    unit_ucum=unit_ucum,
                )
            )
            added_any = True
        if added_any:
            modalities.append(modality)

    if not row_indices:
        return None

    ts_rows = _extract_channel_rows(descr.get("timestamp_channel"))
    timestamp_channel = ts_rows[0] if ts_rows else None
    return BrainFlowPresetLayout(
        preset=preset,
        preset_label=_PRESET_LABELS.get(preset, f"preset_{preset}"),
        sample_rate_hz=rate_hz,
        row_indices=tuple(row_indices),
        channels=tuple(channels),
        modalities=tuple(modalities),
        timestamp_channel=timestamp_channel,
    )


def describe_brainflow_presets(
    board_id: int,
    *,
    fallback_rate_hz: float = 0.0,
) -> list[BrainFlowPresetLayout]:
    """Query BrainFlow dynamically for every distinct-modality preset of ``board_id``.

    Preset ``0`` (default) is always retained when present. Additional presets
    (auxiliary / ancillary) are included whenever they introduce at least one
    modality not already covered by an earlier preset, so boards such as Muse 2/S
    and EmotiBit stream all native modalities while boards whose default preset is
    already complete (such as ``SYNTHETIC_BOARD``) do not emit duplicate streams.
    """
    if not HAS_BRAINFLOW:
        return []
    raw_presets: list[int] = [0]
    try:
        candidate = BoardShim.get_board_presets(board_id)
        if isinstance(candidate, Sequence) and not isinstance(candidate, (str, bytes)):
            ints = [int(p) for p in candidate if isinstance(p, int) and not isinstance(p, bool)]
            raw_presets = sorted(set(ints or [0]), key=lambda p: (0 if p == 0 else 1, p))
    except Exception as exc:
        logger.warning("BrainFlow preset discovery failed for board_id=%s: %s", board_id, exc)

    layouts: list[BrainFlowPresetLayout] = []
    covered_modalities: set[str] = set()
    for preset in raw_presets:
        try:
            descr = BoardShim.get_board_descr(board_id, preset)
        except Exception as exc:
            logger.warning(
                "BrainFlow descriptor lookup failed for board_id=%s preset=%s: %s",
                board_id,
                preset,
                exc,
            )
            continue
        if not isinstance(descr, Mapping):
            continue
        layout = parse_brainflow_descriptor(preset, descr, fallback_rate_hz)
        if layout is None:
            continue
        new_modalities = set(layout.modalities) - covered_modalities
        if preset == 0 or new_modalities:
            layouts.append(layout)
            covered_modalities.update(layout.modalities)
    return layouts


class BrainFlowAdapter:
    """A catalogued BrainFlow board delivered as multi-modal canonical frames."""

    def __init__(self, device_info: DeviceInfo, *, poll_interval_s: float | None = None) -> None:
        """Prepare an unconnected, non-streaming adapter for ``device_info``.

        Parameters
        ----------
        device_info
            Catalogue entry describing the BrainFlow board.
        poll_interval_s
            Optional explicit poll interval in seconds within
            ``[MIN_POLL_INTERVAL_S, MAX_POLL_INTERVAL_S]`` (``4–250 ms``). When
            omitted, the interval adapts to the board's sampling rate (``6 ms`` at
            ``>= 250 Hz``).

        Raises
        ------
        ValueError
            If ``poll_interval_s`` is non-finite or outside ``[0.004, 0.250]`` seconds.
        """
        if poll_interval_s is not None and (
            isinstance(poll_interval_s, bool)
            or not math.isfinite(poll_interval_s)
            or not (MIN_POLL_INTERVAL_S <= poll_interval_s <= MAX_POLL_INTERVAL_S)
        ):
            raise ValueError(
                f"poll_interval_s must be finite and within "
                f"[{MIN_POLL_INTERVAL_S}, {MAX_POLL_INTERVAL_S}] seconds"
            )
        self._info = device_info
        self._configured_poll_interval_s = poll_interval_s
        self._active_poll_interval_s = (
            poll_interval_s
            if poll_interval_s is not None
            else default_poll_interval_s(float(device_info.sample_rate))
        )
        self._board: BoardShim | None = None
        self._params: BrainFlowInputParams | None = None
        self._connected = False
        self._streaming = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._samples_received = 0
        self._short_frame_drops = 0
        self._session = 0
        self._lost_reason: str | None = None
        self._preset_streams: list[_PresetStreamState] = self._fallback_preset_streams()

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
        """Number of samples polled from the board across active presets so far."""
        return self._samples_received

    @property
    def short_frame_drops(self) -> int:
        """Number of non-empty board reads dropped because row count was below the preset layout."""
        return self._short_frame_drops

    @property
    def lost_reason(self) -> str | None:
        """Why the last stream ended on its own, or ``None`` while none has been lost."""
        return self._lost_reason

    @property
    def poll_interval_s(self) -> float:
        """Return the active polling interval in seconds."""
        return self._active_poll_interval_s

    @property
    def stream_id(self) -> str:
        """The primary ``stream_id`` every default-preset frame of this adapter carries."""
        return f"brainflow:{self._info.device_type.value}"

    @property
    def stream_ids(self) -> tuple[str, ...]:
        """Return every ``stream_id`` emitted by this adapter across its active presets."""
        if not self._preset_streams:
            return (self.stream_id,)
        return tuple(state.stream_id for state in self._preset_streams)

    @property
    def active_modalities(self) -> tuple[str, ...]:
        """Return the sorted unique signal modalities discovered for this adapter."""
        mods = {m for state in self._preset_streams for m in state.layout.modalities}
        return tuple(sorted(mods))

    def connect(self, serial_port: str | None = None, mac_address: str | None = None) -> None:
        """Open the catalogued BrainFlow board for this device on a user-local runtime.

        Raises
        ------
        DeviceNotIntegratedError
            If the catalogue records no local BrainFlow path for the device. BrainFlow reads
            board ``-1`` as its synthetic board, so opening one here would answer with
            generated samples under the device's name.
        LocalHardwareRuntimeRequiredError
            If the process runs under the hosted production profile where local hardware
            transports are disabled.
        RuntimeError
            If the BrainFlow SDK is absent or unusable in this environment.
        """
        if not self._info.brainflow_connectable:
            raise DeviceNotIntegratedError(self._info)
        if not local_hardware_transports_enabled():
            raise LocalHardwareRuntimeRequiredError()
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
        self._preset_streams = self._build_preset_streams()
        max_rate = max(
            (state.layout.sample_rate_hz for state in self._preset_streams),
            default=float(self._info.sample_rate),
        )
        self._active_poll_interval_s = (
            self._configured_poll_interval_s
            if self._configured_poll_interval_s is not None
            else default_poll_interval_s(max_rate)
        )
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

    def start_stream(
        self,
        callback: FrameSink,
        on_lost: LossSink | None = None,
        *,
        on_chunk: ChunkSink | None = None,
    ) -> None:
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
        on_chunk:
            Optional bench recorder hook. Receives the preset label, the raw BrainFlow
            block and its host arrival time for every block a frame is built from,
            just before that frame reaches ``callback``.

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
            target=self._poll_loop, args=(callback, on_lost, on_chunk), daemon=True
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

    def _build_timestamp_extensions(
        self,
        state: _PresetStreamState,
        data: Any,
        arrival_ns: int,
    ) -> tuple[dict[str, Any], list[QualityAnnotation]]:
        """Extract hardware ``source_timestamp_ns`` and measured ``clock_drift_ns``."""
        ts_ch = state.layout.timestamp_channel
        if ts_ch is None or ts_ch >= data.shape[0]:
            return {}, []
        ts_row = data[ts_ch]
        first_s = float(ts_row[0])
        last_s = float(ts_row[-1])
        if not (
            math.isfinite(first_s) and math.isfinite(last_s) and first_s >= 0.0 and last_s >= 0.0
        ):
            return {}, [
                QualityAnnotation(
                    code="source_timestamp_invalid",
                    severity=QualitySeverity.WARNING,
                    channel_index=None,
                    detail="BrainFlow timestamp channel contained a non-finite or negative value",
                )
            ]
        src_first_ns = int(round(first_s * 1_000_000_000))
        src_last_ns = int(round(last_s * 1_000_000_000))
        quality: list[QualityAnnotation] = []
        if state.last_source_ts_ns is not None and src_last_ns < state.last_source_ts_ns:
            quality.append(
                QualityAnnotation(
                    code="source_timestamp_non_monotonic",
                    severity=QualitySeverity.WARNING,
                    channel_index=None,
                    detail="BrainFlow hardware timestamp regressed relative to previous frame",
                )
            )
        if state.anchor_source_ns is None or state.anchor_monotonic_ns is None:
            state.anchor_source_ns = src_last_ns
            state.anchor_monotonic_ns = arrival_ns
            drift_ns = 0
        else:
            drift_ns = (src_last_ns - state.anchor_source_ns) - (
                arrival_ns - state.anchor_monotonic_ns
            )
        state.last_source_ts_ns = src_last_ns
        return (
            {
                "source_timestamp_ns": src_last_ns,
                "source_timestamp_first_ns": src_first_ns,
                "arrival_monotonic_ns": arrival_ns,
                "clock_drift_ns": drift_ns,
                "timestamp_channel_index": ts_ch,
            },
            quality,
        )

    def build_frame(self, state: _PresetStreamState, data: Any, arrival_ns: int) -> SignalFrame:
        """Build the next canonical frame of one preset stream from a BrainFlow block.

        The live poll loop and recorded-session replay both build frames here, so a
        replayed block yields the same decoded content as the live one.

        Parameters
        ----------
        state
            A preset stream of this adapter, from the live session or from
            :meth:`replay_streams`; its frame sequence advances by one.
        data
            BrainFlow board block, rows by samples, with at least the preset's rows.
        arrival_ns
            Host monotonic receive time of the block in nanoseconds.

        Returns
        -------
        SignalFrame
            The canonical frame with hardware timestamp extensions where available.
        """
        channels = [data[ch].tolist() for ch in state.layout.row_indices]
        extensions, quality = self._build_timestamp_extensions(state, data, arrival_ns)
        state.sequence += 1
        return state.factory.build(
            channels,
            ticks=arrival_ns,
            sequence=state.sequence,
            quality=quality,
            extensions=extensions,
        )

    def replay_streams(self) -> list[_PresetStreamState]:
        """Resolve fresh preset streams for this board without opening it.

        Used by recorded-session replay, which feeds recorded blocks to
        :meth:`build_frame` in their recorded order.

        Returns
        -------
        list
            One stream per preset, each with its frame sequence at zero.
        """
        return self._build_preset_streams()

    def _poll_loop(
        self,
        callback: FrameSink,
        on_lost: LossSink | None,
        on_chunk: ChunkSink | None = None,
    ) -> None:
        board = self._board
        assert board is not None
        streams = list(self._preset_streams)
        poll_s = self._active_poll_interval_s
        while not self._stop_event.is_set():
            for state in streams:
                try:
                    data = (
                        board.get_board_data()
                        if state.layout.preset == 0
                        else board.get_board_data(preset=state.layout.preset)
                    )
                except _TRANSPORT_ERRORS:
                    self._mark_lost(STREAM_LOST_TRANSPORT_ERROR, on_lost)
                    return
                n_samples = data.shape[1] if data.ndim == 2 else 0
                if n_samples <= 0:
                    continue
                if data.shape[0] <= max(state.layout.row_indices):
                    self._short_frame_drops += 1
                    logger.warning(
                        "Dropped short BrainFlow frame on %s preset=%s: rows=%s required>%s",
                        state.stream_id,
                        state.layout.preset,
                        data.shape[0],
                        max(state.layout.row_indices),
                    )
                    continue
                self._samples_received += n_samples
                arrival_ns = time.monotonic_ns()
                if on_chunk is not None:
                    on_chunk(state.layout.preset_label, data, arrival_ns)
                callback(self.build_frame(state, data, arrival_ns))
            self._stop_event.wait(poll_s)

    def _fallback_preset_streams(self) -> list[_PresetStreamState]:
        """Build a default EEG-only preset layout from catalogue metadata before connect()."""
        if not self._info.eeg_channels or self._info.sample_rate <= 0:
            return []
        layout = BrainFlowPresetLayout(
            preset=0,
            preset_label="default",
            sample_rate_hz=float(self._info.sample_rate),
            row_indices=tuple(self._info.eeg_channels),
            channels=tuple(
                SignalChannel(
                    channel_id=f"eeg.channel.{ch}",
                    measure_id="eeg.potential",
                    unit_ucum="uV",
                )
                for ch in self._info.eeg_channels
            ),
            modalities=("eeg",),
            timestamp_channel=None,
        )
        return [self._make_preset_state(layout)]

    def _build_preset_streams(self) -> list[_PresetStreamState]:
        """Resolve dynamic BrainFlow multi-modal presets, falling back to catalogue EEG rows."""
        layouts = describe_brainflow_presets(
            self._info.board_id,
            fallback_rate_hz=float(self._info.sample_rate),
        )
        if not layouts:
            return self._fallback_preset_streams()
        return [self._make_preset_state(layout) for layout in layouts]

    def _make_preset_state(self, layout: BrainFlowPresetLayout) -> _PresetStreamState:
        stream_id = (
            self.stream_id if layout.preset == 0 else f"{self.stream_id}:{layout.preset_label}"
        )
        source_kind = "brainflow.eeg" if layout.modalities == ("eeg",) else "brainflow.multimodal"
        factory = SignalFrameFactory(
            stream_id=stream_id,
            source_id=f"brainflow:{self._info.device_type.value}",
            source_kind=source_kind,
            channels=layout.channels,
            sample_rate_hz=layout.sample_rate_hz,
            epoch_id=f"brainflow-session-{self._session}-{layout.preset_label}-{uuid4().hex}",
            simulated=False,
            model=self._info.display_name,
        )
        return _PresetStreamState(layout=layout, stream_id=stream_id, factory=factory)
