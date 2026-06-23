# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test VoiceAI Engine
"""Tests for the voice & AI engine.

Covers voice-biomarker analysis through the Rust autocorrelation path and
the forced ZCR/NumPy fallback, the short/empty-sample default result,
biomarker history, generative soundscapes (rain/ocean pink-noise, drone,
and the plain-noise branch) over both paths, the soundscape catalogue, the
digital-twin update with clamping and partial fields, and the protocol
recommendation ladder. Rust and NumPy soundscape results are checked for
key parity.

Rust path: py_analyze_voice, py_generate_soundscape.
"""

from __future__ import annotations

import time

import numpy as np

from fluctara.voiceai import engine as voiceai_engine
from fluctara.voiceai.engine import (
    DigitalTwinState,
    SoundscapeConfig,
    SoundscapeType,
    VoiceAIEngine,
    VoiceBiomarkerResult,
)


class TestVoiceAIEngine:
    def setup_method(self):
        self.engine = VoiceAIEngine(sample_rate=4410)

    def test_analyze_voice_no_samples(self):
        # No audio → honest "no measurement" zeros, never an invented pitch.
        result = self.engine.analyze_voice()
        assert isinstance(result, VoiceBiomarkerResult)
        assert result.pitch_mean_hz == 0.0
        assert result.jitter_pct == 0.0
        assert result.shimmer_pct == 0.0
        assert result.speaking_rate_sps == 0.0
        assert result.pause_ratio == 0.0
        assert result.mood_estimate == "neutral"

    def test_analyze_voice_short_samples(self):
        # Too short to contain a pitch period → zeros, not a fabricated default.
        result = self.engine.analyze_voice(audio_samples=[0.1, 0.2, 0.3])
        assert result.pitch_mean_hz == 0.0

    def test_analyze_voice_voiced_tone_measures_pitch(self):
        # A real 200 Hz tone is measured as ~200 Hz (within autocorrelation res).
        sr = self.engine._sr
        t = np.arange(int(sr * 0.6)) / sr
        samples = (0.5 * np.sin(2 * np.pi * 200.0 * t)).tolist()
        result = self.engine.analyze_voice(audio_samples=samples, user_id="u1")
        assert 180.0 <= result.pitch_mean_hz <= 220.0
        assert result.analyzed_at != ""

    def test_analyze_voice_noise_is_unvoiced(self):
        # White noise has no fundamental → measured pitch is zero, not invented.
        rng = np.random.default_rng(42)
        samples = rng.normal(0, 0.3, 2000).tolist()
        result = self.engine.analyze_voice(audio_samples=samples, user_id="u_noise")
        assert result.pitch_mean_hz == 0.0

    def test_analyze_voice_high_zcr(self):
        samples = [(-1) ** i * 0.5 for i in range(500)]
        result = self.engine.analyze_voice(audio_samples=samples, user_id="u2")
        assert result.stress_indicator > 0

    def test_analyze_voice_low_zcr(self):
        t = np.linspace(0, 1, 500)
        samples = (0.5 * np.sin(2 * np.pi * 2 * t)).tolist()
        result = self.engine.analyze_voice(audio_samples=samples, user_id="u3")
        assert result.mood_estimate in ("relaxed", "neutral", "stressed")

    def test_get_biomarker_history(self):
        self.engine.analyze_voice(user_id="u1")
        self.engine.analyze_voice(user_id="u1")
        history = self.engine.get_biomarker_history("u1")
        assert len(history) == 2

    def test_get_biomarker_history_empty(self):
        assert self.engine.get_biomarker_history("nobody") == []

    def test_get_biomarker_history_limit(self):
        for _ in range(5):
            self.engine.analyze_voice(user_id="u1")
        history = self.engine.get_biomarker_history("u1", limit=3)
        assert len(history) == 3

    def test_generate_soundscape_default(self):
        result = self.engine.generate_soundscape()
        assert result["soundscape_type"] == "rain"
        assert result["preview_samples"] > 0

    def test_generate_soundscape_rain(self):
        cfg = SoundscapeConfig(soundscape_type="rain", intensity=0.8)
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "rain"

    def test_generate_soundscape_ocean(self):
        cfg = SoundscapeConfig(soundscape_type="ocean")
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "ocean"

    def test_generate_soundscape_drone(self):
        cfg = SoundscapeConfig(soundscape_type="drone")
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "drone"

    def test_generate_soundscape_forest(self):
        cfg = SoundscapeConfig(soundscape_type="forest")
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "forest"

    def test_generate_soundscape_wind(self):
        cfg = SoundscapeConfig(soundscape_type="wind")
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "wind"

    def test_generate_soundscape_with_binaural(self):
        cfg = SoundscapeConfig(binaural_hz=10.0)
        result = self.engine.generate_soundscape(config=cfg)
        assert result["binaural_hz"] == 10.0

    def test_get_soundscape_types(self):
        types = self.engine.get_soundscape_types()
        assert len(types) == len(SoundscapeType)
        names = {t["type"] for t in types}
        assert "rain" in names
        assert "drone" in names

    def test_update_twin(self):
        twin = self.engine.update_twin("u1", stress=0.8, energy=0.3)
        assert isinstance(twin, DigitalTwinState)
        assert twin.stress_level == 0.8
        assert twin.energy_level == 0.3

    def test_update_twin_clamps(self):
        twin = self.engine.update_twin("u1", stress=1.5, energy=-0.5)
        assert twin.stress_level == 1.0
        assert twin.energy_level == 0.0

    def test_update_twin_partial(self):
        self.engine.update_twin("u1", stress=0.5)
        twin = self.engine.update_twin("u1", energy=0.9)
        assert twin.stress_level == 0.5
        assert twin.energy_level == 0.9

    def test_update_twin_focus(self):
        twin = self.engine.update_twin("u1", focus=0.2)
        assert twin.focus_level == 0.2

    def test_update_twin_sleep_quality(self):
        twin = self.engine.update_twin("u1", sleep_quality=0.1)
        assert twin.sleep_quality == 0.1

    def test_update_twin_coherence(self):
        twin = self.engine.update_twin("u1", coherence=0.9)
        assert twin.coherence == 0.9

    def test_get_twin(self):
        self.engine.update_twin("u1", stress=0.5)
        twin = self.engine.get_twin("u1")
        assert twin is not None
        assert twin["stress_level"] == 0.5

    def test_get_twin_nonexistent(self):
        assert self.engine.get_twin("nobody") is None

    def test_recommend_from_twin_stress(self):
        twin = self.engine.update_twin("u1", stress=0.9)
        assert twin.recommended_protocol == "relax-stress-001"

    def test_recommend_from_twin_sleep(self):
        twin = self.engine.update_twin("u1", stress=0.3, sleep_quality=0.1)
        assert twin.recommended_protocol == "sleep-deep-delta-001"

    def test_recommend_from_twin_focus(self):
        twin = self.engine.update_twin("u1", stress=0.3, sleep_quality=0.5, focus=0.2)
        assert twin.recommended_protocol == "focus-deep-work-001"

    def test_recommend_from_twin_energy(self):
        twin = self.engine.update_twin("u1", stress=0.3, sleep_quality=0.5, focus=0.5, energy=0.1)
        assert twin.recommended_protocol == "energy-morning-001"

    def test_recommend_from_twin_default(self):
        twin = self.engine.update_twin("u1", stress=0.3, sleep_quality=0.5, focus=0.5, energy=0.5)
        assert twin.recommended_protocol == "meditation-theta-001"


