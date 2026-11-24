# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test FNIRS Suite
"""Unit tests for the fNIRS suite — HemodynamicAnalyzer, NeurofeedbackTrainer, BrainMapper."""

from __future__ import annotations

import math
from typing import cast

import pytest

from fluctara.fnirs.suite import (
    DPF_VALUES,
    EXTINCTION_COEFFICIENTS,
    BrainMapper,
    BrainRegion,
    FNIRSDevice,
    FNIRSSuite,
    HemodynamicAnalyzer,
    NeurofeedbackProtocol,
    NeurofeedbackTrainer,
    SignalQuality,
)

# ---------------------------------------------------------------------------
# HemodynamicAnalyzer
# ---------------------------------------------------------------------------


def test_hemodynamics_insufficient_channels() -> None:
    analyzer = HemodynamicAnalyzer()
    result = analyzer.calculate_hemodynamics([100.0], [200.0])
    assert result["hbo"] == 0.0
    assert result["hbr"] == 0.0
    assert result["error"] == "insufficient_channels"
    short_wl = analyzer.calculate_hemodynamics([900.0, 900.0], [1000.0, 1000.0], wavelengths=[760])
    assert short_wl["error"] == "insufficient_channels"
    bad_sep = analyzer.calculate_hemodynamics([900.0, 900.0], [1000.0, 1000.0], separation_mm=0)
    assert bad_sep["error"] == "invalid_separation"
    neg_sep = analyzer.calculate_hemodynamics([900.0, 900.0], [1000.0, 1000.0], separation_mm=-10)
    assert neg_sep["error"] == "invalid_separation"
    nan_int = analyzer.calculate_hemodynamics([float("nan"), 900.0], [1000.0, 1000.0])
    assert nan_int["error"] == "invalid_intensity"
    inf_base = analyzer.calculate_hemodynamics([900.0, 900.0], [1000.0, float("inf")])
    assert inf_base["error"] == "invalid_intensity"


def test_hemodynamics_default_wavelengths() -> None:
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


def test_hemodynamics_no_change_when_equal() -> None:
    analyzer = HemodynamicAnalyzer()
    intensities = [1000.0, 1000.0]
    result = analyzer.calculate_hemodynamics(intensities, intensities)
    assert result["hbo"] == pytest.approx(0.0, abs=1e-6)
    assert result["hbr"] == pytest.approx(0.0, abs=1e-6)
    assert result["hbt"] == pytest.approx(0.0, abs=1e-6)


def test_hemodynamics_custom_wavelengths() -> None:
    analyzer = HemodynamicAnalyzer()
    raw = [950.0, 920.0]
    baseline = [1000.0, 1000.0]
    result = analyzer.calculate_hemodynamics(raw, baseline, wavelengths=[760, 850])
    assert result["hbo"] != 0.0 or result["hbr"] != 0.0
    assert math.isfinite(result["coe"])


def _intensities(
    wavelengths: tuple[int, int], hbo_um: float, hbr_um: float, separation_mm: int = 30
) -> list[float]:
    """Detected intensities (baseline 1000) for known concentration changes, decadic MBLL."""
    out = []
    for wl in wavelengths:
        epsilon_hbo = EXTINCTION_COEFFICIENTS["hbo"][wl]
        epsilon_hbr = EXTINCTION_COEFFICIENTS["hbr"][wl]
        delta_od = (epsilon_hbo * hbo_um + epsilon_hbr * hbr_um) / 1000.0
        delta_od *= DPF_VALUES.get(wl, 6.0) * separation_mm * 0.1
        out.append(1000.0 * 10.0 ** (-delta_od))
    return out


@pytest.mark.parametrize("pair", [(660, 940), (760, 850), (730, 850), (695, 830)])
def test_hemodynamics_recover_known_changes_for_every_device_pair(pair: tuple[int, int]) -> None:
    """Every supported device's wavelengths round-trip: +1.0 µM HbO, -0.4 µM HbR.

    660, 695, 730 and 830 nm were missing and fell back to guessed coefficients (660 nm
    HbO 1.4 against 0.3196), and optical density used a natural logarithm with decadic
    coefficients.
    """
    result = HemodynamicAnalyzer().calculate_hemodynamics(
        _intensities(pair, 1.0, -0.4), [1000.0, 1000.0], wavelengths=list(pair)
    )
    assert result["hbo"] == pytest.approx(1.0, abs=1e-3)
    assert result["hbr"] == pytest.approx(-0.4, abs=1e-3)


