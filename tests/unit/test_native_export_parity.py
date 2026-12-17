# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Native Export Parity
"""Freeze the Python-visible API while PyO3 binding ownership is decomposed."""

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

fluctara_engine = pytest.importorskip(
    "fluctara_engine",
    reason="native export parity runs in the compiled-runtime CI job",
)

EXPECTED_EXPORTS = (
    "CoherenceScore",
    "FluctaraConfig",
    "RustAcousticDoseTracker",
    "RustAdaptationRuleEvaluator",
    "RustArcaneSapienceEngine",
    "RustArtifactPipeline",
    "RustBinauralGenerator",
    "RustBiquadFilter",
    "RustBurgArPredictor",
    "RustChaosEngine",
    "RustCoherenceAnalyzer",
    "RustCoherenceScorer",
    "RustCompiledKuramoto",
    "RustCompiledKuramotoV2",
    "RustEEGProcessor",
    "RustEVSScorer",
    "RustFederatedAggregator",
    "RustFrequencyTracker",
    "RustGenerativeEngine",
    "RustHRVAnalyzer",
    "RustHealingKuramoto",
    "RustIsochronicGenerator",
    "RustL16Controller",
    "RustLookaheadTruePeakLimiter",
    "RustMonauralBeatGenerator",
    "RustMultiCarrierMixer",
    "RustNoiseGenerator",
    "RustPGBOEngine",
    "RustPartitionedConvolver",
    "RustPhaseLockLoop",
    "RustPidController",
    "RustProtocolRunner",
    "RustProtocolWeights",
    "RustSECFunctional",
    "RustSSGFEngine",
    "RustSafetyKernel",
    "RustSensorProjector",
    "RustSessionStateMachine",
    "RustShokzBoneConductionRouter",
    "RustSleepCueGate",
    "RustSomaticEngine",
    "RustSpatialAmProcessor",
    "RustSpatialProcessor",
    "RustSspeForecaster",
    "RustStereoPartitionedConvolver",
    "RustStochasticSCPN",
    "RustStreamingKernel",
    "RustStudioNoiseStream",
    "RustStudioTonalStream",
    "RustSymmetricDcBlocker",
    "RustTCBOController",
    "RustTCBOObserver",
    "RustTactileProfileShaper",
    "RustTonnetzHarmonyEngine",
    "RustUPDEStepper",
    "RustVirtualBassProcessor",
    "RustVocalToningTracker",
    "StreamSession",
    "compute_topological_summary",
    "fluctara_engine",
    "py_all_positions",
    "py_analytic_gaussian_sigma",
    "py_analyze_audio_quality",
    "py_analyze_loopback_capture",
    "py_analyze_vocal_toning_frame",
    "py_analyze_voice",
    "py_analyze_voice_with_dispersion",
    "py_ascendant",
    "py_audio_fingerprint",
    "py_biometric_goal_bonus",
    "py_brainwave_bands",
    "py_breath_cycle_phase",
    "py_build_loopback_probe",
    "py_build_loopback_timing_report_json",
    "py_build_procedural_soundscape_asset",
    "py_causal_bounded_probability",
    "py_causal_deterministic_draw",
    "py_causal_wcls_constant_effect",
    "py_cgp_angular_separation",
    "py_cgp_ecliptic_longitude",
    "py_chladni_pattern",
    "py_classify_artifact",
    "py_classify_frequency",
    "py_clip_l1",
    "py_clip_l2",
    "py_compute_aspects",
    "py_compute_hrv_coherence",
    "py_compute_streak",
    "py_contains_suspicious",
    "py_convolve_stereo_loudness_compensated",
    "py_cross_correlate",
    "py_cymatics_model_version",
    "py_detect_cycles",
    "py_detect_iaf",
    "py_detect_trend",
    "py_dose_effect",
    "py_equatorial_to_ecliptic",
    "py_equatorial_to_galactic",
    "py_estimate_half_life",
    "py_ewma",
    "py_f_sf",
    "py_faraday_pattern",
    "py_fingerprint_similarity",
    "py_flower_of_life",
    "py_fuse_weighted",
    "py_generate_golay_pair",
    "py_generate_mls_11",
    "py_generate_soundscape",
    "py_generate_synthetic_room_ir",
    "py_get_tactile_profile_json",
    "py_gradient_update",
    "py_harmonic_triad_carrier",
    "py_heart_brain_coherence",
    "py_hrv_improvement",
    "py_inv_distance_predict",
    "py_iso_vibration_weighting_magnitude",
    "py_julian_day",
    "py_lagged_correlation",
    "py_limit_stereo_true_peak",
    "py_linear_predict",
    "py_linear_slope",
    "py_lissajous_pattern",
    "py_list_protocols",
    "py_list_tactile_profiles_json",
    "py_map_metatron_xr",
    "py_measure_ebu_mode",
    "py_measure_pac",
    "py_metatron_cube",
    "py_mix_environmental_soundscape",
    "py_mix_granular_soundscape",
    "py_neural_efficiency",
    "py_normal_cdf",
    "py_normal_ppf",
    "py_normalise_lufs_dbtp",
    "py_normalised_distance",
    "py_observe_codec_survival",
    "py_observe_probe_interval",
    "py_observe_source_crest",
    "py_pearson_r",
    "py_permutation_entropy",
    "py_phase_locking_value",
    "py_plan_audio_mastering",
    "py_planet_longitude",
    "py_planetary_frequency_hz",
    "py_predict_linear",
    "py_q_update",
    "py_reg_inc_beta",
    "py_render_grains",
    "py_render_sonification",
    "py_resolve_biosignal_backend",
    "py_risk_level",
    "py_risk_score",
    "py_score_effectiveness",
    "py_score_session_record",
    "py_sma",
    "py_solve_bed_carrier_balance",
    "py_std_dev",
    "py_stress_reduction",
    "py_student_t_sf",
    "py_student_t_two_tailed_p",
    "py_symmetric_jacobi_eigen",
    "py_synthetic_eeg_signal",
    "py_thirteen_fold",
    "py_tonnetz_unanchored_comma_drift_cents",
    "py_torus",
    "py_trend_metrics",
    "py_tuning_lattice_cents",
    "py_tuning_lattice_frequency_hz",
    "py_ucb1_select",
    "py_ucb_score",
    "py_velvet_pink_carrier",
    "py_verify_environmental_mix_receipt",
    "py_verify_onnx_model_sha256",
    "py_visual_sync",
    "py_voice_match",
    "py_weighted_effectiveness_mean",
    "py_welch_psd",
)


