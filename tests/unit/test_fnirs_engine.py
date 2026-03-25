# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Unit tests for fNIRS engine — HemodynamicAnalyzer, NeurofeedbackManager, BrainMapper, FNIRSEngine."""

from __future__ import annotations

import math

import pytest

from fluctara.fnirs.engine import (
    BrainMapper,
    BrainRegion,
    FNIRSDevice,
    FNIRSEngine,
    HemodynamicAnalyzer,
    NeurofeedbackProtocol,
    NeurofeedbackManager,
    SignalQuality,
)


# ---------------------------------------------------------------------------
# HemodynamicAnalyzer
# ---------------------------------------------------------------------------


def test_hemodynamics_insufficient_channels():
    analyzer = HemodynamicAnalyzer()
    result = analyzer.calculate_hemodynamics([100.0], [200.0])
    assert result["hbo"] == 0.0
    assert result["hbr"] == 0.0
    assert result["error"] == "insufficient_channels"


def test_hemodynamics_default_wavelengths():
    analyzer = HemodynamicAnalyzer()
    raw = [900.0, 850.0]
    baseline = [1000.0, 1000.0]
    result = analyzer.calculate_hemodynamics(raw, baseline)
    assert "hbo" in result
    assert "hbr" in result
    assert "hbt" in result
    assert "coe" in result
    assert "error" not in result
    assert result["hbt"] == pytest.approx(result["hbo"] + result["hbr"], abs=1e-3)


def test_hemodynamics_no_change_when_equal():
    analyzer = HemodynamicAnalyzer()
    intensities = [1000.0, 1000.0]
    result = analyzer.calculate_hemodynamics(intensities, intensities)
    assert result["hbo"] == pytest.approx(0.0, abs=1e-6)
    assert result["hbr"] == pytest.approx(0.0, abs=1e-6)
    assert result["hbt"] == pytest.approx(0.0, abs=1e-6)


def test_hemodynamics_custom_wavelengths():
    analyzer = HemodynamicAnalyzer()
    raw = [950.0, 920.0]
    baseline = [1000.0, 1000.0]
    result = analyzer.calculate_hemodynamics(raw, baseline, wavelengths=[760, 850])
    assert result["hbo"] != 0.0 or result["hbr"] != 0.0
    # COE = hbo / (hbo + hbr + eps); not clamped, so just check it is finite
    assert math.isfinite(result["coe"])


def test_signal_quality_excellent():
    analyzer = HemodynamicAnalyzer()
    # Very low CV: stdev / mean < 0.02
    data = [1000.0, 1001.0, 999.0, 1000.5, 999.5, 1000.2, 999.8, 1000.1]
    quality = analyzer.assess_signal_quality(data, 10.0)
    assert quality == SignalQuality.EXCELLENT


def test_signal_quality_poor_and_unusable():
    analyzer = HemodynamicAnalyzer()
    # High variance -> poor or unusable
    noisy = [100.0, 200.0, 50.0, 300.0, 10.0, 250.0, 400.0, 5.0]
    quality = analyzer.assess_signal_quality(noisy, 10.0)
    assert quality in (SignalQuality.POOR, SignalQuality.UNUSABLE)

    # Too few samples
    quality_short = analyzer.assess_signal_quality([1.0, 2.0], 10.0)
    assert quality_short == SignalQuality.UNUSABLE


def test_detect_activation_positive():
    analyzer = HemodynamicAnalyzer()
    result = analyzer.detect_activation(baseline=5.0, current=8.0, threshold_sd=2.0)
    assert result["delta"] == pytest.approx(3.0, abs=1e-3)
    assert result["z_score"] > 0
    assert result["activated"] is True
    assert result["deactivated"] is False


def test_detect_activation_deactivated():
    analyzer = HemodynamicAnalyzer()
    result = analyzer.detect_activation(baseline=10.0, current=4.0, threshold_sd=2.0)
    assert result["delta"] < 0
    assert result["deactivated"] is True
    assert result["activated"] is False


