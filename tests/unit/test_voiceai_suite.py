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
from types import ModuleType
from typing import Any

import numpy as np
import pytest

from fluctara.voiceai import suite as voiceai_engine
from fluctara.voiceai.suite import (
    DigitalTwinState,
    SoundscapeConfig,
    SoundscapeType,
    VoiceAI,
    VoiceBiomarkerResult,
)
from tests.unit._module_copy import fresh_copy
from tests.unit._perf_budget import perf_budget


class TestVoiceAI:
    def setup_method(self) -> Any:
        self.engine = VoiceAI(sample_rate=4410)

    def test_analyze_voice_no_samples(self) -> None:
        # No audio → honest "no measurement" zeros, never an invented pitch.
        result = self.engine.analyze_voice()
        assert isinstance(result, VoiceBiomarkerResult)
        assert result.pitch_mean_hz == 0.0
        assert result.jitter_pct == 0.0
        assert result.shimmer_pct == 0.0
        assert result.speaking_rate_sps == 0.0
        assert result.pause_ratio == 0.0
        assert result.mood_estimate == "neutral"

    def test_analyze_voice_short_samples(self) -> None:
        # Too short to contain a pitch period → zeros, not a fabricated default.
        result = self.engine.analyze_voice(audio_samples=[0.1, 0.2, 0.3])
        assert result.pitch_mean_hz == 0.0

    def test_analyze_voice_voiced_tone_measures_pitch(self) -> None:
        # A real 200 Hz tone is measured as ~200 Hz (within autocorrelation res).
        sr = self.engine._sr
        t = np.arange(int(sr * 0.6)) / sr
        samples = (0.5 * np.sin(2 * np.pi * 200.0 * t)).tolist()
        result = self.engine.analyze_voice(audio_samples=samples, user_id="u1")
        assert 180.0 <= result.pitch_mean_hz <= 220.0
        assert result.analyzed_at != ""

    def test_analyze_voice_noise_is_unvoiced(self) -> None:
        # White noise has no fundamental → measured pitch is zero, not invented.
        rng = np.random.default_rng(42)
        samples = rng.normal(0, 0.3, 2000).tolist()
        result = self.engine.analyze_voice(audio_samples=samples, user_id="u_noise")
        assert result.pitch_mean_hz == 0.0

    def test_analyze_voice_high_zcr(self) -> None:
        samples = [(-1) ** i * 0.5 for i in range(500)]
        result = self.engine.analyze_voice(audio_samples=samples, user_id="u2")
        assert result.stress_indicator > 0

    def test_analyze_voice_low_zcr(self) -> None:
        t = np.linspace(0, 1, 500)
        samples = (0.5 * np.sin(2 * np.pi * 2 * t)).tolist()
        result = self.engine.analyze_voice(audio_samples=samples, user_id="u3")
        assert result.mood_estimate in ("relaxed", "neutral", "stressed")

    def test_get_biomarker_history(self) -> None:
        self.engine.analyze_voice(user_id="u1")
        self.engine.analyze_voice(user_id="u1")
        self.engine.analyze_voice(user_id="u2")
        history_u1 = self.engine.get_biomarker_history("u1")
        history_u2 = self.engine.get_biomarker_history("u2")
        assert len(history_u1) == 2
        assert len(history_u2) == 1
        assert {r["analysis_id"] for r in history_u1}.isdisjoint(
            {r["analysis_id"] for r in history_u2}
        )

    def test_get_biomarker_history_empty(self) -> None:
        assert self.engine.get_biomarker_history("nobody") == []

    def test_get_biomarker_history_limit(self) -> None:
        for _ in range(5):
            self.engine.analyze_voice(user_id="u1")
        history = self.engine.get_biomarker_history("u1", limit=3)
        assert len(history) == 3

    def test_generate_soundscape_default(self) -> None:
        result = self.engine.generate_soundscape()
        assert result["soundscape_type"] == "rain"
        assert result["preview_samples"] > 0

    def test_generate_soundscape_rain(self) -> None:
        cfg = SoundscapeConfig(soundscape_type="rain", intensity=0.8)
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "rain"

    def test_generate_soundscape_ocean(self) -> None:
        cfg = SoundscapeConfig(soundscape_type="ocean")
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "ocean"

    def test_generate_soundscape_drone(self) -> None:
        cfg = SoundscapeConfig(soundscape_type="drone")
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "drone"

    def test_generate_soundscape_forest(self) -> None:
        cfg = SoundscapeConfig(soundscape_type="forest")
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "forest"

    def test_generate_soundscape_wind(self) -> None:
        cfg = SoundscapeConfig(soundscape_type="wind")
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "wind"

    def test_generate_soundscape_with_binaural(self) -> None:
        cfg = SoundscapeConfig(binaural_hz=10.0)
        result = self.engine.generate_soundscape(config=cfg)
        assert result["binaural_hz"] == 10.0

    def test_get_soundscape_types(self) -> None:
        types = self.engine.get_soundscape_types()
        assert len(types) == len(SoundscapeType)
        names = {t["type"] for t in types}
        assert "rain" in names
        assert "drone" in names

    def test_update_twin(self) -> None:
        twin = self.engine.update_twin("u1", stress=0.8, energy=0.3)
        assert isinstance(twin, DigitalTwinState)
        assert twin.stress_level == 0.8
        assert twin.energy_level == 0.3

    def test_update_twin_clamps(self) -> None:
        twin = self.engine.update_twin("u1", stress=1.5, energy=-0.5)
        assert twin.stress_level == 1.0
        assert twin.energy_level == 0.0

    def test_update_twin_partial(self) -> None:
        self.engine.update_twin("u1", stress=0.5)
        twin = self.engine.update_twin("u1", energy=0.9)
        assert twin.stress_level == 0.5
        assert twin.energy_level == 0.9

    def test_update_twin_focus(self) -> None:
        twin = self.engine.update_twin("u1", focus=0.2)
        assert twin.focus_level == 0.2

    def test_update_twin_sleep_quality(self) -> None:
        twin = self.engine.update_twin("u1", sleep_quality=0.1)
        assert twin.sleep_quality == 0.1

    def test_update_twin_coherence(self) -> None:
        twin = self.engine.update_twin("u1", coherence=0.9)
        assert twin.coherence == 0.9

    def test_get_twin(self) -> None:
        self.engine.update_twin("u1", stress=0.5)
        self.engine.update_twin("u2", stress=0.9)
        twin = self.engine.get_twin("u1")
        assert twin is not None
        assert twin["stress_level"] == 0.5
        assert self.engine.delete_twin("u2") is True
        assert self.engine.delete_twin("u2") is False
        assert self.engine.get_twin("u2") is None
        remaining = self.engine.get_twin("u1")
        assert remaining is not None
        assert remaining["stress_level"] == 0.5

    def test_get_twin_nonexistent(self) -> None:
        assert self.engine.get_twin("nobody") is None

    def test_recommend_from_twin_stress(self) -> None:
        twin = self.engine.update_twin("u1", stress=0.9)
        assert twin.recommended_protocol == "relax-stress-001"

    def test_recommend_from_twin_sleep(self) -> None:
        twin = self.engine.update_twin("u1", stress=0.3, sleep_quality=0.1)
        assert twin.recommended_protocol == "sleep-deep-delta-001"

    def test_recommend_from_twin_focus(self) -> None:
        twin = self.engine.update_twin("u1", stress=0.3, sleep_quality=0.5, focus=0.2)
        assert twin.recommended_protocol == "focus-deep-work-001"

    def test_recommend_from_twin_energy(self) -> None:
        twin = self.engine.update_twin("u1", stress=0.3, sleep_quality=0.5, focus=0.5, energy=0.1)
        assert twin.recommended_protocol == "energy-morning-001"

    def test_recommend_from_twin_default(self) -> None:
        twin = self.engine.update_twin("u1", stress=0.3, sleep_quality=0.5, focus=0.5, energy=0.5)
        assert twin.recommended_protocol == "meditation-theta-001"