class TestNumpyFallbackPath:
    """Force the ZCR/NumPy fallback (Rust disabled) so the pure-Python maths runs."""

    def test_analyze_voice_zcr_fallback(self, monkeypatch):
        monkeypatch.setattr(voiceai_engine, "_HAS_RUST", False)
        engine = VoiceAIEngine(sample_rate=4410)
        samples = [(-1) ** i * 0.5 for i in range(500)]
        result = engine.analyze_voice(audio_samples=samples, user_id="z")
        assert result.pitch_mean_hz > 0
        assert 0.0 <= result.stress_indicator <= 1.0
        assert result.mood_estimate in ("relaxed", "neutral", "stressed")

    def test_soundscape_numpy_rain_pink_noise(self, monkeypatch):
        monkeypatch.setattr(voiceai_engine, "_HAS_RUST", False)
        engine = VoiceAIEngine(sample_rate=4410)
        result = engine.generate_soundscape(SoundscapeConfig(soundscape_type="rain"))
        assert result["preview_samples"] == 4410 * 10
        assert result["rms"] >= 0.0

    def test_soundscape_numpy_drone(self, monkeypatch):
        monkeypatch.setattr(voiceai_engine, "_HAS_RUST", False)
        engine = VoiceAIEngine(sample_rate=4410)
        result = engine.generate_soundscape(SoundscapeConfig(soundscape_type="drone"))
        assert result["soundscape_type"] == "drone"
        assert result["rms"] >= 0.0

    def test_soundscape_numpy_plain_noise_branch(self, monkeypatch):
        monkeypatch.setattr(voiceai_engine, "_HAS_RUST", False)
        engine = VoiceAIEngine(sample_rate=4410)
        # forest takes neither the pink-noise nor the drone branch.
        result = engine.generate_soundscape(SoundscapeConfig(soundscape_type="forest"))
        assert result["soundscape_type"] == "forest"

    def test_soundscape_rust_numpy_key_parity(self, monkeypatch):
        rust = VoiceAIEngine(4410).generate_soundscape(SoundscapeConfig(soundscape_type="rain"))
        monkeypatch.setattr(voiceai_engine, "_HAS_RUST", False)
        numpy_result = VoiceAIEngine(4410).generate_soundscape(
            SoundscapeConfig(soundscape_type="rain")
        )
        assert set(rust) == set(numpy_result)


class TestVoiceAIPerformance:
    """Biomarker analysis runs on uploaded audio; keep the per-call cost bounded."""

    def test_analyze_voice_budget(self):
        engine = VoiceAIEngine(sample_rate=4410)
        samples = (0.3 * np.sin(np.linspace(0, 20, 500))).tolist()
        start = time.perf_counter()
        for _ in range(500):
            engine.analyze_voice(audio_samples=samples, user_id="perf")
        elapsed = time.perf_counter() - start
        assert elapsed < 4.5, f"analyze_voice too slow: {elapsed:.3f}s for 500 calls"