def test_extinction_coefficients_are_prahls() -> None:
    # omlc.org/spectra/hemoglobin (Prahl), cm^-1/M / 1000: the pulse-oximetry pair.
    assert EXTINCTION_COEFFICIENTS["hbo"][660] == 0.3196
    assert EXTINCTION_COEFFICIENTS["hbr"][660] == 3.22656
    assert EXTINCTION_COEFFICIENTS["hbo"][940] == 1.2140
    assert EXTINCTION_COEFFICIENTS["hbr"][940] == 0.69344


def test_hemodynamics_refuse_an_unsupported_wavelength() -> None:
    result = HemodynamicAnalyzer().calculate_hemodynamics(
        [900.0, 900.0], [1000.0, 1000.0], wavelengths=[800, 850]
    )
    assert result["error"] == "unsupported_wavelength"
    assert result["hbo"] == result["hbr"] == 0.0


def test_coe_is_kato_exchange_and_finite_without_a_total_change() -> None:
    """ΔHbO = +0.5, ΔHbR = -0.5 µM: no total change, which the old ratio divided by."""
    result = HemodynamicAnalyzer().calculate_hemodynamics(
        _intensities((760, 850), 0.5, -0.5), [1000.0, 1000.0]
    )
    assert result["hbt"] == pytest.approx(0.0, abs=1e-3)
    assert result["coe"] == pytest.approx((-0.5 - 0.5) / math.sqrt(2.0), abs=1e-3)


def test_signal_quality_excellent() -> None:
    analyzer = HemodynamicAnalyzer()
    # Very low CV: stdev / mean < 0.02
    data = [1000.0, 1001.0, 999.0, 1000.5, 999.5, 1000.2, 999.8, 1000.1]
    quality = analyzer.assess_signal_quality(data, 10.0)
    assert quality == SignalQuality.EXCELLENT


def test_signal_quality_poor_and_unusable() -> None:
    analyzer = HemodynamicAnalyzer()
    # High variance -> poor or unusable
    noisy = [100.0, 200.0, 50.0, 300.0, 10.0, 250.0, 400.0, 5.0]
    quality = analyzer.assess_signal_quality(noisy, 10.0)
    assert quality in (SignalQuality.POOR, SignalQuality.UNUSABLE)

    # Too few samples
    quality_short = analyzer.assess_signal_quality([1.0, 2.0], 10.0)
    assert quality_short == SignalQuality.UNUSABLE


def test_detect_activation_positive() -> None:
    analyzer = HemodynamicAnalyzer()
    result = analyzer.detect_activation(baseline=5.0, current=8.0, threshold_sd=2.0)
    assert result["delta"] == pytest.approx(3.0, abs=1e-3)
    assert result["z_score"] > 0
    assert result["activated"] is True
    assert result["deactivated"] is False


def test_detect_activation_deactivated() -> None:
    analyzer = HemodynamicAnalyzer()
    result = analyzer.detect_activation(baseline=10.0, current=4.0, threshold_sd=2.0)
    assert result["delta"] < 0
    assert result["deactivated"] is True
    assert result["activated"] is False


def test_laterality_index_left_dominant() -> None:
    analyzer = HemodynamicAnalyzer()
    result = analyzer.calculate_laterality_index(left=8.0, right=2.0)
    assert result["laterality_index"] > 0.2
    assert result["dominant"] == "left"


def test_laterality_index_bilateral() -> None:
    analyzer = HemodynamicAnalyzer()
    result = analyzer.calculate_laterality_index(left=5.0, right=5.0)
    assert result["laterality_index"] == pytest.approx(0.0, abs=0.01)
    assert result["dominant"] == "bilateral"


# ---------------------------------------------------------------------------
# NeurofeedbackTrainer
# ---------------------------------------------------------------------------