class TestNumpyFallbackPath:
    """Force the ZCR/NumPy fallback (Rust disabled) so the pure-Python maths runs."""

    def test_analyze_voice_zcr_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(voiceai_engine, "_HAS_RUST", False)
        engine = VoiceAI(sample_rate=4410)
        samples = [(-1) ** i * 0.5 for i in range(500)]
        result = engine.analyze_voice(audio_samples=samples, user_id="z")
        assert result.pitch_mean_hz > 0
        assert 0.0 <= result.stress_indicator <= 1.0
        assert result.mood_estimate in ("relaxed", "neutral", "stressed")

    def test_soundscape_numpy_rain_pink_noise(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(voiceai_engine, "_HAS_RUST", False)
        engine = VoiceAI(sample_rate=4410)
        result = engine.generate_soundscape(SoundscapeConfig(soundscape_type="rain"))
        assert result["preview_samples"] == 4410 * 10
        assert result["rms"] >= 0.0

    def test_soundscape_numpy_drone(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(voiceai_engine, "_HAS_RUST", False)
        engine = VoiceAI(sample_rate=4410)
        result = engine.generate_soundscape(SoundscapeConfig(soundscape_type="drone"))
        assert result["soundscape_type"] == "drone"
        assert result["rms"] >= 0.0

    def test_soundscape_numpy_plain_noise_branch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(voiceai_engine, "_HAS_RUST", False)
        engine = VoiceAI(sample_rate=4410)
        # forest takes neither the pink-noise nor the drone branch.
        result = engine.generate_soundscape(SoundscapeConfig(soundscape_type="forest"))
        assert result["soundscape_type"] == "forest"

    def test_soundscape_rust_numpy_key_parity(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rust = VoiceAI(4410).generate_soundscape(SoundscapeConfig(soundscape_type="rain"))
        monkeypatch.setattr(voiceai_engine, "_HAS_RUST", False)
        numpy_result = VoiceAI(4410).generate_soundscape(SoundscapeConfig(soundscape_type="rain"))
        assert set(rust) == set(numpy_result)

        without = fresh_copy(voiceai_engine, monkeypatch, modules={"fluctara_engine": None})
        assert without._HAS_RUST is False
        assert without._rust_analyze_voice_with_dispersion is None

        legacy_stub = ModuleType("fluctara_engine")
        legacy_stub.__dict__["py_generate_soundscape"] = lambda *_a: ([0.0, 0.0], 0.0)
        legacy = fresh_copy(voiceai_engine, monkeypatch, modules={"fluctara_engine": legacy_stub})
        assert legacy._HAS_RUST is True
        assert legacy._rust_analyze_voice_with_dispersion is None


class TestVoiceAIPerformance:
    """Biomarker analysis runs on uploaded audio; keep the per-call cost bounded."""

    def test_analyze_voice_budget(self) -> None:
        engine = VoiceAI(sample_rate=4410)
        samples = (0.3 * np.sin(np.linspace(0, 20, 500))).tolist()
        start = time.perf_counter()
        for _ in range(500):
            engine.analyze_voice(audio_samples=samples, user_id="perf")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(4.5), f"analyze_voice too slow: {elapsed:.3f}s for 500 calls"
