# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local LSL stimulus and metric streams
"""Publish time-aligned stimulus and metric samples with explicit channel metadata."""

from __future__ import annotations

import math
import threading
from collections.abc import Callable
from uuid import uuid4

from fluctara.config import local_hardware_transports_enabled
from fluctara.devices.errors import BiometricChoiceRequiredError, LocalHardwareRuntimeRequiredError
from fluctara.devices.extras import INSTALL_DEVICE_PACKAGES
from fluctara.devices.neuro.lsl_runtime import HAS_PYLSL, pylsl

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


# Largest finite value representable by the advertised IEEE 754 binary32 channels.
_MAX_SAMPLE = float.fromhex("0x1.fffffep127")


def _finite_float(value: float, name: str) -> float:
    """Require a finite value and distinguish numeric codes from booleans."""
    try:
        converted = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if isinstance(value, bool) or not math.isfinite(converted):
        raise ValueError(f"{name} must be a finite number")
    return converted


def _sample(channels: tuple[tuple[str, str], ...], values: tuple[float, ...]) -> list[float]:
    """Validate each value against the channel order and the native sample format."""
    result = []
    for (name, _unit), value in zip(channels, values, strict=True):
        number = _finite_float(value, name)
        if abs(number) > _MAX_SAMPLE:
            raise ValueError(f"{name} must fit a finite float32 channel")
        result.append(number)
    return result


class LslStimulusOutlet:
    """Publish synchronised stimulus and session metrics on the local network.

    Other hosts on the LAN can discover these streams. Their channels contain
    no account identifiers or raw traces. The metrics include biometric
    measurements derived from the session. Account-scoped use requires both
    an owner and a checker for the current ``PUR-BIOMETRIC`` decision. The
    outlet checks the decision before opening and before each publication.
    A refusal closes both streams. Omit both settings for an unscoped
    local research session.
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
        self._outputs: tuple[pylsl.StreamOutlet, pylsl.StreamOutlet] | None = None
        self._session = 0
        self._writer = threading.Lock()

    def _require_consent(self) -> None:
        """Require an active grant for an account, including an already open session."""
        owner = self._owner
        checker = self._biometric_consent_checker
        if owner is None and checker is None:
            return
        if not owner or checker is None or not checker(owner):
            self.close()
            raise BiometricChoiceRequiredError()

    @property
    def is_open(self) -> bool:
        """Return whether both outbound LSL outlets are currently active."""
        return self._outputs is not None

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

        A partial account configuration or a missing grant causes
        ``BiometricChoiceRequiredError`` and closes any active session.

        Raises
        ------
        LocalHardwareRuntimeRequiredError
            If invoked under the hosted production profile.
        RuntimeError
            If ``pylsl`` is unavailable in this environment.
        """
        if not local_hardware_transports_enabled():
            raise LocalHardwareRuntimeRequiredError()
        self._require_consent()
        if not HAS_PYLSL:
            raise RuntimeError(f"pylsl not installed. {INSTALL_DEVICE_PACKAGES}")
        with self._writer:
            if self._outputs is not None:
                return
            self._outputs = (
                _create_lsl_outlet(
                    name=self._stimulus_name,
                    stream_type="Stimulus",
                    channels=STIMULUS_OUTLET_CHANNELS,
                    nominal_srate=self._nominal_srate,
                    source_id=self._stimulus_source_id,
                ),
                _create_lsl_outlet(
                    name=self._metrics_name,
                    stream_type="Metrics",
                    channels=METRICS_OUTLET_CHANNELS,
                    nominal_srate=self._nominal_srate,
                    source_id=self._metrics_source_id,
                ),
            )
            self._session += 1

    def close(self) -> None:
        """Release both streams after any publication in progress."""
        with self._writer:
            self._outputs = None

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
        """Push a synchronised stimulus and marker sample on ``FluctaraStimulus``.

        A closed outlet raises ``RuntimeError``. A withdrawn account grant
        closes both outlets and raises ``BiometricChoiceRequiredError``.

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
        """
        return self._publish(
            stimulus=(carrier_hz, beat_hz, am_envelope, phase_rad, marker_code),
            timestamp=timestamp,
        )

    def push_metrics(
        self,
        *,
        order_parameter_r: float,
        trust_gate_state: int,
        coherence: float = 0.0,
        route_refusal_code: int = 0,
        timestamp: float | None = None,
    ) -> float:
        """Push one session metrics sample on ``FluctaraMetrics``.

        A closed outlet raises ``RuntimeError``. A withdrawn account grant
        closes both outlets and raises ``BiometricChoiceRequiredError``.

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
        """
        return self._publish(
            metrics=(order_parameter_r, trust_gate_state, coherence, route_refusal_code),
            timestamp=timestamp,
        )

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
        """Validate both samples before sending either with a common LSL timestamp.

        The two native writes are separate. A transport failure after the
        first write cannot retract an already published stimulus.
        """
        return self._publish(
            stimulus=(carrier_hz, beat_hz, am_envelope, phase_rad, marker_code),
            metrics=(order_parameter_r, trust_gate_state, coherence, route_refusal_code),
        )

    def _publish(
        self,
        *,
        stimulus: tuple[float, ...] | None = None,
        metrics: tuple[float, ...] | None = None,
        timestamp: float | None = None,
    ) -> float:
        """Check the complete submission, then serialise it with close and other writers."""
        session = self._session
        if not self.is_open:
            raise RuntimeError("LslStimulusOutlet is not open")
        signal = _sample(STIMULUS_OUTLET_CHANNELS, stimulus) if stimulus is not None else None
        values = _sample(METRICS_OUTLET_CHANNELS, metrics) if metrics is not None else None
        stamp = _finite_float(timestamp, "timestamp") if timestamp is not None else None
        # The account checker may read a store or end the session. Never hold
        # the writer lock across this call or send its sample to a new pair.
        self._require_consent()
        with self._writer:
            if self._outputs is None or self._session != session:
                raise RuntimeError("LslStimulusOutlet is not open for this session")
            stimulus_outlet, metrics_outlet = self._outputs
            ts = float(pylsl.local_clock()) if stamp is None else stamp
            if signal is not None:
                stimulus_outlet.push_sample(signal, ts)
            if values is not None:
                metrics_outlet.push_sample(values, ts)
            return ts


def _create_lsl_outlet(
    *,
    name: str,
    stream_type: str,
    channels: tuple[tuple[str, str], ...],
    nominal_srate: float,
    source_id: str,
) -> pylsl.StreamOutlet:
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