def test_neurofeedback_start_and_end_training() -> None:
    mgr = NeurofeedbackTrainer()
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
    # Out-of-bounds difficulty clamps both difficulty and threshold_sd consistently.
    low = mgr.start_training(
        "sess01", NeurofeedbackProtocol.FOCUS_TRAINING, "user42", difficulty=-50
    )
    high = mgr.start_training(
        "sess01", NeurofeedbackProtocol.FOCUS_TRAINING, "user42", difficulty=99
    )
    assert low["difficulty"] == 1
    assert low["threshold_sd"] == pytest.approx(1.5 * 0.6)
    assert high["difficulty"] == 6
    assert high["threshold_sd"] == pytest.approx(1.5 * 1.1)

    summary = mgr.end_training(info["id"])
    assert summary["training_id"] == info["id"]
    assert summary["final_score"] == 0.0
    assert summary["samples_collected"] == 0


def test_neurofeedback_process_feedback_builds_baseline() -> None:
    mgr = NeurofeedbackTrainer()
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


def test_neurofeedback_score_increases_on_success() -> None:
    mgr = NeurofeedbackTrainer()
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


@pytest.mark.parametrize(
    "protocol", [NeurofeedbackProtocol.STRESS_REDUCTION, NeurofeedbackProtocol.RELAXATION]
)
def test_decrease_protocols_reward_a_fall(protocol: str) -> None:
    """Stress reduction (HbR down) and relaxation (HbT down) used to reward a rise."""
    mgr = NeurofeedbackTrainer()
    info = mgr.start_training(session_id="sess-d", protocol=protocol, user_id="u", difficulty=1)
    tid, measure = info["id"], info["target_measure"]
    for _ in range(5):
        mgr.process_feedback(tid, {measure: 10.0})
    fall = mgr.process_feedback(tid, {measure: 5.0})
    assert (fall["success"], fall["target_direction"]) == (True, "decrease")
    assert fall["visual"]["size"] > 1.0
    assert fall["audio"]["frequency"] > 440
    rise = mgr.process_feedback(tid, {measure: 30.0})
    assert rise["success"] is False


def test_increase_protocols_report_their_direction() -> None:
    mgr = NeurofeedbackTrainer()
    info = mgr.start_training(
        session_id="s", protocol=NeurofeedbackProtocol.PFC_UPREGULATION, user_id="u"
    )
    assert mgr.process_feedback(info["id"], {"hbo": 1.0})["target_direction"] == "increase"


def test_neurofeedback_end_nonexistent_raises() -> None:
    mgr = NeurofeedbackTrainer()
    with pytest.raises(KeyError):
        mgr.end_training("nonexistent_id")


# ---------------------------------------------------------------------------
# BrainMapper
# ---------------------------------------------------------------------------


def test_brain_mapper_activation_map() -> None:
    mapper = BrainMapper()
    values = {
        BrainRegion.LEFT_PFC: 8.0,
        BrainRegion.RIGHT_PFC: 3.0,
        BrainRegion.ACC: -2.0,
    }
    result = mapper.create_activation_map(cast("dict[str, float]", values))
    assert result["peak_region"] == BrainRegion.LEFT_PFC
    regions = result["regions"]
    assert regions[BrainRegion.LEFT_PFC]["normalized"] == pytest.approx(0.8, abs=1e-6)
    assert regions[BrainRegion.ACC]["normalized"] == pytest.approx(-0.2, abs=1e-6)


def test_brain_mapper_heatmap_resolution() -> None:
    mapper = BrainMapper()
    values = {BrainRegion.LEFT_PFC: 5.0, BrainRegion.RIGHT_PFC: -8.0}
    amap = mapper.create_activation_map(cast("dict[str, float]", values))
    hmap = mapper.create_heatmap(amap, resolution=20)
    assert len(hmap["grid"]) == 20
    assert len(hmap["grid"][0]) == 20
    assert hmap["resolution"] == 20
    # Positive activation and negative deactivation are both preserved in [-1.0, 1.0].
    flat = [cell for row in hmap["grid"] for cell in row]
    assert max(flat) == pytest.approx(0.5)
    assert min(flat) == pytest.approx(-0.8)


# ---------------------------------------------------------------------------
# FNIRSSuite (integration of sub-engines)
# ---------------------------------------------------------------------------


def test_engine_connect_and_disconnect_device() -> None:
    engine = FNIRSSuite()
    info = engine.connect_device(FNIRSDevice.MENDI, user_id="u1")
    assert info["device"] == FNIRSDevice.MENDI
    assert info["user_id"] == "u1"
    device_id = info["id"]

    assert len(engine.list_devices()) == 1
    result = engine.disconnect_device(device_id)
    assert result["disconnected"] is True
    assert len(engine.list_devices()) == 0


