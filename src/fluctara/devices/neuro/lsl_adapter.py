# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL Adapter & Outbound Research Outlet
"""Lab Streaming Layer (LSL) inlet clock-sync adapter and outbound research outlet.

Ingests any local-network LSL stream — Muse via muse-lsl / BlueMuse, OpenBCI,
the Neurable MW75 through the Arctop streamer, and the wider LSL research
ecosystem — into canonical :class:`~fluctara.contracts.frames.SignalFrame`
values shared with BrainFlow and replay. ``pylsl`` wraps the native ``liblsl``
library; when either is missing the adapter degrades to the same "not
installed" contract as the BrainFlow path, so importing this module never fails.

Both inbound :class:`LslAdapter` and outbound :class:`LslStimulusOutlet` run
exclusively on a user-local runtime (self-hosted local install, desktop host or
local edge bridge) and refuse activation under the hosted production profile.

Inbound inlets poll every ``10 ms`` locally, periodically sample
``inlet.time_correction()`` (default every ``5 s``, bounded by
``min(0.1, stall_timeout / 4)`` seconds), convert remote LSL timestamps into
host-monotonic nanoseconds, and record the applied clock offset and residual
uncertainty in canonical frame provenance. A stream that dies or stalls past
its bound marks itself disconnected and reports the loss once. Outbound
:class:`LslStimulusOutlet` publishes synchronised ``FluctaraStimulus`` and
``FluctaraMetrics`` streams on the local LAN (no raw identity fields, though
``FluctaraMetrics`` carries biometric-derived ``coherence`` and
``order_parameter_r``; account-scoped callers must hold ``PUR-BIOMETRIC``).
"""

from __future__ import annotations

import contextlib
import math
import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from fluctara.config import local_hardware_transports_enabled
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.errors import (
    STREAM_LOST_STALLED,
    STREAM_LOST_TRANSPORT_ERROR,
    BiometricChoiceRequiredError,
    LocalHardwareRuntimeRequiredError,
)
from fluctara.devices.extras import INSTALL_DEVICE_PACKAGES
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.neuro.lsl_frames import (
    LslChunkClockState,
    LslChunkSink,
    build_lsl_chunk_frame,
)
from fluctara.devices.neuro.lsl_xml import (
    LslChannelSpec,
    LslStreamMetadata,
    default_lsl_channels,
    extract_lsl_stream_metadata,
    resolve_lsl_modality_and_unit,
)

if TYPE_CHECKING:
    import pylsl
else:
    try:
        import pylsl
    except ImportError, RuntimeError, OSError:
        # pylsl raises RuntimeError/OSError (not ImportError) when the native
        # liblsl shared library cannot be loaded, so catch broadly — an unusable
        # pylsl degrades to the same contract as "not installed".
        pylsl = None

HAS_PYLSL = pylsl is not None

DeviceSink = Callable[[SignalFrame], None]
LossSink = Callable[[str], None]

#: Errors an inlet raises when its source or transport fails; each ends the stream as lost.
_TRANSPORT_ERRORS: tuple[type[Exception], ...] = (
    (pylsl.util.LostError, pylsl.util.InternalError, OSError) if HAS_PYLSL else (OSError,)
)
#: Transient timeout errors raised when an LSL time-correction probe expires.
_TIME_CORRECTION_TIMEOUT_ERRORS: tuple[type[Exception], ...] = (
    (pylsl.util.TimeoutError, TimeoutError) if HAS_PYLSL else (TimeoutError,)
)

