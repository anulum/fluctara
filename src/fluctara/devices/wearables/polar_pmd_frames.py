# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar PMD EDR extractor and canonical SignalFrame builders
"""Causal ECG-derived respiration (EDR) and ``fluctara.frame.v1`` builders for Polar PMD.

Provides exact IEEE-754 parity with ``PolarEdrExtractor`` and the frame builders
in ``fluctara-app/src/lib/sensors/polar-pmd.ts``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from fluctara.contracts.frames import (
    ChannelDescriptor,
    PrivacyClass,
    QualityAnnotation,
    QualitySeverity,
    SampleLayout,
    SamplePayload,
    SamplingRate,
    SignalFrame,
    SourceIdentity,
    TimeOrigin,
    TimePoint,
    TimeRole,
)
from fluctara.devices.wearables.polar_pmd import (
    POLAR_ECG_SAMPLE_RATE_HZ,
    POLAR_EDR_SAMPLE_RATE_HZ,
    POLAR_PPI_MAX_PLAUSIBLE_MS,
    POLAR_PPI_MIN_PLAUSIBLE_MS,
    ParsedPolarAccFrame,
    ParsedPolarEcgFrame,
    ParsedPolarPmdFrame,
    ParsedPolarPpgFrame,
    ParsedPolarPpiFrame,
)

_MAX_JS_SAFE_INT = (1 << 53) - 1


class PolarEdrExtractor:
    """Causal single-lead ECG-derived respiration (EDR) surrogate for Polar H10 ECG.

    Implements an amplitude-based QRS peak-to-trough EDR surrogate following
    Moody, Mark, Zoccola, and Mantero (1985, *Computers in Cardiology*
    12:113–116), causally resampled via beat-to-beat linear interpolation onto
    a uniform :data:`POLAR_EDR_SAMPLE_RATE_HZ` (``4 Hz``) grid so downstream
    respiratory frequency and phase estimators read true physical time
    regardless of heart rate. This surrogate has not been validated against a
    respiration-belt reference.

    Exact IEEE-754 mirror of ``PolarEdrExtractor`` in
    ``fluctara-app/src/lib/sensors/polar-pmd.ts``.
    """

    def __init__(self, sample_rate_hz: float = POLAR_ECG_SAMPLE_RATE_HZ) -> None:
        """Prepare the extractor for single-lead ECG sampled at ``sample_rate_hz``.

        Parameters
        ----------
        sample_rate_hz : float
            ECG sampling rate in hertz (must be finite and above ``30``).

        Raises
        ------
        ValueError
            When ``sample_rate_hz`` is non-finite or not above ``30`` Hz.
        """
        if not math.isfinite(sample_rate_hz) or sample_rate_hz <= 30.0:
            raise ValueError(
                f"EDR sample rate must be finite and above 30 Hz, got {sample_rate_hz}"
            )
        self._sample_rate_hz = float(sample_rate_hz)
        self._qrs_half_win = max(4, int(math.floor(0.06 * sample_rate_hz + 0.5)))
        self._refractory = max(8, int(math.floor(0.24 * sample_rate_hz + 0.5)))
        self._warmup = int(math.floor(0.4 * sample_rate_hz + 0.5))
        self._decay_after = int(math.floor(2.0 * sample_rate_hz + 0.5))
        ring_size = 32
        while ring_size < self._qrs_half_win * 4:
            ring_size *= 2
        self._ring_mask = ring_size - 1
        self._hp_ring: list[float] = [0.0] * ring_size
        self._prev_x = 0.0
        self._prev_hp = 0.0
        self._sample_index = 0
        self._running_peak = 0.0
        self._last_beat_idx: float = -math.inf
        self._cand_peak_idx: int | None = None
        self._cand_peak_abs = 0.0
        self._baseline_uv: float | None = None
        self._prev_edr_time_s: float | None = None
        self._prev_edr_uv = 0.0
        self._next_grid_idx = 0

    def ingest(self, samples_uv: Sequence[float]) -> list[float]:
        """Process contiguous ECG samples in microvolts and return uniform ``4 Hz`` EDR values.

        Parameters
        ----------
        samples_uv : Sequence[float]
            Single-lead ECG samples in microvolts.

        Returns
        -------
        list[float]
            Causally resampled ``4 Hz`` demeaned QRS peak-to-trough respiratory
            modulation surrogate values in microvolts.

        Raises
        ------
        ValueError
            If any sample is non-finite.
        """
        out: list[float] = []
        for raw_sample in samples_uv:
            x = float(raw_sample)
            if not math.isfinite(x):
                raise ValueError("EDR ECG sample must be finite")
            idx = self._sample_index
            hp = 0.0 if idx == 0 else 0.96 * (self._prev_hp + x - self._prev_x)
            self._prev_x = x
            self._prev_hp = hp
            self._hp_ring[idx & self._ring_mask] = hp
            self._sample_index += 1

            abs_hp = abs(hp)
            if idx < self._warmup:
                if abs_hp > self._running_peak:
                    self._running_peak = abs_hp
                continue

            if self._cand_peak_idx is not None:
                if abs_hp > self._cand_peak_abs:
                    self._cand_peak_idx = idx
                    self._cand_peak_abs = abs_hp
                if idx - self._cand_peak_idx >= self._qrs_half_win:
                    beat_idx = self._cand_peak_idx
                    start = max(0, beat_idx - self._qrs_half_win)
                    end = beat_idx + self._qrs_half_win
                    lo = math.inf
                    hi = -math.inf
                    for k in range(start, end + 1):
                        v = self._hp_ring[k & self._ring_mask]
                        if v < lo:
                            lo = v
                        if v > hi:
                            hi = v
                    ptp_uv = hi - lo
                    self._running_peak = 0.25 * self._cand_peak_abs + 0.75 * self._running_peak
                    self._last_beat_idx = float(beat_idx)
                    self._cand_peak_idx = None
                    self._cand_peak_abs = 0.0
                    if self._baseline_uv is None:
                        self._baseline_uv = ptp_uv
                    else:
                        edr_uv = ptp_uv - self._baseline_uv
                        self._baseline_uv = 0.875 * self._baseline_uv + 0.125 * ptp_uv
                        beat_time_s = beat_idx / self._sample_rate_hz
                        if self._prev_edr_time_s is None:
                            self._prev_edr_time_s = beat_time_s
                            self._prev_edr_uv = edr_uv
                            self._next_grid_idx = (
                                int(math.floor(beat_time_s * POLAR_EDR_SAMPLE_RATE_HZ)) + 1
                            )
                        else:
                            dt = beat_time_s - self._prev_edr_time_s
                            dy = edr_uv - self._prev_edr_uv
                            while self._next_grid_idx / POLAR_EDR_SAMPLE_RATE_HZ <= beat_time_s:
                                grid_t = self._next_grid_idx / POLAR_EDR_SAMPLE_RATE_HZ
                                out.append(
                                    self._prev_edr_uv + ((grid_t - self._prev_edr_time_s) / dt) * dy
                                )
                                self._next_grid_idx += 1
                            self._prev_edr_time_s = beat_time_s
                            self._prev_edr_uv = edr_uv
                continue

            ref_idx = max(self._last_beat_idx, float(self._warmup))
            if idx - ref_idx > self._decay_after:
                self._running_peak *= 0.999
            threshold = max(50.0, 0.45 * self._running_peak)
            if abs_hp >= threshold and idx - self._last_beat_idx >= self._refractory:
                self._cand_peak_idx = idx
                self._cand_peak_abs = abs_hp
        return out


def _relative_device_ticks_ns(timestamp_ns: int, origin_timestamp_ns: int | None) -> int:
    """Derive nonnegative device ticks in nanoseconds relative to the optional time origin."""
    rel = (
        timestamp_ns - origin_timestamp_ns
        if origin_timestamp_ns is not None
        else timestamp_ns % _MAX_JS_SAFE_INT
    )
    return max(0, rel)


def _build_polar_signal_frame(
    *,
    stream_id: str,
    source_id: str,
    source_kind: str,
    model: str,
    epoch_id: str,
    sequence: int,
    numerator_hz: int,
    uncertainty_ns: int,
    time_role: TimeRole,
    time_origin: TimeOrigin,
    ticks_ns: int,
    channels: list[ChannelDescriptor],
    channel_values: Sequence[Sequence[float]],
    quality: list[QualityAnnotation] | None = None,
) -> SignalFrame:
    """Flatten Polar channel samples into a signal frame with device timing metadata."""
    sample_count = len(channel_values[0])
    flat_values: list[int | float] = [float(v) for ch in channel_values for v in ch]
    return SignalFrame(
        schema="fluctara.frame.v1",
        frame_type="signal",
        frame_id=f"{stream_id}:{sequence}",
        stream_id=stream_id,
        source=SourceIdentity(
            source_id=source_id,
            source_kind=source_kind,
            manufacturer="Polar",
            model=model,
            simulated=False,
        ),
        time=TimePoint(
            schema="fluctara.scientific-time.v1",
            role=time_role,
            origin=time_origin,
            domain_id=f"clock:{stream_id}",
            epoch_id=epoch_id,
            ticks=ticks_ns,
            sequence=sequence,
            uncertainty_ns=uncertainty_ns,
        ),
        privacy_class=PrivacyClass.HEALTH,
        authorization_refs=[],
        quality=quality or [],
        calibration_refs=[],
        transformation_refs=[],
        sampling_rate=SamplingRate(numerator_hz=numerator_hz, denominator=1),
        sample_count=sample_count,
        layout=SampleLayout.CHANNEL_MAJOR,
        channels=channels,
        samples=SamplePayload(encoding="float64", values=flat_values),
        missing=[],
    )


def polar_ecg_to_signal_frame(
    parsed: ParsedPolarEcgFrame,
    *,
    stream_id: str,
    source_id: str,
    epoch_id: str,
    sequence: int,
    origin_timestamp_ns: int | None = None,
) -> SignalFrame:
    """Convert a parsed Polar H10 ECG frame into a canonical ``SignalFrame``.

    Parameters
    ----------
    parsed : ParsedPolarEcgFrame
        Decoded Polar H10 ECG packet.
    stream_id : str
        Stream, source, and monotonic clock epoch identifiers.
    source_id : str
        Stream, source, and monotonic clock epoch identifiers.
    epoch_id : str
        Stream, source, and monotonic clock epoch identifiers.
    sequence : int
        Monotonic frame sequence number.
    origin_timestamp_ns : int | None
        Optional device origin timestamp in nanoseconds for relative ticks.

    Returns
    -------
    SignalFrame
        Canonical ``fluctara.frame.v1`` ECG frame.
    """
    return _build_polar_signal_frame(
        stream_id=stream_id,
        source_id=source_id,
        source_kind="wearable.ble.polar_pmd_ecg",
        model="H10",
        epoch_id=epoch_id,
        sequence=sequence,
        numerator_hz=parsed.sample_rate_hz,
        uncertainty_ns=8_000_000,
        time_role=TimeRole.SOURCE_DEVICE,
        time_origin=TimeOrigin.DEVICE_MEASURED,
        ticks_ns=_relative_device_ticks_ns(parsed.timestamp_ns, origin_timestamp_ns),
        channels=[
            ChannelDescriptor(index=0, channel_id="ecg0", measure_id="cardiac.ecg", unit_ucum="uV")
        ],
        channel_values=[parsed.samples_uv],
    )


def polar_edr_to_signal_frame(
    edr_samples_uv: Sequence[float],
    *,
    stream_id: str,
    source_id: str,
    epoch_id: str,
    sequence: int,
    ticks_ns: int = 0,
) -> SignalFrame:
    """Convert uniform ``4 Hz`` Polar H10 EDR surrogate samples into a canonical ``SignalFrame``.

    Emits an unvalidated amplitude-based respiratory surrogate (Moody et al. 1985)
    resampled causally onto :data:`POLAR_EDR_SAMPLE_RATE_HZ` (``4 Hz``).

    Parameters
    ----------
    edr_samples_uv : Sequence[float]
        Uniform ``4 Hz`` demeaned QRS peak-to-trough respiratory modulation values in microvolts.
    stream_id : str
        Stream, source, and monotonic clock epoch identifiers.
    source_id : str
        Stream, source, and monotonic clock epoch identifiers.
    epoch_id : str
        Stream, source, and monotonic clock epoch identifiers.
    sequence : int
        Monotonic frame sequence number.
    ticks_ns : int
        Host monotonic clock ticks in nanoseconds.

    Returns
    -------
    SignalFrame
        Canonical ``fluctara.frame.v1`` ``4 Hz`` EDR frame.
    """
    return _build_polar_signal_frame(
        stream_id=stream_id,
        source_id=source_id,
        source_kind="wearable.ble.polar_pmd_edr",
        model="H10",
        epoch_id=epoch_id,
        sequence=sequence,
        numerator_hz=POLAR_EDR_SAMPLE_RATE_HZ,
        uncertainty_ns=8_000_000,
        time_role=TimeRole.HOST_RECEIVE,
        time_origin=TimeOrigin.HOST_OBSERVED,
        ticks_ns=ticks_ns,
        channels=[
            ChannelDescriptor(
                index=0, channel_id="edr0", measure_id="respiration.edr", unit_ucum="uV"
            )
        ],
        channel_values=[edr_samples_uv],
    )


def polar_acc_to_signal_frame(
    parsed: ParsedPolarAccFrame,
    *,
    stream_id: str,
    source_id: str,
    epoch_id: str,
    sequence: int,
    origin_timestamp_ns: int | None = None,
    model: str = "H10",
) -> SignalFrame:
    """Convert a parsed Polar PMD 3-axis ACC frame into a canonical ``SignalFrame``.

    Parameters
    ----------
    parsed : ParsedPolarAccFrame
        Decoded 3-axis accelerometer packet.
    stream_id : str
        Stream, source, and monotonic clock epoch identifiers.
    source_id : str
        Stream, source, and monotonic clock epoch identifiers.
    epoch_id : str
        Stream, source, and monotonic clock epoch identifiers.
    sequence : int
        Monotonic frame sequence number.
    origin_timestamp_ns : int | None
        Optional device origin timestamp in nanoseconds for relative ticks.
    model : str
        Hardware model name (``"H10"`` or ``"Verity Sense"``).

    Returns
    -------
    SignalFrame
        Canonical ``fluctara.frame.v1`` 3-axis accelerometer frame.
    """
    return _build_polar_signal_frame(
        stream_id=stream_id,
        source_id=source_id,
        source_kind="wearable.ble.polar_pmd_acc",
        model=model,
        epoch_id=epoch_id,
        sequence=sequence,
        numerator_hz=parsed.sample_rate_hz,
        uncertainty_ns=8_000_000,
        time_role=TimeRole.SOURCE_DEVICE,
        time_origin=TimeOrigin.DEVICE_MEASURED,
        ticks_ns=_relative_device_ticks_ns(parsed.timestamp_ns, origin_timestamp_ns),
        channels=[
            ChannelDescriptor(
                index=0, channel_id="acc_x", measure_id="motion.acc_x", unit_ucum="m[g_0]"
            ),
            ChannelDescriptor(
                index=1, channel_id="acc_y", measure_id="motion.acc_y", unit_ucum="m[g_0]"
            ),
            ChannelDescriptor(
                index=2, channel_id="acc_z", measure_id="motion.acc_z", unit_ucum="m[g_0]"
            ),
        ],
        channel_values=parsed.axes_mg,
    )


def polar_ppg_to_signal_frame(
    parsed: ParsedPolarPpgFrame,
    *,
    stream_id: str,
    source_id: str,
    epoch_id: str,
    sequence: int,
    origin_timestamp_ns: int | None = None,
) -> SignalFrame:
    """Convert a parsed Polar Verity Sense PPG frame into a canonical ``SignalFrame``.

    Parameters
    ----------
    parsed : ParsedPolarPpgFrame
        Decoded 4-channel optical PPG packet.
    stream_id : str
        Stream, source, and monotonic clock epoch identifiers.
    source_id : str
        Stream, source, and monotonic clock epoch identifiers.
    epoch_id : str
        Stream, source, and monotonic clock epoch identifiers.
    sequence : int
        Monotonic frame sequence number.
    origin_timestamp_ns : int | None
        Optional device origin timestamp in nanoseconds for relative ticks.

    Returns
    -------
    SignalFrame
        Canonical ``fluctara.frame.v1`` 4-channel optical PPG frame.
    """
    return _build_polar_signal_frame(
        stream_id=stream_id,
        source_id=source_id,
        source_kind="wearable.ble.polar_pmd_ppg",
        model="Verity Sense",
        epoch_id=epoch_id,
        sequence=sequence,
        numerator_hz=parsed.sample_rate_hz,
        uncertainty_ns=8_000_000,
        time_role=TimeRole.SOURCE_DEVICE,
        time_origin=TimeOrigin.DEVICE_MEASURED,
        ticks_ns=_relative_device_ticks_ns(parsed.timestamp_ns, origin_timestamp_ns),
        channels=[
            ChannelDescriptor(
                index=0, channel_id="ppg0", measure_id="cardiac.ppg_ppg0", unit_ucum="1"
            ),
            ChannelDescriptor(
                index=1, channel_id="ppg1", measure_id="cardiac.ppg_ppg1", unit_ucum="1"
            ),
            ChannelDescriptor(
                index=2, channel_id="ppg2", measure_id="cardiac.ppg_ppg2", unit_ucum="1"
            ),
            ChannelDescriptor(
                index=3, channel_id="ambient", measure_id="cardiac.ppg_ambient", unit_ucum="1"
            ),
        ],
        channel_values=parsed.channels,
    )


def polar_ppi_to_signal_frame(
    parsed: ParsedPolarPpiFrame,
    *,
    stream_id: str,
    source_id: str,
    epoch_id: str,
    sequence: int,
    ticks_ns: int = 0,
) -> SignalFrame:
    """Convert a parsed Polar Verity Sense PPI frame into a canonical ``SignalFrame``.

    Attaches ``QualitySeverity.INVALID`` annotations on channel ``0`` (``cardiac.ppi_ibi``)
    whenever any sample sets the firmware blocker flag or reports lost skin contact.

    Parameters
    ----------
    parsed : ParsedPolarPpiFrame
        Decoded optical PPI notification packet.
    stream_id : str
        Stream, source, and monotonic clock epoch identifiers.
    source_id : str
        Stream, source, and monotonic clock epoch identifiers.
    epoch_id : str
        Stream, source, and monotonic clock epoch identifiers.
    sequence : int
        Monotonic frame sequence number.
    ticks_ns : int
        Host monotonic clock ticks in nanoseconds.

    Returns
    -------
    SignalFrame
        Canonical ``fluctara.frame.v1`` optical PPI frame.
    """
    quality: list[QualityAnnotation] = []
    if any(sample.blocker for sample in parsed.samples):
        quality.append(
            QualityAnnotation(
                code="polar.ppi_blocker",
                severity=QualitySeverity.INVALID,
                channel_index=0,
                detail="Polar optical PPI blocker flag active (motion or light leakage)",
            )
        )
    if any(
        sample.skin_contact_supported and not sample.skin_contact_status
        for sample in parsed.samples
    ):
        quality.append(
            QualityAnnotation(
                code="polar.ppi_skin_contact_lost",
                severity=QualitySeverity.INVALID,
                channel_index=0,
                detail="Polar optical PPI sensor reports skin contact lost",
            )
        )
    if any(
        sample.ppi_ms < POLAR_PPI_MIN_PLAUSIBLE_MS or sample.ppi_ms > POLAR_PPI_MAX_PLAUSIBLE_MS
        for sample in parsed.samples
    ):
        quality.append(
            QualityAnnotation(
                code="polar.ppi_out_of_range",
                severity=QualitySeverity.INVALID,
                channel_index=0,
                detail="Polar optical PPI outside physiological [250, 2000] ms bounds",
            )
        )
    return _build_polar_signal_frame(
        stream_id=stream_id,
        source_id=source_id,
        source_kind="wearable.ble.polar_pmd_ppi",
        model="Verity Sense",
        epoch_id=epoch_id,
        sequence=sequence,
        numerator_hz=1,
        uncertainty_ns=15_000_000,
        time_role=TimeRole.HOST_RECEIVE,
        time_origin=TimeOrigin.HOST_OBSERVED,
        ticks_ns=ticks_ns,
        channels=[
            ChannelDescriptor(
                index=0, channel_id="ppi0", measure_id="cardiac.ppi_ibi", unit_ucum="ms"
            ),
            ChannelDescriptor(
                index=1, channel_id="ppi_err0", measure_id="cardiac.ppi_error", unit_ucum="ms"
            ),
            ChannelDescriptor(index=2, channel_id="hr0", measure_id="cardiac.hr", unit_ucum="/min"),
        ],
        channel_values=(
            [sample.ppi_ms for sample in parsed.samples],
            [sample.error_estimate_ms for sample in parsed.samples],
            [sample.hr_bpm for sample in parsed.samples],
        ),
        quality=quality,
    )


def polar_frame_to_signal_frame(
    parsed: ParsedPolarPmdFrame,
    *,
    stream_id: str,
    source_id: str,
    epoch_id: str,
    sequence: int,
    origin_timestamp_ns: int | None = None,
    ticks_ns: int = 0,
    model: str = "H10",
) -> SignalFrame:
    """Dispatch any parsed Polar PMD packet to its canonical ``SignalFrame`` builder.

    Parameters
    ----------
    parsed : ParsedPolarPmdFrame
        Parsed ECG, PPG, ACC, or PPI notification frame.
    stream_id : str
        Stream, source, and monotonic clock epoch identifiers.
    source_id : str
        Stream, source, and monotonic clock epoch identifiers.
    epoch_id : str
        Stream, source, and monotonic clock epoch identifiers.
    sequence : int
        Monotonic frame sequence number.
    origin_timestamp_ns : int | None
        Optional device clock origin in nanoseconds (used for ECG, PPG, ACC).
    ticks_ns : int
        Host monotonic clock ticks in nanoseconds (used for PPI).
    model : str
        Hardware model label used when dispatching ACC packets.

    Returns
    -------
    SignalFrame
        Canonical ``fluctara.frame.v1`` frame.
    """
    if isinstance(parsed, ParsedPolarEcgFrame):
        return polar_ecg_to_signal_frame(
            parsed,
            stream_id=stream_id,
            source_id=source_id,
            epoch_id=epoch_id,
            sequence=sequence,
            origin_timestamp_ns=origin_timestamp_ns,
        )
    if isinstance(parsed, ParsedPolarPpgFrame):
        return polar_ppg_to_signal_frame(
            parsed,
            stream_id=stream_id,
            source_id=source_id,
            epoch_id=epoch_id,
            sequence=sequence,
            origin_timestamp_ns=origin_timestamp_ns,
        )
    if isinstance(parsed, ParsedPolarAccFrame):
        return polar_acc_to_signal_frame(
            parsed,
            stream_id=stream_id,
            source_id=source_id,
            epoch_id=epoch_id,
            sequence=sequence,
            origin_timestamp_ns=origin_timestamp_ns,
            model=model,
        )
    return polar_ppi_to_signal_frame(
        parsed,
        stream_id=stream_id,
        source_id=source_id,
        epoch_id=epoch_id,
        sequence=sequence,
        ticks_ns=ticks_ns,
    )