def test_laterality_index_left_dominant():
    analyzer = HemodynamicAnalyzer()
    result = analyzer.calculate_laterality_index(left=8.0, right=2.0)
    assert result["laterality_index"] > 0.2
    assert result["dominant"] == "left"


def test_laterality_index_bilateral():
    analyzer = HemodynamicAnalyzer()
    result = analyzer.calculate_laterality_index(left=5.0, right=5.0)
    assert result["laterality_index"] == pytest.approx(0.0, abs=0.01)
    assert result["dominant"] == "bilateral"


# ---------------------------------------------------------------------------
# NeurofeedbackManager
# ---------------------------------------------------------------------------


def test_neurofeedback_start_and_end_training():
    mgr = NeurofeedbackManager()
    info = mgr.start_training(
        session_id="sess01",
        protocol=NeurofeedbackProtocol.FOCUS_TRAINING,
        user_id="user42",
        difficulty=3,
    )
    assert "id" in info
    assert info["protocol"] == NeurofeedbackProtocol.FOCUS_TRAINING
    assert info["user_id"] == "user42"
    assert info["difficulty"] == 3

    summary = mgr.end_training(info["id"])
    assert summary["training_id"] == info["id"]
    assert summary["final_score"] == 0.0
    assert summary["samples_collected"] == 0


def test_neurofeedback_process_feedback_builds_baseline():
    mgr = NeurofeedbackManager()
    info = mgr.start_training(
        session_id="sess02",
        protocol=NeurofeedbackProtocol.PFC_UPREGULATION,
        user_id="user1",
    )
    tid = info["id"]
    measure = info["target_measure"]

    # Feed 5 samples to establish the baseline
    for i in range(5):
        fb = mgr.process_feedback(tid, {measure: 10.0 + i * 0.1})
        assert fb["training_id"] == tid

    # After 5 samples, baseline should be established
    summary = mgr.end_training(tid)
    assert summary["baseline"] != 0.0
    assert summary["samples_collected"] == 5


def test_neurofeedback_score_increases_on_success():
    mgr = NeurofeedbackManager()
    info = mgr.start_training(
        session_id="sess03",
        protocol=NeurofeedbackProtocol.FOCUS_TRAINING,
        user_id="user2",
        difficulty=1,
    )
    tid = info["id"]
    measure = info["target_measure"]

    # Establish baseline at 10.0
    for _ in range(5):
        mgr.process_feedback(tid, {measure: 10.0})

    # Push well above baseline to trigger success
    fb = mgr.process_feedback(tid, {measure: 30.0})
    assert fb["score"] > 0.0
    assert fb["success"] is True
    assert fb["visual"]["color"] == "#00ff88"


def test_neurofeedback_end_nonexistent_raises():
    mgr = NeurofeedbackManager()
    with pytest.raises(KeyError):
        mgr.end_training("nonexistent_id")


# ---------------------------------------------------------------------------
# BrainMapper
# ---------------------------------------------------------------------------


def test_brain_mapper_activation_map():
    mapper = BrainMapper()
    values = {
        BrainRegion.LEFT_PFC: 8.0,
        BrainRegion.RIGHT_PFC: 3.0,
        BrainRegion.ACC: -2.0,
    }
    result = mapper.create_activation_map(values)
    assert result["peak_region"] == BrainRegion.LEFT_PFC
    regions = result["regions"]
    assert regions[BrainRegion.LEFT_PFC]["normalized"] == pytest.approx(0.8, abs=1e-6)
    assert regions[BrainRegion.ACC]["normalized"] == pytest.approx(-0.2, abs=1e-6)


