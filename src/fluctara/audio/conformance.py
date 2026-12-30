# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
"""EBU Mode loudness observations over decoded frame-major PCM.

The implementation follows ITU-R BS.1770-5 and the file-based portions of EBU
Tech 3341/3342. Passing the supported minimum-requirement vectors is bounded
engineering evidence, not an EBU certification, logo grant, hearing-safety
finding, perceptual claim, or proof of accuracy outside the tested surface.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
import numpy.typing as npt

from fluctara.audio.rate_profiles import audio_rate_profile

FloatArray = npt.NDArray[np.float64]


class ChannelRole(StrEnum):
    """BS.1770 channel role used to select the declared energy weight."""

    LEFT = "left"
    RIGHT = "right"
    CENTRE = "centre"
    LOW_FREQUENCY_EFFECTS = "low_frequency_effects"
    LEFT_SURROUND = "left_surround"
    RIGHT_SURROUND = "right_surround"


_ROLE_WEIGHT = {
    ChannelRole.LEFT: 1.0,
    ChannelRole.RIGHT: 1.0,
    ChannelRole.CENTRE: 1.0,
    ChannelRole.LOW_FREQUENCY_EFFECTS: 0.0,
    ChannelRole.LEFT_SURROUND: 1.41,
    ChannelRole.RIGHT_SURROUND: 1.41,
}


@dataclass(frozen=True)
class EbuModeMeasurement:
    """File-based EBU Mode measures for one complete PCM object."""

    integrated_lufs: float | None
    maximum_momentary_lufs: float | None
    maximum_short_term_lufs: float | None
    loudness_range_lu: float | None
    maximum_true_peak_dbtp: float | None
    sample_rate_hz: int
    channel_roles: tuple[ChannelRole, ...]
    authority: str = (
        "supported EBU minimum-requirement measurement; not certification, hearing safety, "
        "efficacy, or accuracy outside the tested surface"
    )


def default_channel_roles(channel_count: int) -> tuple[ChannelRole, ...]:
    """Resolve only unambiguous mono, stereo, 5.0 and conventional 5.1 layouts."""
    layouts = {
        1: (ChannelRole.CENTRE,),
        2: (ChannelRole.LEFT, ChannelRole.RIGHT),
        5: (
            ChannelRole.LEFT,
            ChannelRole.RIGHT,
            ChannelRole.CENTRE,
            ChannelRole.LEFT_SURROUND,
            ChannelRole.RIGHT_SURROUND,
        ),
        6: (
            ChannelRole.LEFT,
            ChannelRole.RIGHT,
            ChannelRole.CENTRE,
            ChannelRole.LOW_FREQUENCY_EFFECTS,
            ChannelRole.LEFT_SURROUND,
            ChannelRole.RIGHT_SURROUND,
        ),
    }
    try:
        return layouts[channel_count]
    except KeyError as error:
        raise ValueError("channel roles are required for this channel count") from error


def _k_weighting_sos(sample_rate_hz: int) -> FloatArray:
    """Build the two K-weighting filter sections for sample rates of at least 8 kHz."""
    if sample_rate_hz < 8_000:
        raise ValueError("sample rate must be positive and at least 8000 Hz")
    frequency_hz = 1_681.974_450_955_533
    gain_db = 3.999_843_853_973_347
    q = 0.707_175_236_955_419_6
    tangent = math.tan(math.pi * frequency_hz / sample_rate_hz)
    high_gain = 10.0 ** (gain_db / 20.0)
    middle_gain = high_gain**0.499_666_774_154_541_6
    denominator = 1.0 + tangent / q + tangent * tangent
    stage1 = [
        (high_gain + middle_gain * tangent / q + tangent * tangent) / denominator,
        2.0 * (tangent * tangent - high_gain) / denominator,
        (high_gain - middle_gain * tangent / q + tangent * tangent) / denominator,
        1.0,
        2.0 * (tangent * tangent - 1.0) / denominator,
        (1.0 - tangent / q + tangent * tangent) / denominator,
    ]

    hp_frequency_hz = 38.135_470_876_024_44
    hp_q = 0.500_327_037_323_877_3
    hp_tangent = math.tan(math.pi * hp_frequency_hz / sample_rate_hz)
    hp_denominator = 1.0 + hp_tangent / hp_q + hp_tangent * hp_tangent
    if sample_rate_hz == 48_000:
        stage2_scale = 1.0
    else:
        ref_tangent = math.tan(math.pi * hp_frequency_hz / 48_000.0)
        ref_denominator = 1.0 + ref_tangent / hp_q + ref_tangent * ref_tangent
        stage2_scale = ref_denominator / hp_denominator
    stage2 = [
        stage2_scale,
        -2.0 * stage2_scale,
        stage2_scale,
        1.0,
        2.0 * (hp_tangent * hp_tangent - 1.0) / hp_denominator,
        (1.0 - hp_tangent / hp_q + hp_tangent * hp_tangent) / hp_denominator,
    ]
    return np.array([stage1, stage2], dtype=np.float64)


def _weighted_power(
    samples: FloatArray,
    sample_rate_hz: int,
    channel_roles: Sequence[ChannelRole],
) -> FloatArray:
    """Sum the weighted squared amplitudes of K-filtered channels for each frame."""
    from scipy.signal import sosfilt

    sos = _k_weighting_sos(sample_rate_hz)
    power = np.zeros(samples.shape[0], dtype=np.float64)
    for index, role in enumerate(channel_roles):
        weight = _ROLE_WEIGHT[role]
        if weight == 0.0:
            continue
        filtered = np.asarray(sosfilt(sos, samples[:, index]), dtype=np.float64)
        power += weight * np.square(filtered)
    return power


def _loudness(energy: float) -> float | None:
    """Convert positive mean energy to loudness and return no value for silence."""
    return -0.691 + 10.0 * math.log10(energy) if energy > 0.0 else None


def _window_energies(power: FloatArray, frames: int, hop: int) -> FloatArray:
    """Average power over complete windows at the specified hop interval."""
    if frames <= 0 or hop <= 0 or power.size < frames:
        return np.empty(0, dtype=np.float64)
    starts = np.arange(0, power.size - frames + 1, hop)
    inv_frames = 1.0 / float(frames)
    # Subtraction-free chunked suffix+prefix block sums prevent cumulative cancellation.
    out = np.empty(starts.size, dtype=np.float64)
    num_blocks = (int(starts[-1]) // frames) + 1
    out_idx = 0
    for block in range(num_blocks):
        block_start = block * frames
        block_end = block_start + frames
        # Slice all requested starts lying in [block_start, block_end).
        end_idx = out_idx
        while end_idx < starts.size and int(starts[end_idx]) < block_end:
            end_idx += 1
        if end_idx == out_idx:
            continue
        offsets = starts[out_idx:end_idx] - block_start
        suffix = np.cumsum(power[block_start:block_end][::-1], dtype=np.float64)[::-1]
        max_off = int(offsets[-1])
        if max_off > 0:
            prefix = np.concatenate(
                (
                    np.zeros(1, dtype=np.float64),
                    np.cumsum(power[block_end : block_end + max_off], dtype=np.float64),
                )
            )
            out[out_idx:end_idx] = (suffix[offsets] + prefix[offsets]) * inv_frames
        else:
            out[out_idx:end_idx] = suffix[offsets] * inv_frames
        out_idx = end_idx
    return out


def _maximum_window_loudness(power: FloatArray, frames: int) -> float | None:
    """Find the loudness of the highest-energy complete window of the requested length."""
    if frames <= 0 or power.size < frames:
        return None
    inv_frames = 1.0 / float(frames)
    max_start = power.size - frames
    best = 0.0
    num_blocks = (max_start // frames) + 1
    for block in range(num_blocks):
        block_start = block * frames
        block_end = block_start + frames
        count = min(frames, max_start - block_start + 1)
        suffix = np.cumsum(power[block_start:block_end][::-1], dtype=np.float64)[::-1][:count]
        if count > 1:
            prefix = np.concatenate(
                (
                    np.zeros(1, dtype=np.float64),
                    np.cumsum(power[block_end : block_end + count - 1], dtype=np.float64),
                )
            )
            block_max = float(np.max(suffix + prefix))
        else:
            block_max = float(suffix[0])
        if block_max > best:
            best = block_max
    return _loudness(best * inv_frames)


def _integrated_loudness_from_power(power: FloatArray, sample_rate_hz: int) -> float | None:
    """Gate overlapping 400 ms blocks to calculate integrated loudness."""
    block = max(1, round(0.4 * sample_rate_hz))
    hop = max(1, round(0.1 * sample_rate_hz))
    energies = _window_energies(power, block, hop)
    absolute = np.array(
        [energy for energy in energies if (_loudness(float(energy)) or -math.inf) >= -70.0]
    )
    if not absolute.size:
        return None
    relative_gate = (_loudness(float(np.mean(absolute))) or -math.inf) - 10.0
    gated = np.array(
        [energy for energy in absolute if (_loudness(float(energy)) or -math.inf) >= relative_gate]
    )
    return _loudness(float(np.mean(gated))) if gated.size else None


def _loudness_range_from_power(power: FloatArray, sample_rate_hz: int) -> float | None:
    """Measure the spread between the 10th and 95th percentiles of gated short-term loudness."""
    energies = _window_energies(power, round(3.0 * sample_rate_hz), round(0.1 * sample_rate_hz))
    levels: FloatArray = np.array(
        [level for energy in energies if (level := _loudness(float(energy))) is not None],
        dtype=np.float64,
    )
    absolute = levels[levels >= -70.0]
    if not absolute.size:
        return None
    integrated = 10.0 * math.log10(float(np.mean(np.power(10.0, absolute / 10.0))))
    gated = np.sort(absolute[absolute >= integrated - 20.0])

    def percentile_index(percent: int) -> int:
        """Round the requested percentile to the nearest index in the sorted gated values."""
        return math.floor((gated.size - 1) * percent / 100.0 + 0.5)

    return float(gated[percentile_index(95)] - gated[percentile_index(10)])


def maximum_momentary_loudness(
    samples: FloatArray,
    sample_rate_hz: int,
    channel_roles: Sequence[ChannelRole] | None = None,
) -> float | None:
    """Return the highest file-based 400 ms rectangular-window loudness."""
    samples, roles = _validated_samples(samples, channel_roles)
    power = _weighted_power(samples, sample_rate_hz, roles)
    return _maximum_window_loudness(power, round(0.4 * sample_rate_hz))


def maximum_short_term_loudness(
    samples: FloatArray,
    sample_rate_hz: int,
    channel_roles: Sequence[ChannelRole] | None = None,
) -> float | None:
    """Return the highest file-based 3 s rectangular-window loudness."""
    samples, roles = _validated_samples(samples, channel_roles)
    power = _weighted_power(samples, sample_rate_hz, roles)
    return _maximum_window_loudness(power, round(3.0 * sample_rate_hz))


def integrated_loudness(
    samples: FloatArray,
    sample_rate_hz: int,
    channel_roles: Sequence[ChannelRole] | None = None,
) -> float | None:
    """Measure gated integrated loudness according to ITU-R BS.1770-5."""
    samples, roles = _validated_samples(samples, channel_roles)
    power = _weighted_power(samples, sample_rate_hz, roles)
    return _integrated_loudness_from_power(power, sample_rate_hz)


def loudness_range(
    samples: FloatArray,
    sample_rate_hz: int,
    channel_roles: Sequence[ChannelRole] | None = None,
) -> float | None:
    """Measure EBU Tech 3342 loudness range using 3 s blocks at 10 Hz."""
    samples, roles = _validated_samples(samples, channel_roles)
    power = _weighted_power(samples, sample_rate_hz, roles)
    return _loudness_range_from_power(power, sample_rate_hz)


_TRUE_PEAK_FIR = np.array(
    [
        [
            0.001708984375,
            0.010986328125,
            -0.0196533203125,
            0.033203125,
            -0.0594482421875,
            0.1373291015625,
            0.97216796875,
            -0.102294921875,
            0.047607421875,
            -0.026611328125,
            0.014892578125,
            -0.00830078125,
        ],
        [
            -0.0291748046875,
            0.029296875,
            -0.0517578125,
            0.089111328125,
            -0.16650390625,
            0.465087890625,
            0.77978515625,
            -0.2003173828125,
            0.1015625,
            -0.0582275390625,
            0.0330810546875,
            -0.0189208984375,
        ],
        [
            -0.0189208984375,
            0.0330810546875,
            -0.0582275390625,
            0.1015625,
            -0.2003173828125,
            0.77978515625,
            0.465087890625,
            -0.16650390625,
            0.089111328125,
            -0.0517578125,
            0.029296875,
            -0.0291748046875,
        ],
        [
            -0.00830078125,
            0.014892578125,
            -0.026611328125,
            0.047607421875,
            -0.102294921875,
            0.97216796875,
            0.1373291015625,
            -0.0594482421875,
            0.033203125,
            -0.0196533203125,
            0.010986328125,
            0.001708984375,
        ],
    ],
    dtype=np.float64,
)


_TRUE_PEAK_FIR_2X = np.array(
    [
        -0.004_843_869_890_06,
        0.016_329_486_995_672,
        -0.039_836_273_402_2,
        0.085_150_469_560_678,
        -0.184_445_325_535_391,
        0.627_645_512_271_302,
        0.627_645_512_271_302,
        -0.184_445_325_535_391,
        0.085_150_469_560_678,
        -0.039_836_273_402_2,
        0.016_329_486_995_672,
        -0.004_843_869_890_06,
    ],
    dtype=np.float64,
)


def four_phase_true_peak_estimate(samples: FloatArray) -> float:
    """Return the deterministic Annex-2 four-phase FIR estimate."""
    samples = np.asarray(samples, dtype=np.float64)
    if samples.ndim != 2 or not samples.shape[0] or not samples.shape[1]:
        raise ValueError("samples must be a non-empty frame-by-channel array")
    if not np.all(np.isfinite(samples)):
        raise ValueError("all samples must be finite")
    peak = float(np.max(np.abs(samples)))
    for channel in samples.T:
        for phase in _TRUE_PEAK_FIR:
            peak = max(peak, float(np.max(np.abs(np.convolve(channel, phase)))))
    return peak


def two_phase_true_peak_estimate(samples: FloatArray) -> float:
    """Return the deterministic half-sample 2x FIR true-peak estimate for 88.2/96 kHz PCM."""
    samples = np.asarray(samples, dtype=np.float64)
    if samples.ndim != 2 or not samples.shape[0] or not samples.shape[1]:
        raise ValueError("samples must be a non-empty frame-by-channel array")
    if not np.all(np.isfinite(samples)):
        raise ValueError("all samples must be finite")
    peak = float(np.max(np.abs(samples)))
    for channel in samples.T:
        peak = max(peak, float(np.max(np.abs(np.convolve(channel, _TRUE_PEAK_FIR_2X)))))
    return peak


def true_peak_linear(samples: FloatArray, sample_rate_hz: int) -> float:
    """Measure true peak using the rate-matched oversampling factor in ``audio_rate_profile``."""
    profile = audio_rate_profile(sample_rate_hz)
    if profile.true_peak_oversampling_factor == 4:
        return four_phase_true_peak_estimate(samples)
    if profile.true_peak_oversampling_factor == 2:
        return two_phase_true_peak_estimate(samples)
    validated = np.asarray(samples, dtype=np.float64)
    if validated.ndim != 2 or not validated.shape[0] or not validated.shape[1]:
        raise ValueError("samples must be a non-empty frame-by-channel array")
    if not np.all(np.isfinite(validated)):
        raise ValueError("all samples must be finite")
    return float(np.max(np.abs(validated)))


def _validated_samples(
    samples: FloatArray,
    channel_roles: Sequence[ChannelRole] | None,
) -> tuple[FloatArray, tuple[ChannelRole, ...]]:
    """Check the sample matrix and channel roles and return samples at double precision."""
    samples = np.asarray(samples, dtype=np.float64)
    if samples.ndim != 2 or not samples.shape[0] or not samples.shape[1]:
        raise ValueError("samples must be a non-empty frame-by-channel array")
    if not np.all(np.isfinite(samples)):
        raise ValueError("all samples must be finite")
    roles = (
        default_channel_roles(samples.shape[1])
        if channel_roles is None
        else tuple(ChannelRole(role) for role in channel_roles)
    )
    if len(roles) != samples.shape[1]:
        raise ValueError("one channel role is required for every channel")
    return samples, roles


def measure_ebu_mode(
    samples: FloatArray,
    sample_rate_hz: int,
    channel_roles: Sequence[ChannelRole] | None = None,
) -> EbuModeMeasurement:
    """Measure the supported file-based EBU Mode surface in one pass."""
    samples, roles = _validated_samples(samples, channel_roles)
    power = _weighted_power(samples, sample_rate_hz, roles)
    true_peak = true_peak_linear(samples, sample_rate_hz)
    return EbuModeMeasurement(
        integrated_lufs=_integrated_loudness_from_power(power, sample_rate_hz),
        maximum_momentary_lufs=_maximum_window_loudness(power, round(0.4 * sample_rate_hz)),
        maximum_short_term_lufs=_maximum_window_loudness(power, round(3.0 * sample_rate_hz)),
        loudness_range_lu=_loudness_range_from_power(power, sample_rate_hz),
        maximum_true_peak_dbtp=(20.0 * math.log10(true_peak) if true_peak > 0.0 else None),
        sample_rate_hz=sample_rate_hz,
        channel_roles=roles,
    )
