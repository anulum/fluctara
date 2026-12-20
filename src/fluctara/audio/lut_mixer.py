# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-carrier mixer
"""The compiled engine's multi-carrier mixer, computed for any sample range.

``fluctara_engine.RustMultiCarrierMixer`` has two outputs:

* :func:`mixer_stereo` (``generate``) sums every carrier into both ears. A binaural
  carrier is a phase-accumulator tone per ear; an isochronic carrier is one tone gated by
  a pulse whose phase is a second 32-bit accumulator, with raised-cosine edges of
  ``edge_samples`` scaled by ``beat_hz / sample_rate`` and clamped to half the on-time.
  Carrier ``i`` starts at its golden-angle phase and is scaled by ``amplitude · master / √n``
  and its relative equal-loudness gain; a raised-cosine ramp fades both ends
  (:mod:`fluctara.audio.carrier_mix`).
* :func:`mixer_channels` (``generate_multichannel``) renders each carrier on its own:
  a binaural carrier as ``ch_i_L``/``ch_i_R`` from phase zero, an isochronic carrier as
  ``ch_i`` from the isochronic generator, each at ``amplitude · master`` with no loudness
  gain and no ramp.

Carriers are read as the engine's Python binding reads them (:func:`mixer_carriers`),
so a carrier the engine refuses is refused here with the same exception class. Every
sample equals the engine's in 32-bit float, whichever range is rendered, which lets a
deployment without the extension render identical mixes and lets a mix be produced
block by block.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from numbers import Integral, Real
from typing import Literal

import numpy as np
import numpy.typing as npt

from fluctara.audio.carrier_mix import (
    MixNormalisationMode,
    edge_samples_from_ms,
    golden_phase,
    mixer_ramp_gain,
    ramp_samples,
    relative_loudness_gains,
)
from fluctara.audio.lut_oscillator import (
    initial_phase,
    lut_binaural,
    lut_isochronic,
    lut_tone,
    phase_increment,
    saturating_u32,
)

_PHASE_SCALE = 4294967296.0
_PHASE_MASK = np.uint64(0xFFFF_FFFF)
_USIZE_MAX = 0xFFFF_FFFF_FFFF_FFFF
_UNIT = np.float32(1.0)

CarrierKind = Literal["binaural", "isochronic"]
Samples = npt.NDArray[np.float32]


@dataclass(frozen=True)
class MixerCarrier:
    """One carrier as the engine holds it after reading the Python dict."""

    kind: CarrierKind
    carrier_hz: float
    beat_hz: float
    amplitude: np.float32
    duty_cycle: float = 0.5
    edge_samples: int = 220


def _required(carrier: Mapping[str, object], key: str) -> object:
    """Return a required field, refusing a missing one with the binding's message."""
    if key not in carrier:
        raise ValueError(f"carrier missing '{key}'")
    return carrier[key]


def _real(carrier: Mapping[str, object], key: str) -> float:
    """Return a numeric field as a float, refusing a non-number like the binding's extraction."""
    value = _required(carrier, key)
    if not isinstance(value, Real):
        raise TypeError(f"carrier '{key}' must be a number")
    return float(value)


def _count(carrier: Mapping[str, object], key: str) -> int:
    """Return a sample-count field, refusing a non-integer or a value outside ``usize``."""
    value = _required(carrier, key)
    if not isinstance(value, Integral):
        raise TypeError(f"carrier '{key}' must be an integer")
    if not 0 <= int(value) <= _USIZE_MAX:
        raise OverflowError(f"carrier '{key}' is outside the unsigned 64-bit range")
    return int(value)