#: Default seconds to wait for a matching LSL stream to appear.
_DEFAULT_RESOLVE_TIMEOUT_S = 5.0
#: Seconds between inlet polls in the streaming loop.
_POLL_INTERVAL_S = 0.01
#: Non-blocking chunk pull — pacing is handled by the poll interval.
_PULL_TIMEOUT_S = 0.0
#: Default seconds a regular-rate stream may stay silent before it counts as stalled.
_DEFAULT_STALL_TIMEOUT_S = 2.0
#: Default interval in seconds between ``inlet.time_correction()`` samples.
DEFAULT_TIME_CORRECTION_INTERVAL_S = 5.0
#: Timeout in seconds for the initial ``inlet.time_correction()`` handshake on connect.
DEFAULT_TIME_CORRECTION_TIMEOUT_S = 2.0
#: Conservative floor on reported LSL clock-sync uncertainty (1 ms per liblsl specification).
MIN_CLOCK_UNCERTAINTY_NS = 1_000_000

#: Channel specification for the outbound ``FluctaraStimulus`` LSL stream.
STIMULUS_OUTLET_CHANNELS: tuple[tuple[str, str], ...] = (
    ("carrier_hz", "Hz"),
    ("beat_hz", "Hz"),
    ("am_envelope", "1"),
    ("phase_rad", "rad"),
    ("marker_code", "1"),
)

#: Channel specification for the outbound ``FluctaraMetrics`` LSL stream (zero raw PII).
METRICS_OUTLET_CHANNELS: tuple[tuple[str, str], ...] = (
    ("order_parameter_r", "1"),
    ("trust_gate_state", "1"),
    ("coherence", "1"),
    ("route_refusal_code", "1"),
)


def _measure_id_for_stream_type(stream_type: str) -> tuple[str, str]:
    """Return a canonical ``(measure_id, unit_ucum)`` pair for an LSL stream type."""
    measure_id, unit_ucum, _scale = resolve_lsl_modality_and_unit(stream_type)
    return (measure_id, unit_ucum)


def _finite_float(value: float, name: str) -> float:
    """Validate that an outbound LSL numeric sample field is finite."""
    if isinstance(value, bool) or not math.isfinite(float(value)):
        raise ValueError(f"{name} must be a finite number")
    return float(value)


def _sample_time_correction(
    inlet: Any,
    timeout_s: float,
    previous_offset_s: float | None,
) -> tuple[float, float, int, int] | None:
    """Sample ``inlet.time_correction()`` and pair it with the local monotonic clock.

    Returns ``(offset_s, anchor_lsl_s, anchor_mono_ns, uncertainty_ns)`` when
    the inlet returns a finite float offset and ``pylsl.local_clock()`` is
    available, or ``None`` when clock correction is unavailable.
    """
    tc_fn = getattr(inlet, "time_correction", None)
    local_clock_fn = getattr(pylsl, "local_clock", None) if HAS_PYLSL else None
    if not callable(tc_fn) or not callable(local_clock_fn):
        return None
    try:
        raw_offset = tc_fn(timeout=timeout_s)
    except _TIME_CORRECTION_TIMEOUT_ERRORS:
        return None
    # Bracket only local_clock() so the initial liblsl handshake latency does not
    # bias the (pylsl.local_clock <-> time.monotonic_ns) clock-bridge anchor.
    mono_before = time.monotonic_ns()
    raw_lsl_now = local_clock_fn()
    mono_after = time.monotonic_ns()
    if (
        isinstance(raw_offset, bool)
        or not isinstance(raw_offset, (int, float))
        or not math.isfinite(float(raw_offset))
        or isinstance(raw_lsl_now, bool)
        or not isinstance(raw_lsl_now, (int, float))
        or not math.isfinite(float(raw_lsl_now))
    ):
        return None
    offset_s = float(raw_offset)
    lsl_now_s = float(raw_lsl_now)
    anchor_mono_ns = (mono_before + mono_after) // 2
    anchor_bracket_ns = (mono_after - mono_before) // 2
    step_ns = (
        abs(int(round((offset_s - previous_offset_s) * 1_000_000_000)))
        if previous_offset_s is not None
        else 0
    )
    return (
        offset_s,
        lsl_now_s,
        anchor_mono_ns,
        MIN_CLOCK_UNCERTAINTY_NS + anchor_bracket_ns + step_ns,
    )