def test_engine_disconnect_unknown_raises() -> None:
    engine = FNIRSSuite()
    with pytest.raises(KeyError):
        engine.disconnect_device("no_such_device")


def test_engine_start_stop_get_session() -> None:
    engine = FNIRSSuite()
    sess = engine.start_session(user_id="u2", device=FNIRSDevice.NIRX)
    assert sess["user_id"] == "u2"
    assert sess["device"] == FNIRSDevice.NIRX
    assert sess["ended_at"] is None
    assert len(sess["channels"]) <= 8

    fetched = engine.get_session(sess["id"])
    assert fetched["id"] == sess["id"]

    stopped = engine.stop_session(sess["id"])
    assert stopped["ended_at"] is not None


def test_engine_start_session_with_protocol() -> None:
    engine = FNIRSSuite()
    sess = engine.start_session(
        user_id="u3",
        device=FNIRSDevice.ARTINIS,
        protocol=NeurofeedbackProtocol.WORKING_MEMORY,
    )
    assert sess["protocol"] == NeurofeedbackProtocol.WORKING_MEMORY


def test_engine_list_protocols() -> None:
    engine = FNIRSSuite()
    protos = engine.list_protocols()
    assert len(protos) == 8
    ids = {p["id"] for p in protos}
    assert NeurofeedbackProtocol.FOCUS_TRAINING in ids
    assert NeurofeedbackProtocol.MEDITATION_DEPTH in ids
    # threshold_sd should be excluded from the public listing
    for p in protos:
        assert "threshold_sd" not in p


def test_engine_fuse_modalities_fnirs_only() -> None:
    engine = FNIRSSuite()
    fusion = engine.fuse_modalities(fnirs={"hbo": 5.0, "hbr": -1.0, "hbt": 4.0})
    assert fusion["fnirs_state"]["hbo"] == 5.0
    assert fusion["eeg_state"] is None
    assert fusion["hrv_state"] is None
    assert 0.0 <= fusion["unified_state"]["arousal"] <= 1.0
    assert fusion["confidence"] > 0


def test_engine_fuse_modalities_all_three() -> None:
    engine = FNIRSSuite()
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


def test_engine_properties_return_sub_engines() -> None:
    engine = FNIRSSuite()
    assert isinstance(engine.analyzer, HemodynamicAnalyzer)
    assert isinstance(engine.neurofeedback, NeurofeedbackTrainer)
    assert isinstance(engine.mapper, BrainMapper)


# ---------------------------------------------------------------------------
# Owner confinement — devices, sessions and trainings are per-user biometrics
# ---------------------------------------------------------------------------


def test_engine_disconnect_device_owner_confinement() -> None:
    engine = FNIRSSuite()
    did = engine.connect_device(FNIRSDevice.MENDI, user_id="alice")["id"]
    # A foreign owner is refused, identically to a missing device (no oracle).
    with pytest.raises(KeyError):
        engine.disconnect_device(did, user_id="bob")
    # The device survives the rejected attempt.
    assert len(engine.list_devices()) == 1
    # The owner disconnects it.
    assert engine.disconnect_device(did, user_id="alice")["disconnected"] is True
    assert len(engine.list_devices()) == 0


def test_engine_list_devices_scopes_by_owner() -> None:
    engine = FNIRSSuite()
    engine.connect_device(FNIRSDevice.MENDI, user_id="alice")
    engine.connect_device(FNIRSDevice.NIRX, user_id="bob")
    # Unscoped (in-process caller) sees everything.
    assert len(engine.list_devices()) == 2
    # Scoped to a user returns only that user's devices.
    scoped = engine.list_devices(user_id="alice")
    assert len(scoped) == 1
    assert scoped[0]["user_id"] == "alice"


def test_engine_get_session_owner_confinement() -> None:
    engine = FNIRSSuite()
    sid = engine.start_session(user_id="alice", device=FNIRSDevice.NIRX)["id"]
    # Owner reads own.
    assert engine.get_session(sid, user_id="alice")["id"] == sid
    # Foreign owner and missing id both raise (byte-identical refusal).
    with pytest.raises(KeyError):
        engine.get_session(sid, user_id="bob")
    with pytest.raises(KeyError):
        engine.get_session("no_such_session", user_id="alice")


