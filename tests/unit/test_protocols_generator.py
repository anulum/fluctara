# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Clinical Protocol Engine
"""Tests for the clinical protocol engine.

Covers 40 Hz gamma (Iaccarino et al. 2016), vagus-nerve, HRV-coherence and
tinnitus generation through both the Rust generator path and the forced
NumPy fallback, the raised-cosine envelope ramp, session lifecycle, protocol
metadata lookup, and a generation timing budget. The Rust and NumPy paths
are checked for structural parity (channel count, result keys, bounded
peaks) on identical configs.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
import pytest

from fluctara.protocols import generator as engine
from fluctara.protocols.generator import (
    ClinicalProtocolGenerator,
    CoherenceLevel,
    GammaConfig,
    GammaProtocolType,
    HRVConfig,
    ProtocolSession,
    TinnitusConfig,
    TinnitusProtocol,
    VagusConfig,
    VagusMode,
)
from tests.unit._module_copy import fresh_copy
from tests.unit._perf_budget import perf_budget


def _numpy_engine(sample_rate: int = 4410) -> ClinicalProtocolGenerator:
    """An engine with the Rust generators disabled, forcing the NumPy path."""
    eng = ClinicalProtocolGenerator(sample_rate=sample_rate)
    eng._rust_binaural = None
    eng._rust_isochronic = None
    return eng


class TestClinicalProtocolGenerator:
    """Clinical protocol audio synthesis, metadata lookup, envelopes, and sessions."""

    def setup_method(self) -> Any:
        """Create a generator at 4,410 Hz for each test."""
        self.engine = ClinicalProtocolGenerator(sample_rate=4410)

    def test_generate_gamma_default(self) -> None:
        """Default gamma synthesis outputs stereo metadata with left and right peaks."""
        result = self.engine.generate_gamma(1.0)
        assert result["duration_s"] == 1.0
        assert result["channels"] == 2
        assert "peak_l" in result
        assert "peak_r" in result

    def test_generate_gamma_no_binaural(self) -> None:
        """Disabling binaural output produces a mono signal with a positive bounded peak."""
        cfg = GammaConfig(include_binaural=False)
        result = self.engine.generate_gamma(1.0, config=cfg)
        assert result["channels"] == 1
        assert "peak" in result
        assert 0.0 < result["peak"] <= 1.0

    def test_generate_gamma_custom_config(self) -> None:
        """Custom carrier, modulation depth, and ramp produce stereo metadata."""
        cfg = GammaConfig(
            carrier_frequency=300.0,
            modulation_depth=0.5,
            include_binaural=True,
            include_isochronic=False,
            ramp_seconds=0.5,
        )
        result = self.engine.generate_gamma(2.0, config=cfg)
        assert result["channels"] == 2
        assert result["duration_s"] == 2.0

    def test_generate_vagus_default(self) -> None:
        """Default vagus synthesis uses ``ssp_inspired`` mode and reports a peak."""
        result = self.engine.generate_vagus(1.0)
        assert result["duration_s"] == 1.0
        assert result["mode"] == "ssp_inspired"
        assert "peak" in result

    def test_generate_vagus_custom(self) -> None:
        """Custom vagus mode and intensity propagate to the returned metadata."""
        cfg = VagusConfig(mode=VagusMode.LOW_FREQUENCY, intensity=0.5)
        result = self.engine.generate_vagus(1.0, config=cfg)
        assert result["mode"] == "low_frequency"

    def test_generate_hrv_guide_default(self) -> None:
        """Default HRV guide targets 6.0 breaths/min and 0.1 Hz coherence."""
        result = self.engine.generate_hrv_guide(1.0)
        assert result["duration_s"] == 1.0
        assert result["breathing_rate"] == 6.0
        assert result["target_coherence_hz"] == 0.1

    def test_generate_hrv_guide_custom(self) -> None:
        """Custom breathing rate propagates to HRV guide metadata."""
        cfg = HRVConfig(breathing_rate=8.0, target_frequency=0.13)
        result = self.engine.generate_hrv_guide(1.0, config=cfg)
        assert result["breathing_rate"] == 8.0

    def test_generate_tinnitus_notched_music(self) -> None:
        """Default tinnitus synthesis selects notched music with ``notch_hz``."""
        result = self.engine.generate_tinnitus(1.0)
        assert result["protocol"] == "notched_music"
        assert "notch_hz" in result

    def test_generate_tinnitus_masking(self) -> None:
        """Masking tinnitus configuration reports ``masking_level``."""
        cfg = TinnitusConfig(protocol=TinnitusProtocol.MASKING, masking_level=0.5)
        result = self.engine.generate_tinnitus(1.0, config=cfg)
        assert result["protocol"] == "masking"
        assert result["masking_level"] == 0.5

    def test_generate_tinnitus_residual_inhibition(self) -> None:
        """Residual inhibition omits notch and masking keys."""
        cfg = TinnitusConfig(protocol=TinnitusProtocol.RESIDUAL_INHIBITION)
        result = self.engine.generate_tinnitus(1.0, config=cfg)
        assert result["protocol"] == "residual_inhibition"
        assert "notch_hz" not in result
        assert "masking_level" not in result

    def test_tinnitus_catalogue_does_not_offer_neuromodulation(self) -> None:
        """The catalogue lists the three offered sounds; neuromodulation is withdrawn."""
        offered = ["notched_music", "residual_inhibition", "masking"]
        assert [p.value for p in TinnitusProtocol] == offered
        assert self.engine.get_protocol_info("tinnitus")["protocols"] == offered

    def test_start_session(self) -> None:
        """Starting a session records protocol type, config, and open end time."""
        session = self.engine.start_session("gamma", config={"freq": 40})
        assert isinstance(session, ProtocolSession)
        assert session.protocol_type == "gamma"
        assert session.config == {"freq": 40}
        assert session.ended_at is None

    def test_start_session_no_config(self) -> None:
        """Starting a session without config defaults to an empty mapping."""
        session = self.engine.start_session("hrv")
        assert session.config == {}

    def test_stop_session(self) -> None:
        """Stopping an active session stamps ``ended_at``."""
        session = self.engine.start_session("gamma")
        stopped = self.engine.stop_session(session.session_id)
        assert stopped is not None
        assert stopped.ended_at is not None

    def test_stop_session_nonexistent(self) -> None:
        """Stopping an unknown session identifier returns ``None``."""
        result = self.engine.stop_session("no-id")
        assert result is None

    def test_get_session(self) -> None:
        """Looking up a started session returns the stored record."""
        session = self.engine.start_session("hrv")
        fetched = self.engine.get_session(session.session_id)
        assert fetched is not None
        assert fetched.session_id == session.session_id

    def test_get_session_nonexistent(self) -> None:
        """Looking up an unknown session identifier returns ``None``."""
        assert self.engine.get_session("no-id") is None

    def test_list_sessions(self) -> None:
        """Listing sessions returns all created sessions."""
        self.engine.start_session("gamma")
        self.engine.start_session("vagus")
        sessions = self.engine.list_sessions()
        assert len(sessions) == 2

    def test_list_sessions_limit(self) -> None:
        """Listing sessions honours the ``limit`` cap."""
        for i in range(5):
            self.engine.start_session(f"proto_{i}")
        sessions = self.engine.list_sessions(limit=3)
        assert len(sessions) == 3

    def test_get_protocol_info_gamma(self) -> None:
        """Gamma protocol info exposes its display name."""
        info = self.engine.get_protocol_info("gamma")
        assert info["name"] == "40Hz Gamma Stimulation"

    def test_get_protocol_info_vagus(self) -> None:
        """Vagus protocol info lists its supported modes."""
        info = self.engine.get_protocol_info("vagus")
        assert "modes" in info

    def test_get_protocol_info_hrv(self) -> None:
        """HRV protocol info reports the 0.1 Hz resonance target."""
        info = self.engine.get_protocol_info("hrv")
        assert info["target_coherence_hz"] == 0.1

    def test_get_protocol_info_tinnitus(self) -> None:
        """Tinnitus protocol info exposes the offered protocols."""
        info = self.engine.get_protocol_info("tinnitus")
        assert "protocols" in info

    def test_get_protocol_info_unknown(self) -> None:
        """Unknown protocol names return an error dictionary."""
        info = self.engine.get_protocol_info("nonexistent")
        assert info == {"error": "unknown protocol"}

    def test_envelope_ramp(self) -> None:
        """Raised-cosine envelope tapers smoothly near both ends and peaks at unity."""
        env = self.engine._envelope(44100, 1.0)
        assert env[0] < 0.01
        assert abs(env[len(env) // 2] - 1.0) < 0.01
        assert env[-1] < 0.01

    def test_envelope_no_ramp(self) -> None:
        """Zero ramp duration leaves the envelope flat at unity."""
        env = self.engine._envelope(100, 0.0)
        assert all(e == 1.0 for e in env)

    def test_envelope_ramp_too_large(self) -> None:
        """A ramp longer than half the buffer leaves the envelope flat at unity."""
        # ramp larger than half the signal => no ramp applied
        env = self.engine._envelope(10, 100.0)
        assert all(e == 1.0 for e in env)

    def test_gamma_protocol_type_enum(self) -> None:
        """Gamma protocol enum serialises expected wire strings."""
        assert GammaProtocolType.AUDIO_ONLY.value == "audio_only"
        assert GammaProtocolType.MULTIMODAL.value == "multimodal"

    def test_coherence_level_enum(self) -> None:
        """Coherence level enum serialises expected wire strings."""
        assert CoherenceLevel.LOW.value == "low"
        assert CoherenceLevel.HIGH.value == "high"


class TestNumpyFallbackPath:
    """Force the NumPy generators (Rust disabled) and check structural parity."""

    def test_gamma_numpy_binaural(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Absent compiled engine selects NumPy fallback for stereo gamma synthesis."""
        without = fresh_copy(engine, monkeypatch, modules={"fluctara_engine": None})
        assert without._HAS_RUST is False
        result = _numpy_engine().generate_gamma(0.2)
        assert result["rust_accelerated"] is False
        assert result["channels"] == 2
        assert result["peak_l"] >= 0.0
        assert result["peak_r"] >= 0.0

    def test_gamma_numpy_mono(self) -> None:
        """NumPy fallback synthesises mono gamma with a non-negative peak."""
        cfg = GammaConfig(include_binaural=False)
        result = _numpy_engine().generate_gamma(0.2, config=cfg)
        assert result["rust_accelerated"] is False
        assert result["channels"] == 1
        assert result["peak"] >= 0.0

    def test_vagus_numpy(self) -> None:
        """NumPy fallback synthesises vagus audio metadata."""
        result = _numpy_engine().generate_vagus(0.2)
        assert result["rust_accelerated"] is False
        assert result["peak"] >= 0.0

    def test_hrv_numpy(self) -> None:
        """NumPy fallback synthesises HRV guide metadata."""
        result = _numpy_engine().generate_hrv_guide(0.2)
        assert result["rust_accelerated"] is False
        assert result["peak"] >= 0.0

    def test_tinnitus_numpy_has_no_rust_flag_in_info(self) -> None:
        """NumPy fallback reports ``rust_accelerated=False`` on tinnitus metadata."""
        result = _numpy_engine().generate_tinnitus(0.2)
        assert result["rust_accelerated"] is False
        assert result["protocol"] == "notched_music"

    @pytest.mark.skipif(not engine._HAS_RUST, reason="requires the Rust extension")
    def test_rust_and_numpy_share_structure(self) -> None:
        """Compiled engine and NumPy fallback produce matching stereo result structure."""
        rust = ClinicalProtocolGenerator(sample_rate=4410).generate_gamma(0.2)
        numpy_result = _numpy_engine().generate_gamma(0.2)
        assert rust["channels"] == numpy_result["channels"]
        assert set(numpy_result) <= set(rust) | {"rust_accelerated"}
        assert rust["rust_accelerated"] != numpy_result["rust_accelerated"]