class LslAdapter:
    """Resolve an LSL inlet, apply periodic clock correction and emit canonical frames."""

    def __init__(
        self,
        *,
        stream_type: str = "EEG",
        name: str | None = None,
        resolve_timeout: float = _DEFAULT_RESOLVE_TIMEOUT_S,
        stall_timeout: float = _DEFAULT_STALL_TIMEOUT_S,
        time_correction_interval_s: float = DEFAULT_TIME_CORRECTION_INTERVAL_S,
    ) -> None:
        """Record which stream to resolve; nothing is resolved until :meth:`connect`.

        Raises
        ------
        ValueError
            If ``stall_timeout`` or ``time_correction_interval_s`` is not a positive,
            finite number of seconds.

        Parameters
        ----------
        stream_type : str
            LSL stream ``type`` to resolve (e.g. ``"EEG"``).
        name : str | None
            Optional exact stream ``name`` to disambiguate several streams that
            share a type.
        resolve_timeout : float
            Seconds to wait for a matching stream before :meth:`connect` fails.
        stall_timeout : float
            Seconds the stream may deliver nothing before it is lost as stalled.
        time_correction_interval_s : float
            Seconds between periodic ``inlet.time_correction()`` clock-offset refreshes
            (default ``5.0`` s).
        """
        if not (math.isfinite(stall_timeout) and stall_timeout > 0):
            raise ValueError("stall_timeout must be a positive, finite number of seconds")
        if not (math.isfinite(time_correction_interval_s) and time_correction_interval_s > 0):
            raise ValueError(
                "time_correction_interval_s must be a positive, finite number of seconds"
            )
        self._stall_timeout = stall_timeout
        self._time_correction_interval_s = time_correction_interval_s
        self._stream_type = stream_type
        self._name = name
        self._resolve_timeout = resolve_timeout
        self._inlet: Any = None
        self._sample_rate = 0.0
        self._connected = False
        self._streaming = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._samples_received = 0
        self._session = 0
        self._sequence = 0
        self._frame_factory: SignalFrameFactory | None = None
        self._resolved_name = name or stream_type
        self._resolved_source_id = f"lsl:{self._resolved_name}"
        self._metadata: LslStreamMetadata | None = None
        self._channel_specs: tuple[LslChannelSpec, ...] = ()
        self._lost_reason: str | None = None
        self._clock_offset_s: float | None = None
        self._anchor_lsl_s: float | None = None
        self._anchor_mono_ns: int | None = None
        self._clock_uncertainty_ns: int | None = None
        self._last_clock_sync_mono: float = 0.0

    @property
    def is_connected(self) -> bool:
        """Return whether an inlet has been resolved."""
        return self._connected

    @property
    def is_streaming(self) -> bool:
        """Return whether the poll thread is active."""
        return self._streaming

    @property
    def samples_received(self) -> int:
        """Return the running count of samples pulled from the inlet."""
        return self._samples_received

    @property
    def sample_rate(self) -> float:
        """Return the resolved stream's nominal sample rate in hertz."""
        return self._sample_rate

    @property
    def lost_reason(self) -> str | None:
        """Why the last stream ended on its own, or ``None`` while none has been lost."""
        return self._lost_reason

    @property
    def stream_id(self) -> str:
        """Return the canonical ``stream_id`` emitted by this inlet."""
        return f"lsl:{self._resolved_name}"

    @property
    def stream_ids(self) -> tuple[str, ...]:
        """Return all stream identifiers owned by this adapter for unplug cleanup."""
        return (self.stream_id,)

    @property
    def last_time_correction_s(self) -> float | None:
        """Return the most recently sampled ``inlet.time_correction()`` offset in seconds."""
        return self._clock_offset_s

    @property
    def last_clock_uncertainty_ns(self) -> int | None:
        """Return the residual clock-sync uncertainty bound in nanoseconds."""
        return self._clock_uncertainty_ns

    @property
    def metadata(self) -> LslStreamMetadata | None:
        """Return parsed ``<desc>`` XML metadata from the last :meth:`connect`."""
        return self._metadata

    def _current_clock_state(self) -> LslChunkClockState | None:
        """Return the active clock-correction anchor, or ``None`` if unsynchronised."""
        if (
            self._clock_offset_s is None
            or self._anchor_lsl_s is None
            or self._anchor_mono_ns is None
            or self._clock_uncertainty_ns is None
        ):
            return None
        return LslChunkClockState(
            offset_s=self._clock_offset_s,
            anchor_lsl_s=self._anchor_lsl_s,
            anchor_mono_ns=self._anchor_mono_ns,
            uncertainty_ns=self._clock_uncertainty_ns,
        )

    def _refresh_time_correction(self, inlet: Any, *, timeout_s: float) -> None:
        """Sample ``inlet.time_correction()`` and update the local monotonic anchor."""
        self._last_clock_sync_mono = time.monotonic()
        synced = _sample_time_correction(
            inlet,
            timeout_s,
            self._clock_offset_s,
        )
        if synced is not None:
            offset_s, anchor_lsl_s, anchor_mono_ns, uncertainty_ns = synced
            self._clock_offset_s = offset_s
            self._anchor_lsl_s = anchor_lsl_s
            self._anchor_mono_ns = anchor_mono_ns
            self._clock_uncertainty_ns = uncertainty_ns

    def connect(self) -> None:
        """Resolve a matching LSL stream on a user-local runtime and open an inlet.

        Raises
        ------
        LocalHardwareRuntimeRequiredError
            If the process runs under the hosted production profile where local LAN/LSL
            transports are disabled.
        RuntimeError
            If ``pylsl`` is unavailable, no stream matches ``stream_type`` (and ``name``
            when given) within ``resolve_timeout``, or the matching stream has no positive,
            finite nominal sample rate. Canonical frames need one, and an irregular-rate
            stream would otherwise end the polling thread at its first chunk.
        """
        if not local_hardware_transports_enabled():
            raise LocalHardwareRuntimeRequiredError()
        if not HAS_PYLSL:
            raise RuntimeError(f"pylsl not installed. {INSTALL_DEVICE_PACKAGES}")
        streams = pylsl.resolve_streams(self._resolve_timeout)
        matches = [s for s in streams if s.type() == self._stream_type]
        if self._name is not None:
            matches = [s for s in matches if s.name() == self._name]
        if not matches:
            raise RuntimeError(
                f"no LSL stream found for type={self._stream_type!r} name={self._name!r}"
            )
        matched = matches[0]
        # No automatic recovery: a vanished source must surface as a loss, not as a
        # silently empty inlet that a closed loop would read as a quiet signal.
        inlet = pylsl.StreamInlet(matched, recover=False)
        info = inlet.info()
        rate = float(info.nominal_srate())
        if not (math.isfinite(rate) and rate > 0):
            inlet.close_stream()
            raise RuntimeError(
                f"LSL stream {matched.name()!r} has no nominal sample rate; "
                "canonical frames need one"
            )
        self._inlet = inlet
        self._sample_rate = rate
        self._resolved_name = _metadata_text(matched, "name", self._resolved_name)
        self._resolved_source_id = _metadata_text(
            matched,
            "source_id",
            f"lsl:{self._resolved_name}",
        )
        raw_ch_count = getattr(info, "channel_count", lambda: 0)()
        declared_channels = (
            raw_ch_count if isinstance(raw_ch_count, int) and raw_ch_count > 0 else 0
        )
        self._metadata = extract_lsl_stream_metadata(
            info,
            fallback_name=self._resolved_name,
            fallback_type=self._stream_type,
            fallback_source_id=self._resolved_source_id,
            nominal_srate=rate,
            channel_count=declared_channels,
        )
        self._channel_specs = self._metadata.channels
        self._session += 1
        self._sequence = 0
        self._frame_factory = None
        self._lost_reason = None
        self._clock_offset_s = None
        self._anchor_lsl_s = None
        self._anchor_mono_ns = None
        self._clock_uncertainty_ns = None
        with contextlib.suppress(*_TRANSPORT_ERRORS):
            self._refresh_time_correction(
                inlet,
                timeout_s=DEFAULT_TIME_CORRECTION_TIMEOUT_S,
            )
        self._connected = True

    def disconnect(self) -> None:
        """Stop streaming and close the inlet; closing a lost inlet is best effort."""
        self.stop_stream()
        if self._inlet is not None:
            if self._lost_reason is None:
                self._inlet.close_stream()
            else:
                with contextlib.suppress(*_TRANSPORT_ERRORS):
                    self._inlet.close_stream()
        self._connected = False
        self._inlet = None

    def start_stream(
        self,
        callback: DeviceSink,
        on_lost: LossSink | None = None,
        *,
        on_chunk: LslChunkSink | None = None,
    ) -> None:
        """Begin pulling chunks on a background daemon thread.

        Parameters
        ----------
        callback : DeviceSink
            Receives every frame.
        on_lost : LossSink | None
            Called once, with the loss reason, when the source vanishes or a regular-rate
            stream stalls. It runs on the polling thread after the adapter has marked
            itself disconnected. A failure that races a deliberate stop is still
            reported, because the transport did fail.
        on_chunk : LslChunkSink | None
            Optional bench capture hook invoked with each raw channel-major chunk,
            its LSL remote timestamps, active :class:`LslChunkClockState`, and host
            monotonic arrival time in nanoseconds.

        Raises
        ------
        RuntimeError
            If called before a successful :meth:`connect`.
        """
        if not self._connected or self._inlet is None:
            raise RuntimeError("Not connected")
        self._streaming = True
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._poll_loop, args=(callback, on_lost, on_chunk), daemon=True
        )
        self._thread.start()

    def stop_stream(self) -> None:
        """Signal the poll thread to stop and wait briefly for it to finish.

        Called from ``on_lost`` on the polling thread itself, it does not wait for that
        thread, which is already ending.
        """
        self._stop_event.set()
        if self._thread is not None:
            if self._thread is not threading.current_thread():
                self._thread.join(timeout=2.0)
            self._thread = None
        self._streaming = False

    def _mark_lost(self, reason: str, on_lost: LossSink | None) -> None:
        """End the stream as lost, record why, and report it to ``on_lost`` once."""
        self._lost_reason = reason
        self._connected = False
        self._streaming = False
        if on_lost is not None:
            on_lost(reason)

    def _build_frame(
        self,
        factory: SignalFrameFactory,
        channels: list[list[float]],
        timestamps: list[float],
        *,
        arrival_mono_ns: int | None = None,
        clock_state: LslChunkClockState | None = None,
    ) -> SignalFrame:
        """Construct one canonical frame via shared :func:`build_lsl_chunk_frame`."""
        arrival_ns = time.monotonic_ns() if arrival_mono_ns is None else arrival_mono_ns
        resolved_clock = self._current_clock_state() if clock_state is None else clock_state
        self._sequence += 1
        warning = self._metadata.metadata_warning if self._metadata is not None else None
        return build_lsl_chunk_frame(
            factory,
            channels,
            self._channel_specs,
            timestamps,
            sequence=self._sequence,
            arrival_mono_ns=arrival_ns,
            clock_state=resolved_clock,
            metadata_warning=warning,
        )

    def _poll_loop(
        self,
        callback: DeviceSink,
        on_lost: LossSink | None,
        on_chunk: LslChunkSink | None = None,
    ) -> None:
        """Pull chunks, refresh clock correction periodically, and emit frames."""
        inlet = self._inlet
        assert inlet is not None
        last_sample = time.monotonic()
        while not self._stop_event.is_set():
            try:
                now = time.monotonic()
                if now - self._last_clock_sync_mono >= self._time_correction_interval_s:
                    self._refresh_time_correction(
                        inlet,
                        timeout_s=min(0.1, self._stall_timeout * 0.25),
                    )
                chunk, timestamps = inlet.pull_chunk(timeout=_PULL_TIMEOUT_S)
            except _TRANSPORT_ERRORS:
                self._mark_lost(STREAM_LOST_TRANSPORT_ERROR, on_lost)
                return
            now = time.monotonic()
            if not chunk and now - last_sample > self._stall_timeout:
                self._mark_lost(STREAM_LOST_STALLED, on_lost)
                return
            if chunk:
                last_sample = now
                arrival_mono_ns = time.monotonic_ns()
                self._samples_received += len(chunk)
                channels = _to_channel_major(chunk)
                factory = self._frame_factory
                if factory is None:
                    specs = self._channel_specs
                    if len(specs) != len(channels):
                        specs = default_lsl_channels(self._stream_type, len(channels))
                        self._channel_specs = specs
                    factory = SignalFrameFactory(
                        stream_id=self.stream_id,
                        source_id=self._resolved_source_id,
                        source_kind=f"lsl.{self._stream_type.lower()}",
                        channels=[
                            SignalChannel(
                                channel_id=spec.channel_id,
                                measure_id=spec.measure_id,
                                unit_ucum=spec.unit_ucum,
                            )
                            for spec in specs
                        ],
                        sample_rate_hz=self._sample_rate,
                        epoch_id=f"lsl-session-{self._session}-{uuid4().hex}",
                        simulated=False,
                        manufacturer=(
                            self._metadata.manufacturer if self._metadata is not None else None
                        ),
                        model=(
                            self._metadata.model
                            if self._metadata is not None
                            else self._resolved_name
                        ),
                    )
                    self._frame_factory = factory
                clock_state = self._current_clock_state()
                if on_chunk is not None:
                    on_chunk(channels, list(timestamps), clock_state, arrival_mono_ns)
                callback(
                    self._build_frame(
                        factory,
                        channels,
                        timestamps,
                        arrival_mono_ns=arrival_mono_ns,
                        clock_state=clock_state,
                    )
                )
            self._stop_event.wait(_POLL_INTERVAL_S)