def test_compiled_extension_preserves_exact_export_inventory() -> None:
    """The post-refactor extension must expose the complete frozen baseline.

    The baseline is exact in both directions: a dropped export is a break, and
    an unlisted new one is an unreviewed public surface. Widening it is part of
    the change that adds the export, not a follow-up — a compiled-runtime
    failure here means the two moved apart.
    """
    observed = tuple(sorted(name for name in dir(fluctara_engine) if not name.startswith("__")))

    assert observed == EXPECTED_EXPORTS


RUST_HEALING_KURAMOTO_METHODS = (
    "compute_phi",
    "phases",
    "set_phases",
    "set_target_weights",
    "step",
)


def test_compiled_healing_kuramoto_surface_and_phase_hydration_validation() -> None:
    """Pin RustHealingKuramoto's public methods and set_phases validation contract."""
    cls = fluctara_engine.RustHealingKuramoto
    observed_methods = tuple(sorted(name for name in dir(cls) if not name.startswith("_")))
    assert observed_methods == RUST_HEALING_KURAMOTO_METHODS

    engine = cls(seed=42)
    baseline = engine.phases()
    assert len(baseline) == 16

    for wrong_len in ([0.1] * 15, [0.1] * 17):
        with pytest.raises(ValueError, match="exactly 16 entries"):
            engine.set_phases(wrong_len)
    for non_finite in (math.nan, math.inf, -math.inf):
        with pytest.raises(ValueError, match="finite radians"):
            engine.set_phases([non_finite] + [0.2] * 15)
    assert engine.phases() == baseline

    target_phases = [0.1 * idx for idx in range(16)]
    engine.set_phases(target_phases)
    assert engine.phases() == pytest.approx(target_phases)


