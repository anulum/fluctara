# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Biometrics Processing
"""Biometric signal analysis + closed-loop control (thin Rust wrappers).

All DSP and PID control runs in Rust via PyO3.

Rust path: py_permutation_entropy (Bandt & Pompe 2002),
py_classify_artifact (EEG artifact classification),
py_heart_brain_coherence (Park et al. 2014).
"""

from __future__ import annotations

import math
import numbers
import operator
import sys
import threading
from collections import OrderedDict
from typing import TYPE_CHECKING, Any, SupportsIndex

from fluctara.refusals import RequestRefusal

if TYPE_CHECKING:
    from fluctara_engine import _AdaptationOutcome, _EEGBandPowers, _HRVMetrics

if TYPE_CHECKING:
    from fluctara_engine import (
        RustAdaptationRuleEvaluator,
        RustBiquadFilter,
        RustCoherenceAnalyzer,
        RustEEGProcessor,
        RustHRVAnalyzer,
        RustPidController,
        RustSessionStateMachine,
    )
    from fluctara_engine import (
        py_classify_artifact as _rust_classify_artifact,
    )
    from fluctara_engine import (
        py_heart_brain_coherence as _rust_heart_brain_coherence,
    )
    from fluctara_engine import (
        py_permutation_entropy as _rust_permutation_entropy,
    )
else:
    try:
        from fluctara_engine import (
            RustAdaptationRuleEvaluator,
            RustBiquadFilter,
            RustCoherenceAnalyzer,
            RustEEGProcessor,
            RustHRVAnalyzer,
            RustPidController,
            RustSessionStateMachine,
        )
        from fluctara_engine import (
            py_classify_artifact as _rust_classify_artifact,
        )
        from fluctara_engine import (
            py_heart_brain_coherence as _rust_heart_brain_coherence,
        )
        from fluctara_engine import (
            py_permutation_entropy as _rust_permutation_entropy,
        )
    except ImportError:
        RustAdaptationRuleEvaluator = None
        RustBiquadFilter = None
        RustCoherenceAnalyzer = None
        RustEEGProcessor = None
        RustHRVAnalyzer = None
        RustPidController = None
        RustSessionStateMachine = None
        _rust_classify_artifact = None
        _rust_heart_brain_coherence = None
        _rust_permutation_entropy = None

_HAS_RUST = RustAdaptationRuleEvaluator is not None


def _require_rust(name: str) -> None:
    """Raise RuntimeError naming the requested operation if the Rust engine is absent."""
    if not _HAS_RUST:
        raise RuntimeError(
            f"{name} requires the Rust engine. "
            "Install with: pip install -e '.[dev]' after maturin develop."
        )


#: Stream sample rates the EEG band-power analyser accepts, in hertz.
EEG_SAMPLE_RATE_RANGE_HZ: tuple[float, float] = (64.0, 4096.0)

#: Processors kept for rates other than the configured one; the least recently used goes first.
MAX_RATE_PROCESSORS = 8


def band_power_window(sample_rate: float) -> int:
    """Return the band-power window for ``sample_rate``: the next power of two at or above it.

    About one second of samples, so the spectrum's bin width (rate / window) never exceeds
    1 Hz and every measured band, down to the 3 Hz SMR band, keeps at least one bin at any
    rate from 64 to 4096 Hz. A fixed 256-sample window left bands empty from 1024 Hz up.
    """
    return 1 << max(0, math.ceil(math.log2(sample_rate)))


def _is_rate_number(value: object) -> bool:
    """Whether ``value`` is a real number a rate may be: an integer of any kind or a float."""
    return not isinstance(value, bool) and isinstance(value, (numbers.Integral, float))


#: The rate a reading that declares none is read at: the rate EEG readings always assumed.
LEGACY_EEG_SAMPLE_RATE_HZ = 256.0


def declared_eeg_rate(device_data: dict[str, Any]) -> tuple[bool, float | None]:
    """Return ``(usable, rate)`` for the EEG sample rate a reading declares, in hertz.

    A reading that declares no rate is usable with ``rate`` ``None``: the reader's own
    configured rate applies, as it always did for legacy readings. A declared rate that is
    not a finite number within :data:`EEG_SAMPLE_RATE_RANGE_HZ` is not usable, and such a
    reading is never read at a guessed rate.
    """
    raw = device_data.get("sample_rate")
    if raw is None:
        return True, None
    low, high = EEG_SAMPLE_RATE_RANGE_HZ
    if not _is_rate_number(raw) or not math.isfinite(raw) or not low <= raw <= high:
        return False, None
    return True, float(raw)


