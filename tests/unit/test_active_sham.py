# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Active and matched sham loops
"""Only the active arm beats; both arms share loudness, peak margin and a seamless loop."""

from __future__ import annotations

import io
import math
import wave

import numpy as np
import pytest
from scipy.signal import hilbert

import fluctara.experiments.active_sham as active_sham
from fluctara.audio.conformance import integrated_loudness, true_peak_linear
from fluctara.contracts.self_tracking_study import ConditionCode, FrozenAudioPreset
from fluctara.experiments.active_sham import ArmRenderError, render_arm

PRESETS = [
    FrozenAudioPreset(carrier_hz=100.0, beat_hz=1.0, session_minutes=5),
    FrozenAudioPreset(carrier_hz=440.5, beat_hz=6.5, session_minutes=20),
    FrozenAudioPreset(carrier_hz=1000.0, beat_hz=30.0, session_minutes=60),
]


def _interaural_cycles_per_second(samples: np.ndarray, sample_rate_hz: int) -> float:
    """Measure how fast the right ear's phase turns against the left over the periodic loop."""
    left, right = hilbert(samples[:, 0]), hilbert(samples[:, 1])
    phase = np.unwrap(np.angle(right) - np.angle(left))
    elapsed = (samples.shape[0] - 1) / sample_rate_hz
    return float((phase[-1] - phase[0]) / (2 * math.pi) / elapsed)


@pytest.mark.parametrize("preset", PRESETS)
def test_both_arms_meet_loudness_and_true_peak(preset: FrozenAudioPreset) -> None:
    """Each arm sits within 0.05 LU of -16 LUFS and below -1 dBTP, also after 16-bit encoding."""
    for arm in (ConditionCode.A, ConditionCode.B):
        loop = render_arm(preset, arm)
        assert abs(loop.integrated_lufs - preset.target_lufs) <= 0.05
        assert loop.true_peak_dbtp <= preset.true_peak_ceiling_dbtp
        with wave.open(io.BytesIO(loop.wav())) as decoded:
            assert (decoded.getnchannels(), decoded.getsampwidth()) == (2, 2)
            assert decoded.getframerate() == preset.sample_rate_hz
            frames = decoded.readframes(decoded.getnframes())
        pcm = np.frombuffer(frames, dtype="<i2").reshape(-1, 2).astype(np.float64) / 32767.0
        assert pcm.shape[0] == preset.loop_seconds * preset.sample_rate_hz
        loudness = integrated_loudness(pcm, preset.sample_rate_hz)
        assert loudness is not None and abs(loudness - preset.target_lufs) <= 0.05
        peak = 20 * math.log10(true_peak_linear(pcm, preset.sample_rate_hz))
        assert peak <= preset.true_peak_ceiling_dbtp


@pytest.mark.parametrize("preset", PRESETS)
def test_only_the_active_arm_beats(preset: FrozenAudioPreset) -> None:
    """The active ears drift by the beat each second; the sham ears keep one constant phase."""
    active = render_arm(preset, ConditionCode.A).samples
    sham = render_arm(preset, ConditionCode.B).samples
    assert _interaural_cycles_per_second(active, preset.sample_rate_hz) == pytest.approx(
        preset.beat_hz, abs=1e-6
    )
    assert _interaural_cycles_per_second(sham, preset.sample_rate_hz) == pytest.approx(
        0.0, abs=1e-6
    )
    sham_phase = np.angle(hilbert(sham[:, 1]) * np.conj(hilbert(sham[:, 0])))
    assert np.ptp(sham_phase) == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize("preset", PRESETS)
def test_every_tone_completes_whole_cycles_in_the_loop(preset: FrozenAudioPreset) -> None:
    """Each ear's energy falls in one exact FFT bin, so repeating the loop leaves no seam."""
    for arm in (ConditionCode.A, ConditionCode.B):
        samples = render_arm(preset, arm).samples
        for channel in range(2):
            power = np.abs(np.fft.rfft(samples[:, channel])) ** 2
            assert power.max() / power.sum() > 0.999999


def test_rendering_is_deterministic_and_the_arms_differ() -> None:
    """The same preset and arm give the same bytes; the arms never coincide."""
    preset = PRESETS[1]
    first = render_arm(preset, ConditionCode.A).wav()
    assert first == render_arm(preset, ConditionCode.A).wav()
    assert first != render_arm(preset, ConditionCode.B).wav()


def test_a_concealed_arm_cannot_be_rendered() -> None:
    """Only the two arms have a sound."""
    with pytest.raises(ValueError, match="only arm A"):
        render_arm(PRESETS[0], ConditionCode.CONCEALED)


@pytest.mark.parametrize(
    ("loudness", "peak", "message"),
    [
        ([None], 0.1, "no measurable loudness"),
        ([-30.0, -15.9], 0.1, "misses the target loudness"),
        ([-30.0, -16.0], 1.0, "exceeds the true-peak ceiling"),
    ],
)
def test_a_loop_outside_the_limits_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    loudness: list[float | None],
    peak: float,
    message: str,
) -> None:
    """A measurement outside the preset's limits stops the render rather than playing it."""
    readings = iter(loudness)
    monkeypatch.setattr(active_sham, "integrated_loudness", lambda *_args: next(readings))
    monkeypatch.setattr(active_sham, "true_peak_linear", lambda *_args: peak)
    with pytest.raises(ArmRenderError, match=message):
        render_arm(PRESETS[0], ConditionCode.A)