def test_brain_mapper_heatmap_resolution():
    mapper = BrainMapper()
    values = {BrainRegion.LEFT_PFC: 5.0}
    amap = mapper.create_activation_map(values)
    hmap = mapper.create_heatmap(amap, resolution=20)
    assert len(hmap["grid"]) == 20
    assert len(hmap["grid"][0]) == 20
    assert hmap["resolution"] == 20
    # At least one non-zero cell near left PFC coordinates
    flat = [cell for row in hmap["grid"] for cell in row]
    assert max(flat) > 0.0


# ---------------------------------------------------------------------------
# FNIRSEngine (integration of sub-engines)
# ---------------------------------------------------------------------------


def test_engine_connect_and_disconnect_device():
    engine = FNIRSEngine()
    info = engine.connect_device(FNIRSDevice.MENDI, user_id="u1")
    assert info["device"] == FNIRSDevice.MENDI
    assert info["user_id"] == "u1"
    device_id = info["id"]

    assert len(engine.list_devices()) == 1
    result = engine.disconnect_device(device_id)
    assert result["disconnected"] is True
    assert len(engine.list_devices()) == 0


def test_engine_disconnect_unknown_raises():
    engine = FNIRSEngine()
    with pytest.raises(KeyError):
        engine.disconnect_device("no_such_device")


def test_engine_start_stop_get_session():
    engine = FNIRSEngine()
    sess = engine.start_session(user_id="u2", device=FNIRSDevice.NIRX)
    assert sess["user_id"] == "u2"
    assert sess["device"] == FNIRSDevice.NIRX
    assert sess["ended_at"] is None
    assert len(sess["channels"]) <= 8

    fetched = engine.get_session(sess["id"])
    assert fetched["id"] == sess["id"]

    stopped = engine.stop_session(sess["id"])
    assert stopped["ended_at"] is not None


def test_engine_start_session_with_protocol():
    engine = FNIRSEngine()
    sess = engine.start_session(
        user_id="u3",
        device=FNIRSDevice.ARTINIS,
        protocol=NeurofeedbackProtocol.WORKING_MEMORY,
    )
    assert sess["protocol"] == NeurofeedbackProtocol.WORKING_MEMORY


def test_engine_list_protocols():
    engine = FNIRSEngine()
    protos = engine.list_protocols()
    assert len(protos) == 8
    ids = {p["id"] for p in protos}
    assert NeurofeedbackProtocol.FOCUS_TRAINING in ids
    assert NeurofeedbackProtocol.MEDITATION_DEPTH in ids
    # threshold_sd should be excluded from the public listing
    for p in protos:
        assert "threshold_sd" not in p


def test_engine_fuse_modalities_fnirs_only():
    engine = FNIRSEngine()
    fusion = engine.fuse_modalities(fnirs={"hbo": 5.0, "hbr": -1.0, "hbt": 4.0})
    assert fusion["fnirs_state"]["hbo"] == 5.0
    assert fusion["eeg_state"] is None
    assert fusion["hrv_state"] is None
    assert 0.0 <= fusion["unified_state"]["arousal"] <= 1.0
    assert fusion["confidence"] > 0


def test_engine_fuse_modalities_all_three():
    engine = FNIRSEngine()
    fusion = engine.fuse_modalities(
        fnirs={"hbo": 5.0, "hbr": -1.0, "hbt": 4.0, "region": "dlpfc_left"},
        eeg={"alpha_power": 8.0, "frontal_asymmetry": 0.3},
        hrv={"rmssd": 55.0},
    )
    assert fusion["eeg_state"] is not None
    assert fusion["hrv_state"] is not None
    assert fusion["coherence_score"] > 0
    assert fusion["confidence"] > fusion["confidence"].__class__(0.6)
    assert fusion["unified_state"]["valence"] == pytest.approx(0.3, abs=1e-6)


def test_engine_properties_return_sub_engines():
    engine = FNIRSEngine()
    assert isinstance(engine.analyzer, HemodynamicAnalyzer)
    assert isinstance(engine.neurofeedback, NeurofeedbackManager)
    assert isinstance(engine.mapper, BrainMapper)
