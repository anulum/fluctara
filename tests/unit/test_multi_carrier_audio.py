# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-carrier session renderer tests
"""Signal tests for :mod:`fluctara.generation.multi_carrier_audio`.

Renders use low sample rates so sessions of more than twenty minutes, where the
habituation drift starts, stay quick.
"""

from __future__ import annotations

import dataclasses
import math
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.generation.multi_carrier_audio import (
    DRIFT_ONSET_SECONDS,
    EDGE_SECONDS,
    GOLDEN_ANGLE,
    CarrierKind,
    MixingStrategy,
    SessionCarrier,
    SessionSettings,
    drift_cycles,
    drift_rate,
    mixing_weights,
    pulse_gate,
    render_multi_carrier,
    session_fade,
)

Samples = npt.NDArray[np.float64]


def _settings(*carriers: SessionCarrier, **changes: Any) -> SessionSettings:
    """Return one minute at 8 kHz, 16-bit, golden mixing, no drift and no fades."""
    base = SessionSettings(
        carriers=carriers,
        duration_minutes=1.0,
        sample_rate=8000,
        bit_depth=16,
        strategy=MixingStrategy.GOLDEN,
        master_amplitude=0.8,
        drift_percent=0.0,
        use_session_phases=False,
        ramp_in_seconds=0.0,
        ramp_out_seconds=0.0,
    )
    return dataclasses.replace(base, **changes)


def _carrier(kind: CarrierKind, carrier_hz: float = 400.0, beat_hz: float = 10.0) -> SessionCarrier:
    """Return a full-level carrier with a half duty cycle."""
    return SessionCarrier(carrier_hz, beat_hz, kind, 1.0, 0.5)


def _samples(settings: SessionSettings) -> Samples:
    """Render ``settings`` and return the 16-bit samples as ``(frames, 2)`` floats."""
    data = b"".join(render_multi_carrier(settings).iter_bytes())
    return np.frombuffer(data[44:], dtype="<i2").reshape(-1, 2).astype(np.float64)


def _dominant_hz(channel: Samples, sample_rate: int) -> float:
    """Return the strongest frequency of a channel."""
    spectrum = np.abs(np.fft.rfft(channel * np.hanning(channel.size)))
    return float(np.fft.rfftfreq(channel.size, 1.0 / sample_rate)[int(np.argmax(spectrum))])


def test_golden_weights_favour_low_carriers_and_sum_to_the_carrier_count() -> None:
    """Each weight is 1 / (1 + 0.1 log2(f / f_min)), scaled so the weights sum to n."""
    weights, phases = mixing_weights([200.0, 400.0, 800.0], MixingStrategy.GOLDEN)
    raw = [1.0, 1.0 / 1.1, 1.0 / 1.2]
    assert weights == pytest.approx([value / sum(raw) * 3 for value in raw])
    assert phases == pytest.approx([0.0, GOLDEN_ANGLE, (2 * GOLDEN_ANGLE) % (2 * math.pi)])


def test_harmonic_weights_follow_the_rounded_harmonic_number_with_zero_phases() -> None:
    """Carriers near 1x, 2x and 3x the lowest weigh 1, 1/2 and 1/3 before scaling."""
    weights, phases = mixing_weights([100.0, 210.0, 290.0], MixingStrategy.HARMONIC)
    raw = [1.0, 0.5, 1.0 / 3.0]
    assert weights == pytest.approx([value / sum(raw) * 3 for value in raw])
    assert phases == [0.0, 0.0, 0.0]
    assert mixing_weights([440.0], MixingStrategy.HARMONIC) == ([1.0], [0.0])


def test_fibonacci_and_adaptive_weights() -> None:
    """Fibonacci weights run backwards over the carriers; adaptive weights are equal."""
    weights, phases = mixing_weights([100.0, 200.0, 300.0, 400.0], MixingStrategy.FIBONACCI)
    assert weights == pytest.approx([3 / 7 * 4, 2 / 7 * 4, 1 / 7 * 4, 1 / 7 * 4])
    assert phases[1] == pytest.approx(GOLDEN_ANGLE)
    assert mixing_weights([100.0, 200.0], MixingStrategy.ADAPTIVE)[0] == [1.0, 1.0]
    assert mixing_weights([300.0], MixingStrategy.FIBONACCI) == ([1.0], [0.0])


def test_a_session_without_carriers_is_refused() -> None:
    """Weights and renders need at least one enabled carrier."""
    with pytest.raises(ValueError, match="at least one enabled carrier"):
        mixing_weights([], MixingStrategy.ADAPTIVE)
    with pytest.raises(ValueError, match="at least one enabled carrier"):
        render_multi_carrier(_settings())


def test_drift_starts_after_twenty_minutes_and_its_phase_integrates_its_rate() -> None:
    """Before the onset nothing drifts; afterwards the added cycles grow at rate − beat."""
    t = np.linspace(0.0, DRIFT_ONSET_SECONDS + 900.0, 200_001)
    cycles = drift_cycles(t, 10.0, 5.0)
    rate = drift_rate(t, 10.0, 5.0)
    before = t <= DRIFT_ONSET_SECONDS
    assert np.all(cycles[before] == 0.0) and np.all(rate[before] == 10.0)
    derivative = np.gradient(cycles, t)
    assert np.max(np.abs(derivative[1:-1] - (rate[1:-1] - 10.0))) < 1e-3
    assert rate.max() == pytest.approx(10.5, abs=1e-6) and rate.min() == pytest.approx(
        9.5, abs=1e-6
    )


