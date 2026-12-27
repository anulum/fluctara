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
from typing import Any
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
from fluctara.devices.neuro.lsl_clock import (
    DEFAULT_TIME_CORRECTION_INTERVAL_S as DEFAULT_TIME_CORRECTION_INTERVAL_S,
)
from fluctara.devices.neuro.lsl_clock import (
    DEFAULT_TIME_CORRECTION_TIMEOUT_S as DEFAULT_TIME_CORRECTION_TIMEOUT_S,
)
from fluctara.devices.neuro.lsl_clock import MIN_CLOCK_UNCERTAINTY_NS as MIN_CLOCK_UNCERTAINTY_NS
from fluctara.devices.neuro.lsl_clock import LslInletClock
from fluctara.devices.neuro.lsl_frames import LslChunkClockState as LslChunkClockState
from fluctara.devices.neuro.lsl_frames import (
    LslChunkSink,
    build_lsl_chunk_frame,
)
from fluctara.devices.neuro.lsl_runtime import HAS_PYLSL as HAS_PYLSL
from fluctara.devices.neuro.lsl_runtime import TRANSPORT_ERRORS
from fluctara.devices.neuro.lsl_runtime import pylsl as pylsl
from fluctara.devices.neuro.lsl_xml import (
    LslChannelSpec,
    LslStreamMetadata,
    default_lsl_channels,
    extract_lsl_stream_metadata,
    resolve_lsl_modality_and_unit,
)
from fluctara.devices.neuro.stream_polling import InletPolling

DeviceSink = Callable[[SignalFrame], None]
LossSink = Callable[[str], None]

#: Default seconds to wait for a matching LSL stream to appear.
_DEFAULT_RESOLVE_TIMEOUT_S = 5.0
#: Seconds between inlet polls in the streaming loop.
_POLL_INTERVAL_S = 0.01
#: Non-blocking chunk pull — pacing is handled by the poll interval.
_PULL_TIMEOUT_S = 0.0
#: Default seconds a regular-rate stream may stay silent before it counts as stalled.
_DEFAULT_STALL_TIMEOUT_S = 2.0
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
        self._clock = LslInletClock(time_correction_interval_s)
        self._stall_timeout = stall_timeout
        self._stream_type = stream_type
        self._name = name
        self._resolve_timeout = resolve_timeout
        self._inlet: Any = None
        self._sample_rate = 0.0
        self._connected = False
        self._polling = InletPolling()
        self._samples_received = 0
        self._session = 0
        self._sequence = 0
        self._frame_factory: SignalFrameFactory | None = None
        self._resolved_name = name or stream_type
        self._resolved_source_id = f"lsl:{self._resolved_name}"
        self._metadata: LslStreamMetadata | None = None
        self._channel_specs: tuple[LslChannelSpec, ...] = ()
        self._lost_reason: str | None = None

    @property
    def is_connected(self) -> bool:
        """Return whether an inlet has been resolved."""
        return self._connected

    @property
    def is_streaming(self) -> bool:
        """Return whether the poll thread is active."""
        return self._polling.active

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
        state = self._clock.snapshot
        return state.offset_s if state is not None else None

    @property
    def last_clock_uncertainty_ns(self) -> int | None:
        """Return the residual clock-sync uncertainty bound in nanoseconds."""
        state = self._clock.snapshot
        return state.uncertainty_ns if state is not None else None

    @property
    def metadata(self) -> LslStreamMetadata | None:
        """Return parsed ``<desc>`` XML metadata from the last :meth:`connect`."""
        return self._metadata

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
        with contextlib.suppress(*TRANSPORT_ERRORS):
            self._clock.start(inlet, pylsl)
        self._connected = True

    def disconnect(self) -> None:
        """Stop streaming and close the inlet; closing a lost inlet is best effort."""
        self.stop_stream()
        if self._inlet is not None:
            if self._lost_reason is None:
                self._inlet.close_stream()
            else:
                with contextlib.suppress(*TRANSPORT_ERRORS):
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
            monotonic arrival time in nanoseconds. Stopping or replacing the
            receiver inside this hook cancels delivery of the pending frame.

        Raises
        ------
        RuntimeError
            If called before a successful :meth:`connect`.
        """
        inlet = self._inlet
        if not self._connected or inlet is None:
            raise RuntimeError("Not connected")
        self._polling.start(
            lambda stopped: self._poll_loop(inlet, stopped, callback, on_chunk),
            lambda reason: self._mark_lost(reason, on_lost),
        )

    def stop_stream(self) -> None:
        """Signal the poll thread to stop and wait briefly for it to finish.

        Called from ``on_lost`` on the polling thread itself, it does not wait for that
        thread, which is already ending.
        """
        self._polling.stop()

    def _mark_lost(self, reason: str, on_lost: LossSink | None) -> None:
        """End the stream as lost, record why, and report it to ``on_lost`` once."""
        self._lost_reason = reason
        self._connected = False
        if on_lost is not None:
            on_lost(reason)

    def _poll_loop(
        self,
        inlet: Any,
        stopped: threading.Event,
        callback: DeviceSink,
        on_chunk: LslChunkSink | None,
    ) -> str | None:
        """Pull chunks, refresh clock correction periodically, and emit frames."""
        probe_timeout = min(0.1, self._stall_timeout * 0.25)
        last_sample = time.monotonic()
        while not stopped.is_set():
            try:
                self._clock.refresh_if_due(inlet, timeout_s=probe_timeout)
                chunk, timestamps = inlet.pull_chunk(timeout=_PULL_TIMEOUT_S)
            except TRANSPORT_ERRORS:
                return STREAM_LOST_TRANSPORT_ERROR
            now = time.monotonic()
            if not chunk and now - last_sample > self._stall_timeout:
                return STREAM_LOST_STALLED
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
                clock_state = self._clock.snapshot
                if on_chunk is not None and not stopped.is_set():
                    on_chunk(channels, list(timestamps), clock_state, arrival_mono_ns)
                if stopped.is_set():
                    return None
                self._sequence += 1
                callback(
                    build_lsl_chunk_frame(
                        factory,
                        channels,
                        self._channel_specs,
                        timestamps,
                        sequence=self._sequence,
                        metadata_warning=self._metadata.metadata_warning
                        if self._metadata is not None
                        else None,
                        arrival_mono_ns=arrival_mono_ns,
                        clock_state=clock_state,
                    )
                )
            stopped.wait(_POLL_INTERVAL_S)
        return None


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