class BiometricsAnalyzer:
    """HRV + EEG + coherence signal processing facade.

    EEG band powers read a window at the rate it was sampled at: a stream's declared
    ``sample_rate`` selects a processor for that rate, built on first use and kept in a small
    least-recently-used set, since the compiled processor fixes its rate when it is built.
    Without a rate, the configured ``eeg_sample_rate`` applies.
    """

    def __init__(
        self,
        hrv_capacity: int = 300,
        eeg_sample_rate: float = 256.0,
        eeg_window: int = 256,
    ):
        """Create a bounded RR buffer and the default EEG processor.

        ``hrv_capacity`` counts accepted intervals. Zero raises ``ValueError``,
        and a capacity of one to nine leaves too few beats for :meth:`analyze_hrv`.
        The EEG sample rate in hertz must be finite and positive. The FFT
        window counts samples and must be a positive power of two that fits
        the FFT buffer. Invalid values raise ``ValueError``.
        """
        _require_rust("BiometricsAnalyzer")
        # Validate here too for installations with an older native engine.
        if not math.isfinite(eeg_sample_rate) or eeg_sample_rate <= 0:
            raise ValueError("eeg_sample_rate must be finite and positive")
        window = operator.index(eeg_window)
        if window <= 0 or window & (window - 1):
            raise ValueError("eeg_window must be a positive power of two")
        if window > sys.maxsize // 16:  # Two f64 components per complex sample.
            raise ValueError("eeg_window exceeds FFT buffer capacity")
        self._hrv = RustHRVAnalyzer(capacity=hrv_capacity)
        self._eeg = RustEEGProcessor(sample_rate=eeg_sample_rate, window_size=window)
        self._eeg_rate = float(eeg_sample_rate)
        self._eeg_window = window
        self._rate_processors: OrderedDict[float, RustEEGProcessor] = OrderedDict()
        self._rate_lock = threading.Lock()

    def add_rr_interval(self, rr_ms: float) -> None:
        """Append a finite RR interval of 200 to 2500 ms inclusive.

        Other values leave the buffer unchanged. A full buffer drops its
        oldest interval to make room.
        """
        self._hrv.add_rr_interval(rr_ms)

    def hrv_buffer_len(self) -> int:
        """Return the number of accepted intervals still in the RR buffer."""
        return self._hrv.buffer_len()

    def analyze_hrv(self) -> _HRVMetrics | None:
        """Return time- and frequency-domain HRV metrics of the buffered RR intervals.

        ``None`` until the buffer holds at least 10 intervals. The composites and labels
        carry no fitted individual or clinical calibration.
        """
        return self._hrv.analyze()

    @property
    def eeg_rate_processor_count(self) -> int:
        """Number of processors held for rates other than the configured one."""
        with self._rate_lock:
            return len(self._rate_processors)

    def eeg_band_powers(
        self, signal: list[float], sample_rate: float | SupportsIndex | None = None
    ) -> _EEGBandPowers:
        """Return the band powers of ``signal``, read at ``sample_rate`` (hertz) if given.

        FFT bin power of the first window of ``signal``, summed over the measured bands, with
        no automatic artifact rejection. The window is the configured one when ``sample_rate``
        is omitted or equals the configured rate, and :func:`band_power_window` of the rate
        otherwise; the tail beyond it is ignored.

        Parameters
        ----------
        signal : list[float]
            Signal whose samples are being analysed or read.
        sample_rate : float | SupportsIndex | None
            Sampling frequency in hertz.

        Returns
        -------
        _EEGBandPowers
            Spectral power estimates grouped by EEG band.

        Raises
        ------
        RequestRefusal
            If ``sample_rate`` is not a finite number within :data:`EEG_SAMPLE_RATE_RANGE_HZ`,
            or if ``signal`` holds fewer samples than the selected window requires.
        """
        rate = self._validate_sample_rate(sample_rate)
        window = self._eeg_window if rate is None else band_power_window(rate)
        if len(signal) < window:
            effective_rate = self._eeg_rate if rate is None else rate
            raise RequestRefusal(
                f"EEG signal length ({len(signal)}) is shorter than the required "
                f"{window}-sample window at {effective_rate:g} Hz"
            )
        return self._processor_for(rate, window).band_powers(signal)

    def _validate_sample_rate(self, sample_rate: float | SupportsIndex | None) -> float | None:
        """Validate ``sample_rate`` and return ``None`` when the configured processor applies."""
        if sample_rate is None:
            return None
        low, high = EEG_SAMPLE_RATE_RANGE_HZ
        rate = float(sample_rate) if _is_rate_number(sample_rate) else math.nan
        if not math.isfinite(rate) or not low <= rate <= high:
            raise RequestRefusal(
                f"EEG sample rate must be a finite number from {low:g} to {high:g} Hz"
            )
        if rate == self._eeg_rate:
            return None
        return rate

    def _processor_for(self, rate: float | None, window: int) -> RustEEGProcessor:
        """Return the processor for a validated ``rate``, building and caching it when needed."""
        if rate is None:
            return self._eeg
        with self._rate_lock:
            processor = self._rate_processors.get(rate)
            if processor is not None:
                self._rate_processors.move_to_end(rate)
                return processor
            processor = RustEEGProcessor(sample_rate=rate, window_size=window)
            self._rate_processors[rate] = processor
            if len(self._rate_processors) > MAX_RATE_PROCESSORS:
                self._rate_processors.popitem(last=False)
            return processor

    def eeg_peak_frequency(
        self, signal: list[float], sample_rate: float | SupportsIndex | None = None
    ) -> float | None:
        """Return the dominant spectral peak frequency of ``signal`` in hertz, or ``None``.

        Reads the first window at ``sample_rate`` (hertz) when given, or at the configured
        ``eeg_sample_rate`` otherwise; the window is chosen as for :meth:`eeg_band_powers`, and
        the tail beyond it is ignored.

        Parameters
        ----------
        signal : list[float]
            Signal whose samples are being analysed or read.
        sample_rate : float | SupportsIndex | None
            Sampling frequency in hertz.

        Returns
        -------
        float | None
            Dominant frequency in hertz, or ``None`` when unavailable.

        Raises
        ------
        RequestRefusal
            If ``sample_rate`` is not a finite number within :data:`EEG_SAMPLE_RATE_RANGE_HZ`,
            or if ``signal`` holds fewer samples than the selected window requires.
        """
        rate = self._validate_sample_rate(sample_rate)
        window = self._eeg_window if rate is None else band_power_window(rate)
        if len(signal) < window:
            effective_rate = self._eeg_rate if rate is None else rate
            raise RequestRefusal(
                f"EEG signal length ({len(signal)}) is shorter than the required "
                f"{window}-sample window at {effective_rate:g} Hz"
            )
        return self._processor_for(rate, window).peak_frequency(signal)

    def eeg_has_artifact(self, signal: list[float]) -> bool:
        """Flag any non-finite sample or a peak-to-peak range above 150 µV.

        This amplitude check uses the entire sequence, regardless of the
        FFT window. An empty sequence or a range of exactly 150 µV passes.
        """
        return self._eeg.has_artifact(signal)

    @staticmethod
    def coherence_index(hrv: list[float], eeg: list[float]) -> float:
        """Compare two aligned finite series over their common prefix.

        The score combines absolute Pearson correlations in time (70%)
        and across power bins (30%). It returns zero for fewer than four
        pairs or failed standardisation. Align the series before calling
        because the calculation does not estimate lag or resample.
        """
        _require_rust("coherence_index")
        return RustCoherenceAnalyzer.coherence_index(hrv, eeg)

    @staticmethod
    def pearson_correlation(x: list[float], y: list[float]) -> float:
        """Return the signed Pearson correlation of the paired samples.

        Ignore any unpaired tail. Fewer than two pairs or a normalising
        denominator below 1e-15 yields zero.
        """
        _require_rust("pearson_correlation")
        return RustCoherenceAnalyzer.pearson_correlation(x, y)

    @staticmethod
    def phi_approximation(channels: list[list[float]]) -> float:
        """Estimate lag-one Gaussian integrated information across channels.

        Supply aligned time series. Only their common prefix is used. For
        ``n`` channels the score is zero if ``n < 2`` or fewer than ``n + 2`` samples
        remain per channel. The score maps the estimate in nats to
        ``1 - exp(-estimate)``. A positive value alone cannot establish
        causal integration or consciousness.
        """
        _require_rust("phi_approximation")
        return RustCoherenceAnalyzer.phi_approximation(channels)

    @staticmethod
    def biquad_filter(
        filter_type: str,
        sample_rate: float,
        freq: float,
        q: float = 0.707,
    ) -> RustBiquadFilter:
        """Create a stateful lowpass, highpass, bandpass or notch filter.

        Supply both frequencies in hertz. The sample rate and quality
        factor ``q`` must be positive and finite, with
        ``0 < freq < 0.495 * sample_rate``. Unknown filter names and invalid
        coefficients raise ``ValueError``. Reset the filter before processing
        an independent stream.
        """
        _require_rust("biquad_filter")
        return RustBiquadFilter(filter_type, sample_rate, freq, q)

    @staticmethod
    def permutation_entropy(signal: list[float], order: int = 3, delay: int = 1) -> float:
        """Ordinal pattern complexity (Bandt & Pompe 2002). Rust path: py_permutation_entropy."""
        _require_rust("permutation_entropy")
        return float(_rust_permutation_entropy(signal, order, delay))

    @staticmethod
    def classify_artifact(signal: list[float], sample_rate: float = 256.0) -> str:
        """EEG artifact classification. Rust path: py_classify_artifact(signal, sr)."""
        _require_rust("classify_artifact")
        return str(_rust_classify_artifact(signal, sample_rate))

    @staticmethod
    def heart_brain_coherence(hrv: list[float], eeg_alpha: list[float]) -> float:
        """HRV × EEG alpha coupling (Park et al. 2014). Rust path: py_heart_brain_coherence."""
        _require_rust("heart_brain_coherence")
        return float(_rust_heart_brain_coherence(hrv, eeg_alpha))