def test_pulse_gate_is_on_inside_pulses_off_between_and_continuous() -> None:
    """Mid-pulse the gate is one, mid-gap zero, and it never jumps by more than a ramp step."""
    rate = 20_000
    t = np.arange(rate) / rate
    gate = pulse_gate(10.0 * t, np.full(rate, 10.0), 0.4)
    assert gate[int(0.02 * rate)] == pytest.approx(1.0)
    assert gate[int(0.07 * rate)] == pytest.approx(0.0)
    assert gate[0] == pytest.approx(0.5)
    samples_per_ramp = EDGE_SECONDS * rate
    assert np.max(np.abs(np.diff(gate))) <= math.pi / 2 / samples_per_ramp + 1e-9


def test_a_pulse_shorter_than_its_ramps_is_attenuated_not_cut() -> None:
    """At 100 Hz and 10 % duty the 1 ms pulse cannot reach full level and has no steps."""
    rate = 44_100
    t = np.arange(rate) / rate
    gate = pulse_gate(100.0 * t, np.full(rate, 100.0), 0.1)
    assert 0.3 < gate.max() < 0.9
    assert np.max(np.abs(np.diff(gate))) <= math.pi / 2 / (EDGE_SECONDS * rate) + 1e-9


def test_session_fade_rises_falls_and_shortens_to_the_render() -> None:
    """Fades follow the raised cosine, cover at most the render and multiply where they meet."""
    gain = session_fade(0, 10, 10, 5, 5)
    assert gain[0] == 0.0 and gain[4] == pytest.approx(1.0) and gain[-1] == pytest.approx(0.0)
    assert gain[2] == pytest.approx(0.5)
    both = session_fade(0, 6, 6, 100, 100)
    rise = 0.5 * (1 - np.cos(np.pi * np.arange(6) / 5))
    assert both == pytest.approx(rise * rise[::-1])
    assert session_fade(0, 1, 1, 1, 1).tolist() == [0.0]
    assert np.all(session_fade(3, 7, 10, 0, 0) == 1.0)
    assert session_fade(4, 6, 10, 5, 0) == pytest.approx([1.0, 1.0])


def test_binaural_carrier_puts_the_beat_between_the_ears_at_the_master_peak() -> None:
    """Left carries the carrier, right the carrier plus beat, and the loudest sample is master."""
    samples = _samples(_settings(_carrier(CarrierKind.BINAURAL, 400.0, 12.0)))
    assert _dominant_hz(samples[:, 0], 8000) == pytest.approx(400.0, abs=0.1)
    assert _dominant_hz(samples[:, 1], 8000) == pytest.approx(412.0, abs=0.1)
    assert np.abs(samples).max() == math.floor(0.8 * 32767)


def test_isochronic_carrier_is_identical_in_both_ears_and_silent_between_pulses() -> None:
    """Both ears share the gated tone; the gaps of a 50 % duty pulse are silent."""
    samples = _samples(_settings(_carrier(CarrierKind.ISOCHRONIC, 400.0, 4.0)))
    assert np.array_equal(samples[:, 0], samples[:, 1])
    quiet = np.abs(samples[:, 0]).reshape(-1, 2000)[:, 1200:1800]
    assert quiet.max() == 0.0


def test_hybrid_carrier_mixes_binaural_and_isochronic_shares() -> None:
    """Between pulses only the binaural share sounds; within them the ears differ."""
    samples = _samples(_settings(_carrier(CarrierKind.HYBRID, 400.0, 4.0)))
    gap = slice(1300, 1700)
    assert np.abs(samples[gap, 0]).max() > 0.0
    assert not np.array_equal(samples[:, 0], samples[:, 1])


def test_drift_changes_the_right_ear_only_after_twenty_minutes() -> None:
    """With drift the right ear matches the undrifted render until the onset, then departs."""
    carrier = _carrier(CarrierKind.BINAURAL, 100.0, 10.0)
    common = {"duration_minutes": 22.0, "sample_rate": 1000}
    steady = _samples(_settings(carrier, **common))
    drifting = _samples(_settings(carrier, drift_percent=10.0, **common))
    onset = int(DRIFT_ONSET_SECONDS * 1000)
    assert np.array_equal(steady[:onset, 0], drifting[:onset, 0])
    assert np.array_equal(steady[:onset, 1], drifting[:onset, 1])
    assert np.array_equal(steady[:, 0], drifting[:, 0])
    assert not np.array_equal(steady[onset + 60_000 :, 1], drifting[onset + 60_000 :, 1])


def test_session_phases_fade_both_ends() -> None:
    """With session phases the render starts and ends in silence."""
    settings = _settings(
        _carrier(CarrierKind.BINAURAL),
        use_session_phases=True,
        ramp_in_seconds=2.0,
        ramp_out_seconds=3.0,
    )
    samples = _samples(settings)
    assert samples[0, 0] == 0.0 and samples[-1, 1] == 0.0
    assert np.abs(samples[: 8000 // 2]).max() < np.abs(samples[8000 * 20 : 8000 * 21]).max()