def mixer_carriers(
    carriers: Sequence[Mapping[str, object]], *, sample_rate: int | None = None
) -> list[MixerCarrier]:
    """Read carrier dicts as ``RustMultiCarrierMixer`` does.

    ``type``, ``carrier_hz``, ``beat_hz`` and ``amplitude`` are required; an isochronic
    carrier may set ``duty_cycle``, ``edge_samples``, and/or opt-in ``edge_ms``
    (0–100 ms, scaled by ``sample_rate``, overriding ``edge_samples`` when supplied).
    Other keys, including ``phase_offset``, are ignored: the mixer places carriers at
    golden-angle phases.

    Fields are read in that order and each is checked as it is read, so the first
    problem found is the one the engine reports.

    Parameters
    ----------
    carriers : Sequence[Mapping[str, object]]
        Per-carrier synthesis and mixing settings.
    sample_rate : int | None
        Sampling frequency in hertz.

    Returns
    -------
    list[MixerCarrier]
        Validated input specifications for the mixer.

    Raises
    ------
    TypeError
        A field has the wrong type.
    ValueError
        A required key is missing, ``type`` names another carrier kind, or ``edge_ms``
        is invalid or supplied without ``sample_rate``.

    Notes
    -----
    ``OverflowError`` — ``edge_samples`` is negative or does not fit 64 bits.
    """
    parsed: list[MixerCarrier] = []
    for carrier in carriers:
        kind = _required(carrier, "type")
        if not isinstance(kind, str):
            raise TypeError("carrier 'type' must be a string")
        carrier_hz = _real(carrier, "carrier_hz")
        beat_hz = _real(carrier, "beat_hz")
        with np.errstate(over="ignore"):
            amplitude = np.float32(_real(carrier, "amplitude"))
        if kind == "binaural":
            parsed.append(MixerCarrier("binaural", carrier_hz, beat_hz, amplitude))
        elif kind == "isochronic":
            duty_cycle = _real(carrier, "duty_cycle") if "duty_cycle" in carrier else 0.5
            edge_samples = _count(carrier, "edge_samples") if "edge_samples" in carrier else 220
            if "edge_ms" in carrier and carrier["edge_ms"] is not None:
                edge_ms_val = _real(carrier, "edge_ms")
                if sample_rate is None:
                    raise ValueError("sample_rate is required when carrier specifies 'edge_ms'")
                edge_samples = edge_samples_from_ms(edge_ms_val, sample_rate)
            parsed.append(
                MixerCarrier(
                    "isochronic",
                    carrier_hz,
                    beat_hz,
                    amplitude,
                    duty_cycle,
                    edge_samples,
                )
            )
        else:
            raise ValueError(f"unknown carrier type '{kind}': expected binaural|isochronic")
    return parsed


def _check_range(sample_rate: int, start: int, stop: int, frames: int) -> None:
    """Refuse a non-positive rate or a range outside ``0 … frames``."""
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    if not 0 <= start <= stop <= frames:
        raise ValueError("sample range must satisfy 0 <= start <= stop <= frames")


