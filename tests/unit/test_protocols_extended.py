# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import numpy as np

from fluctara.protocols.ans import PROTOCOLS as ANS_PROTOCOLS
from fluctara.protocols.ans import HRVMetrics, select_protocol
from fluctara.protocols.breath_pacer import PATTERNS as BREATH_PATTERNS
from fluctara.protocols.breath_pacer import BreathPacerEngine
from fluctara.protocols.chronotype import estimate_state, profile_from_meq
from fluctara.protocols.cross_modal import CrossModalEngine, SyncMode, golden_ratio_set
from fluctara.protocols.iaf import CognitiveState, estimate_iaf, recommend
from fluctara.protocols.theta_gamma import CONFIGS, measure_pac

# --- IAF ---


def test_iaf_estimate_age_dependent():
    young = estimate_iaf(25)
    old = estimate_iaf(70)
    assert young.iaf_hz > old.iaf_hz


def test_iaf_personalized_bands():
    profile = estimate_iaf(30)
    bands = profile.bands
    assert "lower_alpha" in bands
    assert "upper_alpha" in bands
    assert bands["lower_alpha"][0] < bands["upper_alpha"][0]


def test_iaf_recommend():
    profile = estimate_iaf(30)
    target = recommend(profile, CognitiveState.FOCUS)
    assert target.frequency_hz > profile.iaf_hz


# --- Theta-Gamma Coupling ---


def test_pac_synthetic():
    sr = 256.0
    t = np.arange(0, 2, 1 / sr)
    theta = np.sin(2 * np.pi * 6 * t)
    gamma = (0.5 + 0.5 * theta) * np.sin(2 * np.pi * 40 * t)
    signal = theta + 0.3 * gamma
    result = measure_pac(signal, sr, (4, 8), (30, 50))
    assert result.modulation_index >= 0


def test_coupling_configs_defined():
    assert len(CONFIGS) >= 3


# --- ANS ---


def test_ans_select_parasympathetic():
    metrics = HRVMetrics(rmssd_ms=45.0, sdnn_ms=50.0, lf_power=300.0, hf_power=600.0)
    result = select_protocol(metrics, "calm")
    assert result.mode is not None


def test_ans_protocols_exist():
    assert len(ANS_PROTOCOLS) >= 3


# --- Breath Pacer ---


def test_breath_pacer_create_session():
    eng = BreathPacerEngine()
    session = eng.create_session("coherence")
    assert session.pattern_id == "coherence"
    assert session.is_active


def test_breath_patterns_defined():
    assert "coherence" in BREATH_PATTERNS
    assert "box" in BREATH_PATTERNS


# --- Chronotype ---


def test_meq_profile_classification():
    evening = profile_from_meq(25)
    morning = profile_from_meq(70)
    assert "evening" in evening.chronotype.value.lower()
    assert "morning" in morning.chronotype.value.lower()


def test_circadian_estimate_state():
    profile = profile_from_meq(51)
    state = estimate_state(profile, 14.0)
    assert state.alertness >= 0
    assert state.phase is not None


# --- Cross-Modal ---


def test_crossmodal_register_and_tick():
    eng = CrossModalEngine()
    eng.register("audio", 10.0)
    eng.register("visual", 10.0)
    eng.set_master_frequency(10.0)
    eng.set_sync_mode(SyncMode.PHASE_LOCKED)
    result = eng.tick()
    assert "quality" in result


def test_golden_ratio_set():
    freqs = golden_ratio_set(8.0, 5)
    assert len(freqs) == 5
    assert freqs[0] == 8.0
    for i in range(1, len(freqs)):
        assert freqs[i] > freqs[i - 1]