def test_engine_stop_session_owner_confinement() -> None:
    engine = FNIRSSuite()
    sid = engine.start_session(user_id="alice", device=FNIRSDevice.NIRX)["id"]
    with pytest.raises(KeyError):
        engine.stop_session(sid, user_id="bob")
    # The rejected stop left the session running.
    assert engine.get_session(sid, user_id="alice")["ended_at"] is None
    assert engine.stop_session(sid, user_id="alice")["ended_at"] is not None


def test_engine_list_sessions_scopes_by_owner() -> None:
    engine = FNIRSSuite()
    engine.start_session(user_id="alice", device=FNIRSDevice.NIRX)
    engine.start_session(user_id="bob", device=FNIRSDevice.MENDI)
    # Unscoped returns all, with the private sample buffer stripped.
    everything = engine.list_sessions()
    assert len(everything) == 2
    assert all("_samples" not in s for s in everything)
    # Scoped returns only the owner's sessions.
    alice_sessions = engine.list_sessions(user_id="alice")
    assert len(alice_sessions) == 1
    assert alice_sessions[0]["user_id"] == "alice"


def test_neurofeedback_owner_confinement() -> None:
    mgr = NeurofeedbackTrainer()
    tid = mgr.start_training(
        session_id="s1",
        protocol=NeurofeedbackProtocol.FOCUS_TRAINING,
        user_id="alice",
    )["id"]
    # A foreign owner can neither push feedback into nor end another user's training.
    with pytest.raises(KeyError):
        mgr.process_feedback(tid, {"hbo": 9.9}, user_id="bob")
    with pytest.raises(KeyError):
        mgr.end_training(tid, user_id="bob")
    # The owner drives their own training.
    assert mgr.process_feedback(tid, {"hbo": 1.0}, user_id="alice")["training_id"] == tid
    assert mgr.end_training(tid, user_id="alice")["training_id"] == tid


# ---------------------------------------------------------------------------
# Analyzer / mapper numeric edge cases
# ---------------------------------------------------------------------------


def test_signal_quality_good_acceptable_and_poor_bands() -> None:
    analyzer = HemodynamicAnalyzer()
    # cv in [0.02, 0.05) -> GOOD
    assert analyzer.assess_signal_quality([100.0, 100.0, 100.0, 106.0], 10.0) == SignalQuality.GOOD
    # cv in [0.05, 0.10) -> ACCEPTABLE
    assert (
        analyzer.assess_signal_quality([100.0, 100.0, 100.0, 116.0], 10.0)
        == SignalQuality.ACCEPTABLE
    )
    # cv in [0.10, 0.20) -> POOR
    assert analyzer.assess_signal_quality([100.0, 100.0, 100.0, 130.0], 10.0) == SignalQuality.POOR


def test_signal_quality_non_positive_mean_is_unusable() -> None:
    analyzer = HemodynamicAnalyzer()
    # Enough samples to pass the length gate but a non-positive mean is unusable.
    assert analyzer.assess_signal_quality([0.0, 0.0, 0.0, 0.0], 10.0) == SignalQuality.UNUSABLE


def test_hemodynamics_singular_matrix_when_wavelengths_degenerate() -> None:
    analyzer = HemodynamicAnalyzer()
    # Identical wavelengths make the extinction matrix singular (det == 0).
    result = analyzer.calculate_hemodynamics(
        [900.0, 900.0], [1000.0, 1000.0], wavelengths=[760, 760]
    )
    assert result["error"] == "singular_matrix"
    assert result["hbo"] == 0.0


def test_heatmap_skips_unknown_region_and_out_of_bounds_stamp() -> None:
    mapper = BrainMapper()
    # An unknown region (no coordinates) is skipped without error.
    hmap = mapper.create_heatmap(
        {
            "regions": {
                "unknown_region": {"normalized": 0.5},
                BrainRegion.LEFT_PFC: {"normalized": 0.9},
            }
        },
        resolution=50,
    )
    assert len(hmap["grid"]) == 50
    # A near-edge region on a small grid exercises the out-of-bounds stamp skip.
    edge = mapper.create_heatmap(
        {"regions": {BrainRegion.TEMPORAL_LEFT: {"normalized": 0.8}}}, resolution=10
    )
    assert max(cell for row in edge["grid"] for cell in row) == pytest.approx(0.8)