class TestGammaFrequency:
    """``generate_gamma`` synthesises at the configured frequency and names it."""

    @pytest.mark.parametrize("binaural", [True, False])
    def test_default_engine_names_the_configured_frequency(self, binaural: bool) -> None:
        """The engine's own path (native when built) reports the configured frequency."""
        cfg = GammaConfig(frequency=42.5, include_binaural=binaural)
        result = ClinicalProtocolGenerator(sample_rate=4410).generate_gamma(0.2, config=cfg)
        assert result["frequency_hz"] == 42.5

    @pytest.mark.parametrize("binaural", [True, False])
    def test_numpy_path_names_the_configured_frequency(self, binaural: bool) -> None:
        """The NumPy path reports the configured frequency."""
        cfg = GammaConfig(frequency=37.0, include_binaural=binaural)
        assert _numpy_engine().generate_gamma(0.2, config=cfg)["frequency_hz"] == 37.0

    def test_default_frequency_is_40_hz(self) -> None:
        """Without a config the stimulus is the 40 Hz reference."""
        assert _numpy_engine().generate_gamma(0.2)["frequency_hz"] == 40.0

    def test_numpy_mono_peak_follows_the_configured_frequency(self) -> None:
        """The mono peak is that of ``carrier · ½(1 + depth · sin 2πft)`` at the configured f."""
        cfg = GammaConfig(frequency=42.5, include_binaural=False, ramp_seconds=0.0)
        result = _numpy_engine().generate_gamma(0.2, config=cfg)
        t = np.linspace(0, 0.2, 882)

        def peak(frequency: float) -> float:
            modulation = 0.5 * (1 + 0.8 * np.sin(2 * np.pi * frequency * t))
            return float(np.max(np.abs(np.sin(2 * np.pi * 250.0 * t) * modulation)))

        assert result["peak"] == pytest.approx(peak(42.5), abs=1e-12)
        assert result["peak"] != pytest.approx(peak(40.0), abs=1e-6)

    @pytest.mark.parametrize("frequency", [0.0, -5.0, float("nan"), float("inf")])
    def test_non_positive_or_non_finite_frequency_is_refused(self, frequency: float) -> None:
        """A frequency that is not finite and positive is a ``ValueError``."""
        engine = ClinicalProtocolGenerator(sample_rate=4410)
        with pytest.raises(ValueError, match="gamma frequency must be finite and positive"):
            engine.generate_gamma(0.2, GammaConfig(frequency=frequency))


class TestProtocolEnginePerformance:
    """Short-buffer generation stays within a processor-time budget on the NumPy path."""

    def test_numpy_generation_budget(self) -> None:
        """400 short NumPy gamma and HRV buffers stay within the processor-time budget."""
        engine = _numpy_engine(sample_rate=4410)
        start = time.thread_time()
        for _ in range(200):
            engine.generate_gamma(0.05)
            engine.generate_hrv_guide(0.05)
        elapsed = time.thread_time() - start
        assert elapsed < perf_budget(4.5), (
            f"numpy generation too slow: {elapsed:.3f}s for 400 buffers"
        )
