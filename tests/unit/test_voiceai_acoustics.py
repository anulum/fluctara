# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice acoustic biomarker tests
"""Tests for the real NumPy/SciPy voice acoustic extraction.

These assert genuine measurement: a synthesised tone of known frequency is
measured at that frequency; silence and noise produce honest zeros, not
plausible-looking invented values; pauses and syllable nuclei are counted from
the envelope; and every measure is deterministic (no ``np.random``).
"""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.voiceai import acoustics

_SR = 16000.0


def _tone(freq: float, seconds: float, sr: float = _SR, amp: float = 0.5) -> np.ndarray:
    t = np.arange(int(sr * seconds)) / sr
    return amp * np.sin(2 * np.pi * freq * t)


def _silence(seconds: float, sr: float = _SR) -> np.ndarray:
    return np.zeros(int(sr * seconds))


class TestPitch:
    @pytest.mark.parametrize("freq", [60.0, 75.0, 110.0, 150.0, 220.0, 330.0, 550.0])
    def test_tone_pitch_measured_within_band(self, freq: float) -> None:
        ac = acoustics.analyze(_tone(freq, 0.7), _SR)
        # Single-pass YIN pitch lands tightly on the synthesised frequency across 55-600 Hz.
        assert abs(ac.pitch_hz - freq) / freq < 0.02
        assert ac.voiced_fraction > 0.8

    def test_pure_tone_has_low_pitch_std(self) -> None:
        ac = acoustics.analyze(_tone(200.0, 0.7), _SR)
        # A steady tone barely varies in F0.
        assert ac.pitch_std_hz < 15.0

    def test_silence_is_all_zero(self) -> None:
        ac = acoustics.analyze(_silence(0.5), _SR)
        assert ac == acoustics.VoiceAcoustics(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    def test_white_noise_is_unvoiced(self) -> None:
        rng = np.random.default_rng(7)
        ac = acoustics.analyze(rng.normal(0, 0.3, int(_SR)), _SR)
        assert ac.pitch_hz == 0.0
        assert ac.voiced_fraction < 0.2

    def test_too_short_returns_zero(self) -> None:
        ac = acoustics.analyze([0.1, -0.2, 0.3], _SR)
        assert ac.pitch_hz == 0.0


class TestPerturbation:
    def test_vibrato_tone_has_measurable_jitter(self) -> None:
        sr = _SR
        t = np.arange(int(sr * 1.0)) / sr
        # 200 Hz carrier with 5 Hz / 4 Hz frequency + amplitude vibrato.
        f0 = 200.0 + 4.0 * np.sin(2 * np.pi * 5 * t)
        amp = 0.5 + 0.2 * np.sin(2 * np.pi * 4 * t)
        sig = amp * np.sin(2 * np.pi * f0 * t)
        ac = acoustics.analyze(sig, sr)
        assert ac.jitter_rel > 0.0
        assert ac.shimmer_rel > 0.0
        # Relative perturbation stays in a sane (dimensionless) range.
        assert ac.jitter_rel < 1.0
        assert ac.shimmer_rel < 1.0

    def test_periodic_hnr_exceeds_noise_hnr(self) -> None:
        # A near-periodic tone has a clearly higher harmonic-to-noise ratio than
        # white noise (whose unvoiced HNR is reported as zero).
        rng = np.random.default_rng(11)
        tone = acoustics.analyze(_tone(180.0, 0.7), _SR)
        noise = acoustics.analyze(rng.normal(0, 0.3, int(_SR)), _SR)
        assert tone.hnr_db > 3.0
        assert tone.hnr_db > noise.hnr_db


class TestEnvelopeMeasures:
    def test_silence_pause_ratio_is_one(self) -> None:
        assert acoustics.pause_ratio(_silence(0.5), _SR) == 1.0

    def test_steady_tone_has_no_pauses(self) -> None:
        assert acoustics.pause_ratio(_tone(200.0, 0.8), _SR) < 0.1

    def test_speech_like_bursts_have_pauses_and_rate(self) -> None:
        sr = _SR
        seconds = 2.0
        t = np.arange(int(sr * seconds)) / sr
        env = np.zeros_like(t)
        # 8 voiced bursts of 120 ms every 250 ms — a syllable-train surrogate.
        for c in range(8):
            s = int(c * 0.25 * sr)
            e = s + int(0.12 * sr)
            env[s:e] = 1.0
        sig = env * np.sin(2 * np.pi * 150.0 * t)
        pr = acoustics.pause_ratio(sig, sr)
        rate = acoustics.speaking_rate_sps(sig, sr)
        assert 0.2 < pr < 0.8  # roughly half the train is silence
        assert 2.0 < rate < 6.0  # ~8 nuclei over 2 s ≈ 4/s, with detector slack

    def test_steady_tone_has_no_syllable_rate(self) -> None:
        # A flat envelope has no syllable nuclei.
        assert acoustics.speaking_rate_sps(_tone(200.0, 0.8), _SR) == 0.0

    def test_silence_rate_is_zero(self) -> None:
        assert acoustics.speaking_rate_sps(_silence(0.5), _SR) == 0.0


class TestDeterminism:
    def test_no_randomness(self) -> None:
        sig = _tone(190.0, 0.6)
        a = acoustics.analyze(sig, _SR)
        b = acoustics.analyze(sig, _SR)
        assert a == b
        assert acoustics.pause_ratio(sig, _SR) == acoustics.pause_ratio(sig, _SR)
        assert acoustics.speaking_rate_sps(sig, _SR) == acoustics.speaking_rate_sps(sig, _SR)
