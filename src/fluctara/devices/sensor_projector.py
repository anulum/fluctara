# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Universal Sensor Projector and Live Sensor Bus Router
"""Causal phase, amplitude, quality, and uncertainty projector over ``fluctara.frame.v1``.

Provides :class:`ReferenceSensorProjector` (exact IEEE-754 mirror of native
``fluctara_signal::SensorProjector``), :class:`SensorProjectorBridge` (selecting
``fluctara_engine.RustSensorProjector`` when installed and failing closed on stale
binaries), and :class:`SensorBusRouter` (routing validated multi-rate, multi-modality
:class:`~fluctara.contracts.frames.SignalFrame` streams into Tier-1 sub-cycle
``CompiledKuramotoV1`` $H_{ik}$ observations, Tier-2 macro adaptation summaries, and
Tier-3 empirical ``PLV`` / ``wPLI`` shrinkage statistics).
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import math
import operator
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Final, Literal

from pydantic import ValidationError

from fluctara.contracts.frames import (
    ChannelDescriptor,
    QualitySeverity,
    SampleLayout,
    SignalFrame,
)

if TYPE_CHECKING:
    from fluctara.scpn.bridge import CompiledKuramotoBridge


def _probe_rust_sensor_projector() -> tuple[bool, Any]:
    """Report whether the native engine is installed and expose its projector if available."""
    if importlib.util.find_spec("fluctara_engine") is None:
        return False, None
    engine_mod = importlib.import_module("fluctara_engine")
    return True, getattr(engine_mod, "RustSensorProjector", None)


SENSOR_PROJECTOR_SCHEMA_V1: Final = "fluctara.sensor-projector.v1"
MIN_SAMPLING_RATE_HZ: Final = 1.0
MAX_SAMPLING_RATE_HZ: Final = 4_000.0
TIER1_MAX_PHASE_UNCERTAINTY_RAD: Final = math.pi / 6.0
MIN_ACTIVE_QUALITY: Final = 0.05
MAX_SENSOR_STREAMS: Final = 64
MAX_KURAMOTO_OBS_CHANNELS: Final = 64
_MAX_SHRINKAGE_PAIRS: Final = 512
_SQRT_2: Final = math.sqrt(2.0)
_ANCILLARY_MEASURES: Final = frozenset(
    {
        "exg.auxiliary",
        "optical.count",
        "electrode.impedance",
        "device.battery_charge",
        "device.battery_level",
        "event.marker",
    }
)

EstimatorModeLiteral = Literal["auto", "causal_quadrature_pll", "interval_beat_to_phase"]
RoutingTierLiteral = Literal[
    "inactive",
    "tier1_sub_cycle_phase_lock",
    "tier2_macro_control",
]
KuramotoObsTuple = tuple[int, float, float, float, float]


class SensorProjectorRefusalError(ValueError):
    """Authored caller-safe refusal raised when sensor-bus configuration or frame bounds fail."""


def _wrap_tau(angle: float) -> float:
    """Wrap an angle in radians into one turn starting at zero."""
    rem = math.fmod(angle, math.tau)
    if rem < 0.0:
        shifted = rem + math.tau
        return 0.0 if shifted >= math.tau else shifted
    return rem


def _parse_mode(mode: str) -> EstimatorModeLiteral:
    """Normalise the projection mode and reject unsupported names."""
    lowered = mode.lower() if isinstance(mode, str) else ""
    if lowered == "auto":
        return "auto"
    if lowered in {"causal_quadrature_pll", "pll"}:
        return "causal_quadrature_pll"
    if lowered in {"interval_beat_to_phase", "ibi"}:
        return "interval_beat_to_phase"
    raise SensorProjectorRefusalError(
        "mode must be auto, causal_quadrature_pll, or interval_beat_to_phase"
    )


def _checked_index(value: int, name: str, maximum: int) -> int:
    """Accept integer indices on both backends without rounding a real number."""
    refusal = f"{name} must be an integer in 0..{maximum}"
    try:
        index = operator.index(value)
    except TypeError as exc:
        raise SensorProjectorRefusalError(refusal) from exc
    if isinstance(value, bool) or not 0 <= index <= maximum:
        raise SensorProjectorRefusalError(refusal)
    return index


@dataclass(frozen=True)
class ChannelProjectionConfig:
    """Configuration for projecting one ``(stream_id, channel_index)`` sensor channel.

    Attributes
    ----------
    mode : EstimatorModeLiteral
        Phase estimator mode (``"auto"``, ``"causal_quadrature_pll"``, or
        ``"interval_beat_to_phase"``). The projector also accepts ``"pll"`` and
        ``"ibi"`` and ignores case when binding the channel.
    center_hz : float | None
        Optional nominal centre frequency in hertz ``(0.0, 2000.0]``.
    transport_latency_s : float
        Estimated or calibrated sensor-to-engine transport latency in ``[0.0, 10.0]`` s.
    transport_jitter_s : float
        Estimated transport/framing jitter standard deviation in ``[0.0, 10.0]`` s.
    kuramoto_obs_idx : int | None
        Optional ``CompiledKuramotoV1`` observation slot ``0..63``.
    """

    mode: EstimatorModeLiteral = "auto"
    center_hz: float | None = None
    transport_latency_s: float = 0.0
    transport_jitter_s: float = 0.0
    kuramoto_obs_idx: int | None = None

    def validate(self) -> None:
        """Validate numeric and index bounds, raising :class:`SensorProjectorRefusalError`."""
        self.normalised()

    def normalised(self) -> ChannelProjectionConfig:
        """Validate the binding and resolve aliases once, before processing any frames."""
        mode = _parse_mode(self.mode)
        self._validate_timing()
        slot = self.kuramoto_obs_idx
        if slot is not None:
            slot = _checked_index(slot, "kuramoto_obs_idx", MAX_KURAMOTO_OBS_CHANNELS - 1)
        if mode == self.mode and slot is self.kuramoto_obs_idx:
            return self
        return replace(self, mode=mode, kuramoto_obs_idx=slot)

    def _validate_timing(self) -> None:
        """Check the carrier frequency and transport timing bounds."""
        if self.center_hz is not None and (
            isinstance(self.center_hz, bool)
            or not math.isfinite(self.center_hz)
            or self.center_hz <= 0.0
            or self.center_hz > 2_000.0
        ):
            raise SensorProjectorRefusalError("center_hz must be finite and in (0.0, 2000.0] Hz")
        if (
            isinstance(self.transport_latency_s, bool)
            or not math.isfinite(self.transport_latency_s)
            or not 0.0 <= self.transport_latency_s <= 10.0
        ):
            raise SensorProjectorRefusalError(
                "transport_latency_s must be finite and in [0.0, 10.0] s"
            )
        if (
            isinstance(self.transport_jitter_s, bool)
            or not math.isfinite(self.transport_jitter_s)
            or not 0.0 <= self.transport_jitter_s <= 10.0
        ):
            raise SensorProjectorRefusalError(
                "transport_jitter_s must be finite and in [0.0, 10.0] s"
            )


@dataclass
class _ChannelState:
    """Track one channel’s filter, oscillator, timing and sample history."""

    initialized: bool = False
    dc_mean: float = 0.0
    phi_nco: float = 0.0
    omega_nco: float = 0.0
    last_omega0: float = 0.0
    i1: float = 0.0
    q1: float = 0.0
    i2: float = 0.0
    q2: float = 0.0
    coh_cos: float = 1.0
    coh_sin: float = 0.0
    ibi_rel_jitter: float = 0.0
    phase_est: float = 0.0
    amp_est: float = 0.0
    omega_est: float = 0.0
    last_quality: float = 0.0
    last_latency_s: float = 0.0
    valid_samples: int = 0


@dataclass
class _PairAccumulator:
    """Accumulate phase differences and weighted imaginary components for two channels."""

    count: int = 0
    sum_cos: float = 0.0
    sum_sin: float = 0.0
    sum_im: float = 0.0
    sum_abs_im: float = 0.0


def _infer_nominal_center_hz(measure_lower: str) -> float:
    """Estimate a nominal centre frequency in hertz from the measurement name."""
    if any(
        tok in measure_lower
        for tok in ("resp", "breath", "fnirs", "hbo", "hbr", "eda", "gsr", "temp", "pupil")
    ):
        return 0.10
    if any(tok in measure_lower for tok in ("hr", "ppg", "ecg", "pulse", "cardiac")):
        return 1.20
    if any(tok in measure_lower for tok in ("delta", "sws", "slow_wave")):
        return 1.00
    if "theta" in measure_lower:
        return 6.00
    if "smr" in measure_lower:
        return 14.00
    if "beta" in measure_lower:
        return 20.00
    if "gamma" in measure_lower:
        return 40.00
    if "emg" in measure_lower:
        return 60.00
    return 10.00


def _resolve_mode_and_center_hz(
    cfg: ChannelProjectionConfig,
    descriptor: ChannelDescriptor,
    rate_hz: float,
) -> tuple[EstimatorModeLiteral, float]:
    """Resolve the projection mode and constrain the centre frequency to the sample rate."""
    m = descriptor.measure_id.lower()
    u = descriptor.unit_ucum.lower()
    if cfg.mode == "auto":
        if any(tok in m for tok in ("rr", "ibi", "interbeat")) and u in {"ms", "s"}:
            mode: EstimatorModeLiteral = "interval_beat_to_phase"
        else:
            mode = "causal_quadrature_pll"
    else:
        mode = cfg.mode
    nominal_hz = cfg.center_hz if cfg.center_hz is not None else _infer_nominal_center_hz(m)
    clamped_hz = max(0.02, min(0.45 * rate_hz, nominal_hz))
    return mode, clamped_hz


def _sample_at(
    values: list[int | float],
    layout: SampleLayout,
    chan_pos: int,
    chan_count: int,
    sample_count: int,
    sample_idx: int,
) -> float:
    """Read one channel sample from a channel-major or interleaved frame."""
    if layout is SampleLayout.CHANNEL_MAJOR:
        flat_idx = chan_pos * sample_count + sample_idx
    else:
        flat_idx = sample_idx * chan_count + chan_pos
    return float(values[flat_idx])


def _channel_quality_flags(frame: SignalFrame, channel_index: int) -> tuple[bool, bool]:
    """Collect invalid and warning flags applicable to the selected channel."""
    invalid = False
    warning = False
    for item in frame.quality:
        if item.channel_index is None or item.channel_index == channel_index:
            if item.severity is QualitySeverity.INVALID:
                invalid = True
            elif item.severity is QualitySeverity.WARNING:
                warning = True
    return invalid, warning


class ReferenceSensorProjector:
    """Pure-Python IEEE-754 mirror of ``fluctara_signal::SensorProjector``."""

    def __init__(self) -> None:
        """Start with no channel configured, no state and no active stream."""
        self._configs: dict[tuple[str, int], ChannelProjectionConfig] = {}
        self._states: dict[tuple[str, int], _ChannelState] = {}
        self._active_streams: set[str] = set()
        self._pairs: dict[tuple[str, str], _PairAccumulator] = {}

    def configure_channel(
        self,
        stream_id: str,
        channel_index: int,
        config: ChannelProjectionConfig,
    ) -> None:
        """Bind or update :class:`ChannelProjectionConfig` for ``(stream_id, channel_index)``."""
        if (
            not stream_id
            or len(stream_id) > 128
            or any(ord(ch) < 32 or 127 <= ord(ch) <= 159 for ch in stream_id)
        ):
            raise SensorProjectorRefusalError("stream_id must be 1..=128 non-control characters")
        index = _checked_index(channel_index, "channel_index", 65_535)
        self._configs[(stream_id, index)] = config.normalised()

    def ingest_frame_json(self, frame_json: str) -> dict[str, Any]:
        """Parse and validate JSON as a :class:`SignalFrame` and project all channels."""
        try:
            raw = json.loads(frame_json)
            frame = SignalFrame.model_validate(raw)
        except (ValueError, TypeError, ValidationError) as exc:
            raise SensorProjectorRefusalError("invalid signal frame payload") from exc
        return self.ingest_frame(frame)

    @staticmethod
    def _missing_samples(frame: SignalFrame, sample_count: int) -> tuple[list[bool], int]:
        """Count each missing sample once even when reported gaps overlap."""
        missing_mask = [False] * sample_count
        for span in frame.missing:
            for idx in range(int(span.offset), int(span.offset + span.length)):
                missing_mask[idx] = True
        missing_count = sum(1 for flag in missing_mask if flag)
        return missing_mask, missing_count

    def _admit_stream(self, frame: SignalFrame) -> float:
        """Check the rate before reserving a stream and return the accepted rate in hertz."""
        rate_hz = frame.sampling_rate.numerator_hz / frame.sampling_rate.denominator
        if (
            not math.isfinite(rate_hz)
            or not MIN_SAMPLING_RATE_HZ <= rate_hz <= MAX_SAMPLING_RATE_HZ
        ):
            raise SensorProjectorRefusalError(
                f"sampling rate {rate_hz} Hz is outside supported [1.0, 4000.0] Hz range"
            )
        stream_id = frame.stream_id
        if (
            stream_id not in self._active_streams
            and len(self._active_streams) >= MAX_SENSOR_STREAMS
        ):
            raise SensorProjectorRefusalError("sensor projector stream capacity (64) exhausted")
        self._active_streams.add(stream_id)
        return rate_hz

    def ingest_frame(self, frame: SignalFrame) -> dict[str, Any]:
        """Validate sampling-rate and stream bounds and causally project ``frame``."""
        rate_hz = self._admit_stream(frame)
        stream_id = frame.stream_id
        sample_count = int(frame.sample_count)
        chan_count = len(frame.channels)
        missing_mask, missing_count = self._missing_samples(frame, sample_count)
        clock_sigma_s = float(frame.time.uncertainty_ns) * 1.0e-9
        missing_sigma_s = float(missing_count) / rate_hz

        projected: list[dict[str, Any]] = []
        kuramoto_updates: list[KuramotoObsTuple] = []
        touched_keys: list[tuple[str, int]] = []
        values = frame.samples.values

        for pos, descriptor in enumerate(frame.channels):
            key = (stream_id, int(descriptor.index))
            cfg = self._configs.get(key)
            if cfg is None:
                if descriptor.measure_id in _ANCILLARY_MEASURES:
                    self._states.pop(key, None)
                    continue
                cfg = ChannelProjectionConfig()
            resolved_mode, f0_eff = _resolve_mode_and_center_hz(cfg, descriptor, rate_hz)
            has_invalid, has_warning = _channel_quality_flags(frame, int(descriptor.index))

            # Samples marked invalid move no filter; the phase runs on as over a missing span.
            skipped = [True] * sample_count if has_invalid else missing_mask

            state = self._states.setdefault(key, _ChannelState())
            if resolved_mode == "interval_beat_to_phase":
                self._update_ibi(
                    state,
                    values,
                    frame.layout,
                    pos,
                    chan_count,
                    sample_count,
                    skipped,
                    rate_hz,
                    descriptor.unit_ucum,
                )
            else:
                self._update_pll(
                    state,
                    values,
                    frame.layout,
                    pos,
                    chan_count,
                    sample_count,
                    skipped,
                    rate_hz,
                    f0_eff,
                )

            valid_ratio = float(sample_count - missing_count) / float(sample_count)
            warn_scale = 0.5 if has_warning else 1.0
            if has_invalid or valid_ratio == 0.0 or state.valid_samples == 0:
                quality = 0.0
            elif resolved_mode == "interval_beat_to_phase":
                stability = math.exp(-2.5 * state.ibi_rel_jitter)
                quality = max(0.0, min(1.0, stability * valid_ratio * warn_scale))
            else:
                r_pll = max(0.0, min(1.0, math.hypot(state.coh_cos, state.coh_sin)))
                warmup_tau = max(4.0, 0.5 * rate_hz)
                warmup = 1.0 - math.exp(-float(state.valid_samples) / warmup_tau)
                sig_gate = 1.0 if state.amp_est > 1.0e-9 else 0.0
                quality = max(0.0, min(1.0, r_pll * warmup * valid_ratio * warn_scale * sig_gate))

            state.last_quality = quality
            state.last_latency_s = cfg.transport_latency_s

            sigma_tau_s = math.sqrt(
                clock_sigma_s * clock_sigma_s
                + cfg.transport_jitter_s * cfg.transport_jitter_s
                + missing_sigma_s * missing_sigma_s
            )
            delta_phi_rad = state.omega_est * sigma_tau_s
            if quality < MIN_ACTIVE_QUALITY:
                tier: RoutingTierLiteral = "inactive"
            elif delta_phi_rad <= TIER1_MAX_PHASE_UNCERTAINTY_RAD:
                tier = "tier1_sub_cycle_phase_lock"
            else:
                tier = "tier2_macro_control"

            kuramoto_obs: KuramotoObsTuple | None = None
            if cfg.kuramoto_obs_idx is not None:
                eff_q = quality if tier == "tier1_sub_cycle_phase_lock" else 0.0
                kuramoto_obs = (
                    cfg.kuramoto_obs_idx,
                    state.phase_est,
                    state.omega_est,
                    eff_q,
                    cfg.transport_latency_s,
                )
                kuramoto_updates.append(kuramoto_obs)

            touched_keys.append(key)
            projected.append(
                {
                    "stream_id": stream_id,
                    "channel_index": int(descriptor.index),
                    "channel_id": descriptor.channel_id,
                    "measure_id": descriptor.measure_id,
                    "unit_ucum": descriptor.unit_ucum,
                    "resolved_mode": resolved_mode,
                    "phase_rad": state.phase_est,
                    "amplitude": state.amp_est,
                    "omega_rad_s": state.omega_est,
                    "quality": quality,
                    "sigma_tau_s": sigma_tau_s,
                    "delta_phi_rad": delta_phi_rad,
                    "latency_s": cfg.transport_latency_s,
                    "tier": tier,
                    "kuramoto_obs": kuramoto_obs,
                }
            )

        self._accumulate_shrinkage(touched_keys)
        return {
            "schema": SENSOR_PROJECTOR_SCHEMA_V1,
            "frame_id": frame.frame_id,
            "stream_id": stream_id,
            "sample_rate_hz": rate_hz,
            "channels": projected,
            "kuramoto_updates": kuramoto_updates,
        }

    def unplug_stream(self, stream_id: str) -> list[KuramotoObsTuple]:
        """Hot-unplug ``stream_id`` and return zero-quality Kuramoto slot updates."""
        self._active_streams.discard(stream_id)
        state_keys = sorted(k for k in self._states if k[0] == stream_id)
        updates: list[KuramotoObsTuple] = []
        seen_obs: set[int] = set()
        for key in state_keys:
            prev = self._states.pop(key)
            cfg = self._configs.get(key)
            if (
                cfg is not None
                and cfg.kuramoto_obs_idx is not None
                and cfg.kuramoto_obs_idx not in seen_obs
            ):
                seen_obs.add(cfg.kuramoto_obs_idx)
                updates.append(
                    (
                        cfg.kuramoto_obs_idx,
                        prev.phase_est,
                        prev.omega_est,
                        0.0,
                        prev.last_latency_s,
                    )
                )
        for (s, _), cfg in sorted(self._configs.items()):
            if (
                s == stream_id
                and cfg.kuramoto_obs_idx is not None
                and cfg.kuramoto_obs_idx not in seen_obs
            ):
                seen_obs.add(cfg.kuramoto_obs_idx)
                updates.append((cfg.kuramoto_obs_idx, 0.0, 0.0, 0.0, cfg.transport_latency_s))
        return updates

    def active_stream_count(self) -> int:
        """Return the number of currently active sensor streams."""
        return len(self._active_streams)

    def empirical_shrinkage_pairs(self) -> list[dict[str, Any]]:
        """Return Tier-3 empirical ``PLV`` and ``wPLI`` summaries across active channel pairs."""
        out: list[dict[str, Any]] = []
        for (src_key, dst_key), acc in sorted(self._pairs.items()):
            plv = max(0.0, min(1.0, math.hypot(acc.sum_cos, acc.sum_sin) / float(acc.count)))
            wpli = (
                max(0.0, min(1.0, abs(acc.sum_im) / acc.sum_abs_im))
                if acc.sum_abs_im > 1.0e-18
                else 0.0
            )
            out.append(
                {
                    "src_key": src_key,
                    "dst_key": dst_key,
                    "sample_count": acc.count,
                    "plv": plv,
                    "wpli": wpli,
                    "mean_phase_diff_rad": math.atan2(acc.sum_sin, acc.sum_cos),
                }
            )
        return out

    def reset(self) -> None:
        """Clear all active stream states and empirical shrinkage accumulators."""
        self._states.clear()
        self._active_streams.clear()
        self._pairs.clear()

    @staticmethod
    def _dc_blocker_phase_lead(alpha_dc: float, omega_rad_s: float, dt: float) -> float:
        """Compute the DC blocker’s phase lead at the given angular frequency and time step."""
        w_dt = max(1.0e-12, min(math.pi - 1.0e-12, omega_rad_s * dt))
        half = 0.5 * w_dt
        return math.atan2(alpha_dc * math.cos(half), (2.0 - alpha_dc) * math.sin(half))

    @staticmethod
    def _update_pll(
        state: _ChannelState,
        values: list[int | float],
        layout: SampleLayout,
        chan_pos: int,
        chan_count: int,
        sample_count: int,
        missing_mask: list[bool],
        rate_hz: float,
        f0_eff: float,
    ) -> None:
        """Advance the channel filter and phase-locked loop over the sampled signal."""
        dt = 1.0 / rate_hz
        omega0 = math.tau * f0_eff
        if not state.initialized or abs(state.last_omega0 - omega0) > 1.0e-9:
            state.omega_nco = omega0
            state.omega_est = omega0
            state.last_omega0 = omega0

        f_dc = min(0.05 * f0_eff, 0.5)
        alpha_dc = -math.expm1(-math.tau * f_dc * dt)
        b_lp = min(0.35 * f0_eff, 0.20 * rate_hz)
        alpha_lp = 1.0 - math.exp(-math.tau * b_lp * dt)
        w_pll = math.tau * min(0.15 * f0_eff, 0.08 * rate_hz)
        kp = _SQRT_2 * w_pll
        ki = w_pll * w_pll
        alpha_q = 1.0 - math.exp(-math.tau * min(0.20 * f0_eff, 0.10 * rate_hz) * dt)

        for s in range(sample_count):
            if missing_mask[s]:
                state.phi_nco = _wrap_tau(state.phi_nco + state.omega_nco * dt)
                phi_dc = ReferenceSensorProjector._dc_blocker_phase_lead(
                    alpha_dc, state.omega_nco, dt
                )
                state.phase_est = _wrap_tau(state.phi_nco - phi_dc)
                continue
            x = _sample_at(values, layout, chan_pos, chan_count, sample_count, s)
            if not state.initialized:
                state.dc_mean = x
                state.initialized = True
            state.dc_mean += alpha_dc * (x - state.dc_mean)
            x_zero = x - state.dc_mean
            sin_p = math.sin(state.phi_nco)
            cos_p = math.cos(state.phi_nco)
            u_i = 2.0 * x_zero * cos_p
            u_q = -2.0 * x_zero * sin_p

            state.i1 += alpha_lp * (u_i - state.i1)
            state.q1 += alpha_lp * (u_q - state.q1)
            state.i2 += alpha_lp * (state.i1 - state.i2)
            state.q2 += alpha_lp * (state.q1 - state.q2)

            amp = math.hypot(state.i2, state.q2)
            err = math.atan2(state.q2, state.i2) if amp > 1.0e-12 else 0.0
            state.coh_cos += alpha_q * (math.cos(err) - state.coh_cos)
            state.coh_sin += alpha_q * (math.sin(err) - state.coh_sin)

            phi_dc = ReferenceSensorProjector._dc_blocker_phase_lead(alpha_dc, state.omega_nco, dt)
            state.amp_est = amp
            state.phase_est = _wrap_tau(state.phi_nco + err - phi_dc)
            state.omega_nco = max(0.5 * omega0, min(1.5 * omega0, state.omega_nco + ki * err * dt))
            omega_inst = max(0.25 * omega0, min(2.0 * omega0, state.omega_nco + kp * err))
            state.omega_est = omega_inst
            state.phi_nco = _wrap_tau(state.phi_nco + omega_inst * dt)
            state.valid_samples += 1

    @staticmethod
    def _update_ibi(
        state: _ChannelState,
        values: list[int | float],
        layout: SampleLayout,
        chan_pos: int,
        chan_count: int,
        sample_count: int,
        missing_mask: list[bool],
        rate_hz: float,
        unit_ucum: str,
    ) -> None:
        """Update beat phase from interbeat intervals supplied in seconds or milliseconds."""
        unit_scale_ms = 1_000.0 if unit_ucum.lower() == "s" else 1.0
        dt = 1.0 / rate_hz
        for s in range(sample_count):
            if missing_mask[s]:
                state.phase_est = _wrap_tau(state.phase_est + state.omega_est * dt)
                continue
            ibi_ms = (
                _sample_at(values, layout, chan_pos, chan_count, sample_count, s) * unit_scale_ms
            )
            if 200.0 <= ibi_ms <= 3_000.0:
                rr_s = ibi_ms * 1.0e-3
                omega_beat = math.tau / rr_s
                if state.valid_samples > 0 and state.amp_est > 0.0:
                    rel_diff = abs(ibi_ms - state.amp_est) / state.amp_est
                    state.ibi_rel_jitter += 0.25 * (rel_diff - state.ibi_rel_jitter)
                state.initialized = True
                state.amp_est = ibi_ms
                state.omega_est = omega_beat
                state.phase_est = 0.0
                state.valid_samples += 1
            elif state.initialized:
                elapsed_s = (
                    ibi_ms * 1.0e-3 if math.isfinite(ibi_ms) and 0.0 < ibi_ms <= 60_000.0 else dt
                )
                state.phase_est = _wrap_tau(state.phase_est + state.omega_est * elapsed_s)

    def _accumulate_shrinkage(self, touched_keys: list[tuple[str, int]]) -> None:
        """Accumulate pairwise phase statistics for active channels touched by this update."""
        touched_set = set(touched_keys)
        active = [
            (k, f"{k[0]}:{k[1]}", st.phase_est, st.amp_est, st.last_quality)
            for k, st in sorted(self._states.items())
            if k[0] in self._active_streams and st.last_quality >= MIN_ACTIVE_QUALITY
        ]
        for i in range(len(active)):
            for j in range(i + 1, len(active)):
                if active[i][0] not in touched_set and active[j][0] not in touched_set:
                    continue
                first, second = (
                    (active[i], active[j])
                    if active[i][1] <= active[j][1]
                    else (active[j], active[i])
                )
                pair_key = (first[1], second[1])
                if pair_key not in self._pairs and len(self._pairs) >= _MAX_SHRINKAGE_PAIRS:
                    continue
                dtheta = first[2] - second[2]
                sin_d = math.sin(dtheta)
                cos_d = math.cos(dtheta)
                weight = max(1.0e-12, first[3] * second[3]) * first[4] * second[4]
                acc = self._pairs.setdefault(pair_key, _PairAccumulator())
                acc.count += 1
                acc.sum_cos += cos_d
                acc.sum_sin += sin_d
                acc.sum_im += weight * sin_d
                acc.sum_abs_im += abs(weight * sin_d)


class SensorProjectorBridge:
    """Polyglot bridge selecting ``RustSensorProjector`` or :class:`ReferenceSensorProjector`."""

    def __init__(self, *, prefer_rust: bool = True) -> None:
        """Use the compiled projector when preferred and the engine is installed, else Python.

        Raises ``RuntimeError`` when the engine is installed but lacks ``RustSensorProjector``.
        """
        has_engine, rust_cls = _probe_rust_sensor_projector() if prefer_rust else (False, None)
        if prefer_rust and has_engine:
            if rust_cls is None:
                raise RuntimeError(
                    "fluctara_engine.RustSensorProjector unavailable; rebuild with: "
                    "maturin develop --release --locked "
                    "-m fluctara-rs/crates/fluctara-python/Cargo.toml"
                )
            self._rust: Any = rust_cls()
            self._py: ReferenceSensorProjector | None = None
            self._has_rust = True
        else:
            self._rust = None
            self._py = ReferenceSensorProjector()
            self._has_rust = False

    @property
    def has_rust(self) -> bool:
        """Return whether execution runs on compiled ``RustSensorProjector``."""
        return self._has_rust

    @property
    def backend_name(self) -> str:
        """Return the identifier of the active projector implementation."""
        return (
            "rust-sensor-projector-v1" if self._has_rust else "python-reference-sensor-projector-v1"
        )

    def configure_channel(
        self,
        stream_id: str,
        channel_index: int,
        config: ChannelProjectionConfig,
    ) -> None:
        """Configure causal phase extraction and optional Kuramoto slot binding."""
        if self._rust is not None:
            config = config.normalised()
            channel_index = _checked_index(channel_index, "channel_index", 65_535)
            try:
                self._rust.configure_channel(
                    stream_id,
                    channel_index,
                    config.mode,
                    config.center_hz,
                    config.transport_latency_s,
                    config.transport_jitter_s,
                    config.kuramoto_obs_idx,
                )
            except ValueError as exc:
                raise SensorProjectorRefusalError(str(exc)) from exc
        else:
            assert self._py is not None
            self._py.configure_channel(stream_id, channel_index, config)

    def ingest_frame(self, frame: SignalFrame) -> dict[str, Any]:
        """Project one validated :class:`SignalFrame` on the active backend."""
        if self._rust is not None:
            frame_json = frame.model_dump_json(by_alias=True)
            try:
                res: dict[str, Any] = self._rust.ingest_frame_json(frame_json)
            except ValueError as exc:
                raise SensorProjectorRefusalError(str(exc)) from exc
            return res
        assert self._py is not None
        return self._py.ingest_frame(frame)

    def unplug_stream(self, stream_id: str) -> list[KuramotoObsTuple]:
        """Hot-unplug ``stream_id`` and return zero-quality Kuramoto updates."""
        if self._rust is not None:
            raw: list[KuramotoObsTuple] = self._rust.unplug_stream(stream_id)
            return list(raw)
        assert self._py is not None
        return self._py.unplug_stream(stream_id)

    def active_stream_count(self) -> int:
        """Return the number of currently active sensor streams."""
        if self._rust is not None:
            return int(self._rust.active_stream_count())
        assert self._py is not None
        return self._py.active_stream_count()

    def empirical_shrinkage_pairs(self) -> list[dict[str, Any]]:
        """Return Tier-3 empirical ``PLV`` and ``wPLI`` summaries across active channels."""
        if self._rust is not None:
            pairs: list[dict[str, Any]] = self._rust.empirical_shrinkage_pairs()
            return list(pairs)
        assert self._py is not None
        return self._py.empirical_shrinkage_pairs()

    def reset(self) -> None:
        """Clear all active stream states and shrinkage accumulators."""
        if self._rust is not None:
            self._rust.reset()
        else:
            assert self._py is not None
            self._py.reset()


@dataclass
class SensorBusRouter:
    """Route live ``fluctara.frame.v1`` streams into Tier 1/2/3 control and Kuramoto $H_{ik}$."""

    projector: SensorProjectorBridge = field(default_factory=SensorProjectorBridge)
    _kuramoto: CompiledKuramotoBridge | None = field(default=None, init=False)
    #: The Kuramoto observation slot of each bound channel, by stream.
    _bindings: dict[str, dict[int, int]] = field(default_factory=dict, init=False)
    _latest_by_stream: dict[str, list[dict[str, Any]]] = field(default_factory=dict, init=False)

    def attach_kuramoto(self, bridge: CompiledKuramotoBridge | None) -> None:
        """Attach or detach a :class:`CompiledKuramotoBridge` receiving Tier-1 $H_{ik}$ slots."""
        self._kuramoto = bridge

    @property
    def has_kuramoto(self) -> bool:
        """Return whether a :class:`CompiledKuramotoBridge` is attached."""
        return self._kuramoto is not None

    def configure_channel(
        self,
        stream_id: str,
        channel_index: int,
        config: ChannelProjectionConfig,
    ) -> None:
        """Configure channel projection parameters and record bound Kuramoto observation slots.

        A slot that no channel feeds any more is zeroed, so that the last observation of a
        channel does not go on driving the oscillators.
        """
        self.projector.configure_channel(stream_id, channel_index, config)
        bound = self._bindings.setdefault(stream_id, {})
        released = bound.pop(channel_index, None)
        if config.kuramoto_obs_idx is not None:
            bound[channel_index] = config.kuramoto_obs_idx
        if released is not None and released not in self._fed_slots():
            self._zero_slots([released])

    def _fed_slots(self) -> set[int]:
        """Return every observation slot that a channel of any stream feeds."""
        return {slot for bound in self._bindings.values() for slot in bound.values()}

    def _zero_slots(self, slots: list[int]) -> list[KuramotoObsTuple]:
        """Give observation slots the quality 0 and return the updates."""
        updates = [(slot, 0.0, 0.0, 0.0, 0.0) for slot in slots]
        if updates and self._kuramoto is not None:
            self._apply_kuramoto_updates(updates)
        return updates

    def bound_channels(self, stream_id: str) -> frozenset[int]:
        """Return the channels of a stream that feed a Kuramoto observation slot."""
        return frozenset(self._bindings.get(stream_id, ()))

    def project_admitted_frame(self, frame: SignalFrame) -> dict[str, Any]:
        """Project an admitted :class:`SignalFrame` and forward Tier-1 updates to Kuramoto."""
        result = self.projector.ingest_frame(frame)
        self._latest_by_stream[frame.stream_id] = list(result["channels"])
        updates: list[KuramotoObsTuple] = list(result["kuramoto_updates"])
        if updates and self._kuramoto is not None:
            self._apply_kuramoto_updates(updates)
        return result

    def hold_stream(self, stream_id: str) -> list[KuramotoObsTuple]:
        """Zero bound Kuramoto slots when a stream's trust gate enters ``HOLD`` or ``OFF``."""
        return self._zero_slots(sorted(set(self._bindings.get(stream_id, {}).values())))

    def unplug_stream(self, stream_id: str) -> list[KuramotoObsTuple]:
        """Hot-unplug ``stream_id`` mid-session without phase discontinuities."""
        self._latest_by_stream.pop(stream_id, None)
        updates = self.projector.unplug_stream(stream_id)
        if updates and self._kuramoto is not None:
            self._apply_kuramoto_updates(updates)
        return updates

    def reset(self) -> None:
        """Reset all active stream states and clear cached summaries."""
        self._latest_by_stream.clear()
        self.projector.reset()
        self._zero_slots(sorted(self._fed_slots()))

    def summary(self) -> dict[str, Any]:
        """Return active streams, latest per-channel Tier 1/2 states, and Tier-3 shrinkage pairs."""
        return {
            "schema": SENSOR_PROJECTOR_SCHEMA_V1,
            "backend": self.projector.backend_name,
            "active_stream_count": self.projector.active_stream_count(),
            "has_kuramoto": self._kuramoto is not None,
            "streams": {k: list(v) for k, v in sorted(self._latest_by_stream.items())},
            "empirical_shrinkage_pairs": self.projector.empirical_shrinkage_pairs(),
        }

    def _apply_kuramoto_updates(self, updates: list[KuramotoObsTuple]) -> None:
        """Send observations within the configured channel bounds to the Kuramoto model."""
        assert self._kuramoto is not None
        max_obs = int(self._kuramoto.artifact.payload["observation_channel_count"])
        bounded = [u for u in updates if 0 <= u[0] < max_obs]
        if bounded:
            self._kuramoto.set_observations(bounded)


__all__ = [
    "MAX_KURAMOTO_OBS_CHANNELS",
    "MAX_SAMPLING_RATE_HZ",
    "MAX_SENSOR_STREAMS",
    "MIN_ACTIVE_QUALITY",
    "MIN_SAMPLING_RATE_HZ",
    "SENSOR_PROJECTOR_SCHEMA_V1",
    "TIER1_MAX_PHASE_UNCERTAINTY_RAD",
    "ChannelProjectionConfig",
    "EstimatorModeLiteral",
    "KuramotoObsTuple",
    "ReferenceSensorProjector",
    "RoutingTierLiteral",
    "SensorBusRouter",
    "SensorProjectorBridge",
    "SensorProjectorRefusalError",
]