class ClosedLoopController:
    """Session state machine + PID + adaptation rules."""

    def __init__(
        self,
        calibration_s: float = 30.0,
        cooldown_s: float = 10.0,
    ):
        """Start idle with the default adaptation rules and session timers.

        ``calibration_s`` and ``cooldown_s`` set the durations in seconds of
        the calibration and cooldown states. Each rule tracks its own
        cooldown against the time supplied to :meth:`evaluate_rules`.
        """
        _require_rust("ClosedLoopController")
        self._state = RustSessionStateMachine(calibration_s=calibration_s, cooldown_s=cooldown_s)
        self._adaptation = RustAdaptationRuleEvaluator()

    @property
    def session_state(self) -> str:
        """Return the current session state as a lowercase name."""
        return self._state.state

    def tick(self, dt_s: float) -> None:
        """Advance the current state by ``dt_s`` seconds.

        A completed calibration enters ``running`` and a completed cooldown
        enters ``idle``. Even a zero-duration phase needs a tick. A transition
        resets the elapsed time and discards any excess.
        """
        self._state.tick(dt_s)

    def start(self) -> None:
        """Enter calibration from idle and leave any other state unchanged."""
        self._state.start()

    def stop(self) -> None:
        """Enter cooldown only when the session is running or adapting."""
        self._state.stop()

    def pause(self) -> None:
        """Pause a running or adapting session, leaving other states unchanged."""
        self._state.pause()

    def resume(self) -> None:
        """Return a paused session to running, even if it paused during adaptation."""
        self._state.resume()

    def begin_adaptation(self) -> None:
        """Enter the adapting state only from a running session."""
        self._state.begin_adaptation()

    def finish_adaptation(self) -> None:
        """Return to running only if an adaptation is in progress."""
        self._state.finish_adaptation()

    def reset(self) -> None:
        """Return to idle from any state and clear the session timer.

        Rule cooldowns survive this transition. Use a new controller when
        a session needs independent rule history.
        """
        self._state.reset()

    def evaluate_rules(self, metrics: list[float], time_s: float) -> list[_AdaptationOutcome]:
        """Evaluate the adaptation rules in order and return the adjustments of those that fire.

        ``metrics`` is indexed by each rule's metric index; a NaN entry marks an unavailable
        metric and never fires a rule. ``time_s`` is the session clock for each rule's cooldown.
        """
        return self._adaptation.evaluate(metrics, time_s)

    def rule_count(self) -> int:
        """Return the number of configured rules, including those cooling down."""
        return self._adaptation.rule_count()

    @staticmethod
    def pid_controller(
        kp: float,
        ki: float,
        kd: float,
        output_min: float = -100.0,
        output_max: float = 100.0,
    ) -> RustPidController:
        """Return a native PID controller with output range ``output_min..=output_max``.

        A negative ``ki`` (a reverse-acting controller) is allowed. Raises ``ValueError`` when
        ``output_min`` exceeds ``output_max`` or either is NaN.
        """
        _require_rust("pid_controller")
        return RustPidController(kp, ki, kd, output_min, output_max)