RUST_COMPILED_KURAMOTO_METHODS = (
    "clear_observations",
    "phase_bits",
    "phases",
    "reset",
    "set_observations",
    "set_phases",
    "set_stimulus_drives",
    "snapshot",
    "step",
    "zero_delay_drift_at",
)


def test_compiled_kuramoto_surface_and_bit_determinism() -> None:
    """Pin RustCompiledKuramoto's public methods, caller-safe refusals, and bit determinism."""
    from fluctara.scpn.kuramoto_compiler import KuramotoProtocolCompiler

    cls = fluctara_engine.RustCompiledKuramoto
    observed_methods = tuple(sorted(name for name in dir(cls) if not name.startswith("_")))
    assert observed_methods == RUST_COMPILED_KURAMOTO_METHODS

    with pytest.raises(ValueError, match="not valid schema v1 JSON"):
        cls("{invalid")

    artifact = KuramotoProtocolCompiler.compile(seed=20261119)
    first = cls(artifact.to_json())
    second = cls(artifact.to_json())
    snap_a = first.step(120)
    snap_b = second.step(120)
    assert first.phase_bits() == second.phase_bits()
    assert snap_a["program_sha256"] == artifact.program_sha256
    assert snap_a["r_global"] == snap_b["r_global"]

    with pytest.raises(ValueError, match="n_steps must be between 1 and 100000"):
        first.step(0)
    with pytest.raises(ValueError, match="phases length must match oscillator count"):
        first.set_phases([0.1, 0.2])
    first.reset()
    assert first.step(120)["theta"] == snap_b["theta"]


def test_compiled_frequency_refuses_reciprocal_overflow() -> None:
    """The actual raw export promptly returns NaN for an overflowing reciprocal.

    A child timeout catches regressions even when a native loop holds Python's GIL.
    """
    script = (
        "import math\n"
        "from fluctara_engine import py_planetary_frequency_hz\n"
        "assert math.isnan(py_planetary_frequency_hz(float.fromhex('0x0.0000000000001p-1022')))\n"
        "print('refused')\n"
    )
    completed = subprocess.run(
        [sys.executable, "-B", "-c", script],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    assert completed.stdout.strip() == "refused"
    for period in (
        float.fromhex("0x0.0000000000001p-1022"),
        float.fromhex("0x0.0000308b91419p-1022"),
        0.0,
        -1.0,
        math.inf,
        math.nan,
        1e305,
    ):
        assert math.isnan(fluctara_engine.py_planetary_frequency_hz(period))
    assert fluctara_engine.py_planetary_frequency_hz(365.256).hex() == "0x1.1031b28615e9bp+7"


def test_cosmic_benchmark_exercises_valid_period_extremes(tmp_path: Path) -> None:
    """The real comparison CLI times and verifies both accepted extreme periods.

    Parameters
    ----------
    tmp_path:
        Isolated pytest output directory for the actual JSON benchmark report.
    """
    output = tmp_path / "cosmic.json"
    benchmark = Path(__file__).resolve().parents[2] / "benchmarks/python/bench_cosmic_backends.py"
    subprocess.run(
        [
            sys.executable,
            "-B",
            str(benchmark),
            "--calls",
            "5",
            "--repeats",
            "2",
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    report = json.loads(output.read_text())
    assert len(report["kernels"]) == 7
    for name in ("planetary_frequency_min_period", "planetary_frequency_max_period"):
        row = report["kernels"][name]
        assert row["agree_within_1e-6"]
        assert row["values"]["engine"] == row["values"]["python"]
        assert 100.0 <= row["values"]["engine"] <= 1000.0
        assert row["engine"]["min_ns"] > 0.0
        assert row["python"]["min_ns"] > 0.0