class LslStimulusOutlet:
    """Opt-in local-runtime LSL publisher emitting ``FluctaraStimulus`` and ``FluctaraMetrics``.

    Publishes two synchronised LSL streams on the local LAN for research rigs
    (LabRecorder, PsychoPy, BCI2000) strictly on a user-local runtime. LSL
    outlets are discoverable by any host on the local network: although the
    streams omit raw identity fields (no email, user ID or raw traces),
    ``FluctaraMetrics`` carries biometric-derived session metrics
    (``coherence`` and ``order_parameter_r``). When wired for an authenticated
    account, pass ``owner`` and ``biometric_consent_checker`` so :meth:`open`
    enforces an active ``PUR-BIOMETRIC`` grant before broadcasting on the LAN:

    - ``FluctaraStimulus``: ``carrier_hz``, ``beat_hz``, ``am_envelope``,
      ``phase_rad``, ``marker_code``.
    - ``FluctaraMetrics``: ``order_parameter_r``, ``trust_gate_state``
      (``0`` off / ``1`` hold / ``2`` admit), ``coherence``, ``route_refusal_code``.
    """

    def __init__(
        self,
        *,
        stimulus_name: str = "FluctaraStimulus",
        metrics_name: str = "FluctaraMetrics",
        nominal_srate: float = 0.0,
        source_prefix: str = "fluctara-local",
        owner: str | None = None,
        biometric_consent_checker: Callable[[str], bool] | None = None,
    ) -> None:
        """Configure stream names, rate and optional ``PUR-BIOMETRIC`` consent check."""
        if not stimulus_name or not metrics_name:
            raise ValueError("LSL outlet stream names must be non-empty")
        if not (math.isfinite(nominal_srate) and nominal_srate >= 0.0):
            raise ValueError("nominal_srate must be finite and non-negative")
        self._stimulus_name = stimulus_name
        self._metrics_name = metrics_name
        self._nominal_srate = float(nominal_srate)
        self._owner = owner
        self._biometric_consent_checker = biometric_consent_checker
        session_tag = uuid4().hex[:8]
        self._stimulus_source_id = f"{source_prefix}-stimulus-{session_tag}"
        self._metrics_source_id = f"{source_prefix}-metrics-{session_tag}"
        self._stimulus_outlet: Any = None
        self._metrics_outlet: Any = None

    @property
    def is_open(self) -> bool:
        """Return whether both outbound LSL outlets are currently active."""
        return self._stimulus_outlet is not None and self._metrics_outlet is not None

    @property
    def stimulus_stream_name(self) -> str:
        """Return the published stimulus stream name."""
        return self._stimulus_name

    @property
    def metrics_stream_name(self) -> str:
        """Return the published metrics stream name."""
        return self._metrics_name

    def open(self) -> None:
        """Create the ``FluctaraStimulus`` and ``FluctaraMetrics`` LSL outlets locally.

        Raises
        ------
        LocalHardwareRuntimeRequiredError
            If invoked under the hosted production profile.
        BiometricChoiceRequiredError
            If ``owner`` and ``biometric_consent_checker`` are configured and
            the account lacks an active ``PUR-BIOMETRIC`` grant.
        RuntimeError
            If ``pylsl`` is unavailable in this environment.
        """
        if not local_hardware_transports_enabled():
            raise LocalHardwareRuntimeRequiredError()
        if (
            self._biometric_consent_checker is not None
            and self._owner is not None
            and not self._biometric_consent_checker(self._owner)
        ):
            raise BiometricChoiceRequiredError()
        if not HAS_PYLSL:
            raise RuntimeError(f"pylsl not installed. {INSTALL_DEVICE_PACKAGES}")
        if self.is_open:
            return
        self._stimulus_outlet = _create_lsl_outlet(
            name=self._stimulus_name,
            stream_type="Stimulus",
            channels=STIMULUS_OUTLET_CHANNELS,
            nominal_srate=self._nominal_srate,
            source_id=self._stimulus_source_id,
        )
        self._metrics_outlet = _create_lsl_outlet(
            name=self._metrics_name,
            stream_type="Metrics",
            channels=METRICS_OUTLET_CHANNELS,
            nominal_srate=self._nominal_srate,
            source_id=self._metrics_source_id,
        )

    def close(self) -> None:
        """Release both outbound LSL outlets cleanly."""
        self._stimulus_outlet = None
        self._metrics_outlet = None

    def __enter__(self) -> LslStimulusOutlet:
        """Open the outbound LSL outlets for context-managed research sessions."""
        self.open()
        return self

    def __exit__(self, *_exc: object) -> None:
        """Close both outbound LSL outlets on context exit."""
        self.close()

    def push_stimulus(
        self,
        *,
        carrier_hz: float,
        beat_hz: float,
        am_envelope: float,
        phase_rad: float = 0.0,
        marker_code: float = 0.0,
        timestamp: float | None = None,
    ) -> float:
        """Push one synchronised stimulus & marker sample on ``FluctaraStimulus``.

        Parameters
        ----------
        carrier_hz : float
            Carrier frequency in hertz.
        beat_hz : float
            Beat frequency in hertz.
        am_envelope : float
            Amplitude envelope at the stimulus timestamp.
        phase_rad : float
            Stimulus phase in radians.
        marker_code : float
            Event identifier sent with the stimulus.
        timestamp : float | None
            Acquisition time associated with the sample.

        Returns
        -------
        float
            The LSL clock timestamp (seconds) stamped on the emitted sample.

        Raises
        ------
        RuntimeError
            The stimulus outlet has not been opened.
        """
        if self._stimulus_outlet is None:
            raise RuntimeError("LslStimulusOutlet is not open")
        sample = [
            _finite_float(carrier_hz, "carrier_hz"),
            _finite_float(beat_hz, "beat_hz"),
            _finite_float(am_envelope, "am_envelope"),
            _finite_float(phase_rad, "phase_rad"),
            _finite_float(marker_code, "marker_code"),
        ]
        ts = (
            float(pylsl.local_clock())
            if timestamp is None
            else _finite_float(timestamp, "timestamp")
        )
        self._stimulus_outlet.push_sample(sample, ts)
        return ts

    def push_metrics(
        self,
        *,
        order_parameter_r: float,
        trust_gate_state: int,
        coherence: float = 0.0,
        route_refusal_code: int = 0,
        timestamp: float | None = None,
    ) -> float:
        """Push one non-PII session metrics sample on ``FluctaraMetrics``.

        Parameters
        ----------
        order_parameter_r : float
            Phase synchronisation order parameter.
        trust_gate_state : int
            Current admission state of the trust check.
        coherence : float
            Coherence estimate at the time of the update.
        route_refusal_code : int
            Reason a route was refused for this metrics update.
        timestamp : float | None
            Acquisition time associated with the sample.

        Returns
        -------
        float
            The LSL clock timestamp (seconds) stamped on the emitted sample.

        Raises
        ------
        RuntimeError
            The metrics outlet has not been opened.
        """
        if self._metrics_outlet is None:
            raise RuntimeError("LslStimulusOutlet is not open")
        sample = [
            _finite_float(order_parameter_r, "order_parameter_r"),
            _finite_float(float(trust_gate_state), "trust_gate_state"),
            _finite_float(coherence, "coherence"),
            _finite_float(float(route_refusal_code), "route_refusal_code"),
        ]
        ts = (
            float(pylsl.local_clock())
            if timestamp is None
            else _finite_float(timestamp, "timestamp")
        )
        self._metrics_outlet.push_sample(sample, ts)
        return ts

    def push_snapshot(
        self,
        *,
        carrier_hz: float,
        beat_hz: float,
        am_envelope: float,
        order_parameter_r: float,
        trust_gate_state: int,
        phase_rad: float = 0.0,
        marker_code: float = 0.0,
        coherence: float = 0.0,
        route_refusal_code: int = 0,
    ) -> float:
        """Push synchronised stimulus and metrics samples sharing one LSL timestamp."""
        if not self.is_open:
            raise RuntimeError("LslStimulusOutlet is not open")
        ts = float(pylsl.local_clock())
        self.push_stimulus(
            carrier_hz=carrier_hz,
            beat_hz=beat_hz,
            am_envelope=am_envelope,
            phase_rad=phase_rad,
            marker_code=marker_code,
            timestamp=ts,
        )
        self.push_metrics(
            order_parameter_r=order_parameter_r,
            trust_gate_state=trust_gate_state,
            coherence=coherence,
            route_refusal_code=route_refusal_code,
            timestamp=ts,
        )
        return ts


def _create_lsl_outlet(
    *,
    name: str,
    stream_type: str,
    channels: tuple[tuple[str, str], ...],
    nominal_srate: float,
    source_id: str,
) -> Any:
    """Construct a ``pylsl.StreamOutlet`` with explicit channel labels and UCUM units."""
    info = pylsl.StreamInfo(
        name,
        stream_type,
        len(channels),
        nominal_srate,
        pylsl.cf_float32,
        source_id,
    )
    xml_channels = info.desc().append_child("channels")
    for label, unit in channels:
        ch = xml_channels.append_child("channel")
        ch.append_child_value("label", label)
        ch.append_child_value("unit", unit)
    return pylsl.StreamOutlet(info)


def _to_channel_major(chunk: list[list[float]]) -> list[list[float]]:
    """Transpose an LSL sample-major chunk to the channel-major device shape."""
    return [list(channel) for channel in zip(*chunk, strict=True)]


def _metadata_text(info: Any, accessor: str, fallback: str) -> str:
    """Read bounded stream metadata without trusting optional SDK values."""
    value = getattr(info, accessor, lambda: fallback)()
    if not isinstance(value, str) or not value or len(value) > 96:
        return fallback
    return value