def _pulse_envelope(
    carrier: MixerCarrier, sample_rate: int, start: int, stop: int
) -> npt.NDArray[np.float64]:
    """Return the mixer's isochronic gate for samples ``start`` to ``stop``."""
    pulse_step = phase_increment(carrier.beat_hz, sample_rate)
    duty = float(np.clip(np.float64(carrier.duty_cycle), 0.0, 1.0))
    on_phase = saturating_u32(duty * _PHASE_SCALE)
    if duty > 0.0 and math.isfinite(carrier.beat_hz) and carrier.beat_hz > 0.0:
        edge_fraction = min(
            (float(carrier.edge_samples) * carrier.beat_hz) / sample_rate,
            duty * 0.5,
        )
        edge_phase = min(saturating_u32(edge_fraction * _PHASE_SCALE), on_phase // 2)
    else:
        edge_phase = 0
    index = np.arange(start, stop, dtype=np.uint64)
    pulse = (index * np.uint64(pulse_step)) & _PHASE_MASK
    envelope = np.ones(stop - start, dtype=np.float64)
    off = pulse >= on_phase
    if edge_phase > 0:
        rise = ~off & (pulse < edge_phase)
        fall_start = on_phase - edge_phase
        fall = ~off & ~rise & (pulse > fall_start)
        envelope[rise] = 0.5 * (1.0 - np.cos(np.pi * pulse[rise].astype(np.float64) / edge_phase))
        envelope[fall] = 0.5 * (
            1.0
            - np.cos(np.pi * (np.uint64(on_phase) - pulse[fall]).astype(np.float64) / edge_phase)
        )
    envelope[off] = 0.0
    return envelope


def mixer_stereo(
    carriers: Sequence[MixerCarrier],
    *,
    sample_rate: int,
    master_amplitude: float,
    ramp_seconds: float,
    frames: int,
    start: int,
    stop: int,
    normalisation_mode: MixNormalisationMode = "rms",
) -> tuple[Samples, Samples]:
    """Return samples ``start`` to ``stop`` of the engine's stereo mix of ``frames`` samples.

    No carriers give silence. ``normalisation_mode="rms"`` preserves the legacy
    ``master_amplitude / sqrt(N)`` scaling; ``normalisation_mode="peak_safe"`` divides
    by ``max(sum(|amplitude_i| * gain_i), 1.0)`` so peaks never exceed ``master_amplitude``.
    """
    _check_range(sample_rate, start, stop, frames)
    if normalisation_mode not in ("rms", "peak_safe"):
        raise ValueError(
            f"unknown normalisation_mode '{normalisation_mode}': expected rms|peak_safe"
        )
    left = np.zeros(stop - start, dtype=np.float32)
    right = np.zeros(stop - start, dtype=np.float32)
    if not carriers:
        return left, right
    with np.errstate(over="ignore", invalid="ignore"):
        gains = relative_loudness_gains([carrier.carrier_hz for carrier in carriers])
        if normalisation_mode == "rms":
            weight = np.float32(master_amplitude) / np.sqrt(np.float32(len(carriers)))
        else:
            l1_sum = sum(
                abs(float(carrier.amplitude)) * gain
                for carrier, gain in zip(carriers, gains, strict=True)
            )
            weight = np.float32(master_amplitude) / np.float32(max(l1_sum, 1.0))
        for number, carrier in enumerate(carriers):
            amplitude = carrier.amplitude * weight * np.float32(gains[number])
            origin = initial_phase(golden_phase(number))
            if carrier.kind == "binaural":
                left += lut_tone(
                    origin, phase_increment(carrier.carrier_hz, sample_rate), amplitude, start, stop
                )
                right += lut_tone(
                    origin,
                    phase_increment(carrier.carrier_hz + carrier.beat_hz, sample_rate),
                    amplitude,
                    start,
                    stop,
                )
            else:
                tone = lut_tone(
                    origin, phase_increment(carrier.carrier_hz, sample_rate), _UNIT, start, stop
                )
                gate = _pulse_envelope(carrier, sample_rate, start, stop)
                sample = (float(amplitude) * gate * tone.astype(np.float64)).astype(np.float32)
                left += sample
                right += sample
        fade = mixer_ramp_gain(start, stop, frames, ramp_samples(ramp_seconds, sample_rate, frames))
        left *= fade
        right *= fade
    return left, right


def channel_names(carriers: Sequence[MixerCarrier]) -> list[str]:
    """Return the engine's channel names in carrier order."""
    names: list[str] = []
    for number, carrier in enumerate(carriers):
        if carrier.kind == "binaural":
            names.extend((f"ch_{number}_L", f"ch_{number}_R"))
        else:
            names.append(f"ch_{number}")
    return names


def mixer_channels(
    carriers: Sequence[MixerCarrier],
    *,
    sample_rate: int,
    master_amplitude: float,
    start: int,
    stop: int,
) -> dict[str, Samples]:
    """Return samples ``start`` to ``stop`` of every carrier's own channel, in carrier order."""
    _check_range(sample_rate, start, stop, stop)
    channels: dict[str, Samples] = {}
    with np.errstate(over="ignore", invalid="ignore"):
        master = np.float32(master_amplitude)
        for number, carrier in enumerate(carriers):
            amplitude = float(carrier.amplitude * master)
            if carrier.kind == "binaural":
                left, right = lut_binaural(
                    carrier_hz=carrier.carrier_hz,
                    beat_hz=carrier.beat_hz,
                    amplitude=amplitude,
                    phase_offset=0.0,
                    sample_rate=sample_rate,
                    start=start,
                    stop=stop,
                )
                channels[f"ch_{number}_L"] = left
                channels[f"ch_{number}_R"] = right
            else:
                channels[f"ch_{number}"] = lut_isochronic(
                    carrier_hz=carrier.carrier_hz,
                    pulse_hz=carrier.beat_hz,
                    amplitude=amplitude,
                    duty_cycle=carrier.duty_cycle,
                    edge_samples=carrier.edge_samples,
                    sample_rate=sample_rate,
                    start=start,
                    stop=stop,
                )
    return channels


__all__ = [
    "CarrierKind",
    "MixerCarrier",
    "channel_names",
    "mixer_carriers",
    "mixer_channels",
    "mixer_stereo",
]
