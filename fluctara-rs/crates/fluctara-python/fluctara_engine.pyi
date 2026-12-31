# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Type stub of the compiled engine, shipped in its wheel (PEP 561)
"""Types of the compiled ``fluctara_engine`` module, for every class and function it exports.

The names, parameters and defaults follow the built module; the types follow the PyO3
signatures in ``fluctara-rs/crates/fluctara-python/src``. A Rust ``Vec<f64>`` parameter
accepts any sequence of floats except a string, so it is typed ``Sequence[float]``. A
long-sample parameter also takes a float64 or float32 NumPy array, which it copies
directly. Long-sample PCM bindings return ``array('d')``. A returned ``Vec`` is a
``list``. PyO3 classes cannot be subclassed, so each is
``@final``. A value the bindings build as a Python ``dict`` is a ``TypedDict`` keyed as its
``set_item`` calls are, with each value typed as recorded across the backend test suite
and checked against the binding source. CI runs ``mypy.stubtest`` against the built
engine, so a signature that drifts fails the build. stubtest reads the stub installed
with the engine, not this file, so run ``maturin develop`` after editing it before running
stubtest locally.
"""

from array import array
from collections.abc import Callable, Mapping, Sequence
from typing import Self, TypedDict, Unpack, final

import numpy as np
import numpy.typing as npt

__all__ = [
    "FluctaraConfig",
    "CoherenceScore",
    "StreamSession",
    "RustSafetyKernel",
    "RustStreamingKernel",
    "RustCoherenceScorer",
    "RustUPDEStepper",
    "RustSECFunctional",
    "RustL16Controller",
    "RustTCBOObserver",
    "RustTCBOController",
    "RustPGBOEngine",
    "RustSSGFEngine",
    "compute_topological_summary",
    "RustCompiledKuramoto",
    "RustCompiledKuramotoV2",
    "RustBinauralGenerator",
    "RustIsochronicGenerator",
    "RustNoiseGenerator",
    "RustSpatialProcessor",
    "RustMultiCarrierMixer",
    "RustChaosEngine",
    "RustGenerativeEngine",
    "RustSomaticEngine",
    "RustMonauralBeatGenerator",
    "RustSpatialAmProcessor",
    "RustVirtualBassProcessor",
    "RustLookaheadTruePeakLimiter",
    "RustSymmetricDcBlocker",
    "RustPartitionedConvolver",
    "RustStereoPartitionedConvolver",
    "py_map_metatron_xr",
    "py_generate_synthetic_room_ir",
    "py_convolve_stereo_loudness_compensated",
    "py_tuning_lattice_cents",
    "py_tuning_lattice_frequency_hz",
    "py_limit_stereo_true_peak",
    "py_list_tactile_profiles_json",
    "py_get_tactile_profile_json",
    "py_iso_vibration_weighting_magnitude",
    "RustTonnetzHarmonyEngine",
    "py_tonnetz_unanchored_comma_drift_cents",
    "RustStudioTonalStream",
    "RustStudioNoiseStream",
    "py_causal_bounded_probability",
    "py_causal_deterministic_draw",
    "py_causal_wcls_constant_effect",
    "RustHRVAnalyzer",
    "RustEEGProcessor",
    "RustBiquadFilter",
    "RustCoherenceAnalyzer",
    "RustPidController",
    "RustSessionStateMachine",
    "RustAdaptationRuleEvaluator",
    "RustSensorProjector",
    "RustSspeForecaster",
    "RustBurgArPredictor",
    "RustSleepCueGate",
    "RustVocalToningTracker",
    "py_verify_onnx_model_sha256",
    "py_resolve_biosignal_backend",
    "RustArtifactPipeline",
    "py_symmetric_jacobi_eigen",
    "py_generate_golay_pair",
    "py_generate_mls_11",
    "py_build_loopback_probe",
    "py_analyze_loopback_capture",
    "py_build_loopback_timing_report_json",
    "py_analyze_vocal_toning_frame",
    "RustProtocolRunner",
    "py_list_protocols",
    "py_brainwave_bands",
    "py_classify_frequency",
    "RustEVSScorer",
    "RustPhaseLockLoop",
    "RustFrequencyTracker",
    "py_compute_hrv_coherence",
    "py_pearson_r",
    "py_reg_inc_beta",
    "py_student_t_two_tailed_p",
    "py_student_t_sf",
    "py_f_sf",
    "py_normal_cdf",
    "py_normal_ppf",
    "py_analytic_gaussian_sigma",
    "py_clip_l1",
    "py_clip_l2",
    "py_linear_slope",
    "py_dose_effect",
    "py_score_effectiveness",
    "py_hrv_improvement",
    "py_stress_reduction",
    "py_neural_efficiency",
    "py_predict_linear",
    "py_gradient_update",
    "py_ucb_score",
    "py_inv_distance_predict",
    "py_q_update",
    "py_ucb1_select",
    "py_normalised_distance",
    "py_trend_metrics",
    "py_contains_suspicious",
    "py_compute_streak",
    "py_voice_match",
    "py_lagged_correlation",
    "py_fuse_weighted",
    "py_analyze_voice",
    "py_analyze_voice_with_dispersion",
    "py_detect_iaf",
    "py_measure_pac",
    "py_permutation_entropy",
    "py_phase_locking_value",
    "py_heart_brain_coherence",
    "py_classify_artifact",
    "py_welch_psd",
    "RustHealingKuramoto",
    "RustFederatedAggregator",
    "RustProtocolWeights",
    "RustStochasticSCPN",
    "RustArcaneSapienceEngine",
    "py_visual_sync",
    "py_thirteen_fold",
    "py_flower_of_life",
    "py_torus",
    "py_metatron_cube",
    "py_generate_soundscape",
    "py_mix_environmental_soundscape",
    "py_mix_granular_soundscape",
    "py_render_grains",
    "py_observe_source_crest",
    "py_solve_bed_carrier_balance",
    "py_observe_probe_interval",
    "py_verify_environmental_mix_receipt",
    "py_build_procedural_soundscape_asset",
    "py_detect_cycles",
    "py_detect_trend",
    "py_cross_correlate",
    "py_planet_longitude",
    "py_all_positions",
    "py_compute_aspects",
    "py_ascendant",
    "py_julian_day",
    "py_equatorial_to_ecliptic",
    "py_equatorial_to_galactic",
    "py_cgp_ecliptic_longitude",
    "py_cgp_angular_separation",
    "py_planetary_frequency_hz",
    "py_estimate_half_life",
    "py_score_session_record",
    "py_biometric_goal_bonus",
    "py_weighted_effectiveness_mean",
    "py_ewma",
    "py_sma",
    "py_risk_score",
    "py_risk_level",
    "py_linear_predict",
    "py_std_dev",
    "py_analyze_audio_quality",
    "py_measure_ebu_mode",
    "py_observe_codec_survival",
    "py_plan_audio_mastering",
    "py_audio_fingerprint",
    "py_fingerprint_similarity",
    "py_synthetic_eeg_signal",
    "py_breath_cycle_phase",
    "py_cymatics_model_version",
    "py_chladni_pattern",
    "py_faraday_pattern",
    "py_lissajous_pattern",
    "RustAcousticDoseTracker",
    "RustTactileProfileShaper",
    "RustShokzBoneConductionRouter",
    "py_velvet_pink_carrier",
    "py_harmonic_triad_carrier",
    "py_normalise_lufs_dbtp",
    "py_render_sonification",
]

class _LoopbackReportOptions(TypedDict, total=False):
    sample_rate_hz: int
    probe_kind: str
    amplitude: float
    repeats: int
    environment_tag: str

class _AcousticDose(TypedDict):
    authority: str
    dose_percent_80dba_8h: float
    elapsed_seconds: float
    estimated_laeq_dba: float | None
    frames_processed: int
    laeq_dbfs: float | None
    lex_8h_dba: float | None
    reference_spl_dba: float
    sample_rate_hz: int
    status: str

class _AdaptationOutcome(TypedDict):
    adjustment: float
    confidence: float
    param_index: int
    rule_name: str

class _ArtifactReport(TypedDict):
    active_mains_hz: float | None
    asr_rejected_components: int
    block_vetoed: bool
    channel_emg_ratio: list[float]
    channel_excess_kurtosis: list[float]
    channel_peak_to_peak: list[float]
    imu_cancelled_rms: float
    micro_veto_channels: list[bool]
    mode: str

class _BaselineReport(TypedDict):
    accepted: bool
    accepted_windows: int
    evaluated_windows: int
    refusal_reason: str | None
    rejected_windows: int

class _BrainwaveBand(TypedDict):
    center_hz: float
    hi_hz: float
    lo_hz: float
    name: str

class _CompensatedConvolution(TypedDict):
    compensation_gain_db: float
    dry_lufs: float
    left: list[float]
    output_lufs: float
    output_true_peak_dbtp: float
    right: list[float]

class _CompiledKuramotoSnapshot(TypedDict):
    active_observations: int
    calibrated: bool
    illustrative: bool
    mean_coupling_k: float
    metastability: float
    model_name: str
    model_version: str
    program_sha256: str
    psi_global: float
    r_cluster: float
    r_global: float
    r_target: float
    recommended_carrier_omegas: list[float]
    step_count: int
    stimulus_phases: list[float]
    t_s: float
    theta: list[float]

class _EEGBandPowers(TypedDict):
    alpha: float
    beta: float
    delta: float
    dominant: str
    gamma: float
    smr: float
    theta: float

class _EVSBandPowers(TypedDict):
    alpha: float
    beta: float
    delta: float
    gamma: float
    smr: float
    theta: float

class _EVSBaseline(TypedDict):
    alpha: float
    beta: float
    delta: float
    gamma: float
    smr: float
    theta: float
    total: float

class _EVSSessionSummary(TypedDict):
    artifact_count: int
    avg_confidence: float
    avg_evs_score: float
    peak_evs_score: float
    time_verified_pct: float
    total_duration_s: float
    total_snapshots: int
    verification_grade: str
    verified_snapshots: int

class _EVSSnapshot(TypedDict):
    band_dominance: float
    band_powers: _EVSBandPowers
    baseline_band_power: float
    confidence: float
    evs_score: float
    is_verified: bool
    peak_alignment: float
    relative_increase: float
    signal_quality: float
    spectral_peak_hz: float
    target_band: str
    target_band_power: float
    target_hz: float
    temporal_consistency: float

class _HRVMetrics(TypedDict):
    coherence_score: float
    dfa_alpha: float
    hf_power: float
    lf_hf_ratio: float
    lf_power: float
    mean_hr_bpm: float
    mean_rr_ms: float
    pnn50: float
    psd_scale: str
    recovery_index: float
    rmssd_ms: float
    rsa_ms: float
    sample_entropy: float
    sdnn_ms: float
    state: str
    stress_index: float

class _HealingKuramotoStep(TypedDict):
    alpha_heal: float
    layer_coherences: list[float]
    phases: list[float]
    phi: float
    theurgic_mode: bool
    vibrana_strength: float

class _KuramotoV2Snapshot(TypedDict):
    amplitudes: list[float]
    effective_mu: list[float]
    effective_omega_rad_s: list[float]
    im: list[float]
    mean_phase_psi: float
    model_name: str
    model_version: str
    nonfinite_reset_counts: list[int]
    order_parameter_r: float
    phases: list[float]
    radius_clamp_counts: list[int]
    re: list[float]
    step_index: int
    target_order_parameter_r: float
    time_s: float

class _L16Step(TypedDict):
    avg_plv: float
    d_theta_scale: float
    gate_open: bool
    h_rec: float
    lambda10: float
    lambda7: float
    lambda8: float
    lr_z_scale: float
    nu_star: float
    refusal: bool
    tau_d_scale: float

class _LoopbackAnalysis(TypedDict):
    jitter_ms: float
    max_round_trip_latency_ms: float
    mean_round_trip_latency_ms: float
    min_pslr_db: float
    per_run_latencies_ms: list[float]
    per_run_pslr_db: list[float]
    probe_kind: str
    refusal_reason: str
    repeats: int
    round_trip_latency_ms: float
    sample_rate_hz: int
    upper_bound_admitted: bool

class _LoopbackProbe(TypedDict):
    amplitude: float
    duration_s: float
    max_search_lag_samples: int
    probe_kind: str
    repeats: int
    run_offsets: list[_LoopbackRunOffset]
    sample_rate_hz: int
    samples: list[float]
    total_capture_samples: int

class _LoopbackRunOffset(TypedDict):
    offset_a: int
    offset_b: int | None

class _LoudnessNormalisation(TypedDict):
    applied_gain_db: float
    ceiling_clamped: bool
    gated: bool
    input_lufs: float
    left: list[float]
    output_lufs: float
    output_true_peak_dbtp: float
    right: list[float]

class _MasteredStereo(TypedDict):
    applied_gain_db: float
    ceiling_clamped: bool
    gated: bool
    input_lufs: float
    left: list[float]
    output_lufs: float
    output_true_peak_dbtp: float
    right: list[float]

class _MetatronNode(TypedDict):
    azimuth: float
    distance: float
    elevation: float
    frequency_hz: float
    id: str

class _PGBOResult(TypedDict):
    h_frob: float
    h_munu: list[float]
    h_trace: float
    u_mu: list[float]
    u_norm: float

class _PersistenceBar(TypedDict):
    birth: float
    death: float
    lifetime: float

class _ProjectedChannel(TypedDict):
    amplitude: float
    channel_id: str
    channel_index: int
    delta_phi_rad: float
    kuramoto_obs: tuple[int, float, float, float, float] | None
    latency_s: float
    measure_id: str
    omega_rad_s: float
    phase_rad: float
    quality: float
    resolved_mode: str
    sigma_tau_s: float
    stream_id: str
    tier: str
    unit_ucum: str

class _ProjectedFrame(TypedDict):
    channels: list[_ProjectedChannel]
    frame_id: str
    kuramoto_updates: list[tuple[int, float, float, float, float]]
    sample_rate_hz: float
    schema: str
    stream_id: str

class _ProtocolSnapshot(TypedDict):
    beat_hz: float
    carrier_hz: float
    phase_elapsed_s: float
    phase_index: int
    phase_remaining_s: float
    session_elapsed_s: float
    volume: float

class _ProtocolSummary(TypedDict):
    category: str
    duration_s: float
    id: str
    name: str
    phases: int

class _ProtocolTarget(TypedDict):
    band: str
    band_hi_hz: float
    band_lo_hz: float
    carrier_hz: float
    exact_hz: float

class _SECEvaluation(TypedDict):
    coherence_score: float
    dv_dt: float
    r_global: float
    v: float
    v_coupling: float
    v_entropy: float
    v_frequency: float
    v_normalised: float

class _SSGFAudioMapping(TypedDict):
    beat_hz: float
    brainwave_band: str
    coherence_boost_factor: float
    entrainment_intensity: float
    fiedler_stability: float
    geometry_density: float
    high_coherence_mode: bool
    l16_gate_open: bool
    l16_refusal: bool
    pgbo_h_frob: float
    pgbo_u_norm: float
    pulse_hz: float
    r_global: float
    spatial_angle_deg: float
    spectral_gap: float
    tcbo_gate_open: bool
    tcbo_p_h1: float

class _SSGFCostWeights(TypedDict):
    apply_l16_weights: bool
    c10: float
    c7: float
    c8: float
    lambda10: float
    lambda7: float
    lambda8: float

class _SSGFStepLog(TypedDict):
    active_c10: float
    active_c7: float
    active_c8: float
    c10_boundary: float
    c7_symbolic: float
    c8_phase: float
    c_micro: float
    eigval_ordered: bool
    fiedler_value: float
    gate_open: bool
    h_rec: float
    l16_lambda10: float
    l16_lambda7: float
    l16_lambda8: float
    pgbo_h_frob: float
    pgbo_u_norm: float
    r_global: float
    refusal: bool
    spectral_gap: float
    step: int
    tcbo_gate_open: bool
    tcbo_p_h1: float
    u_total: float
    u_total_base_weights: float
    w_valid: bool

class _SSPEForecast(TypedDict):
    circular_variance: float
    horizon_s: float
    phase_std_rad: float
    phase_variance_rad2: float
    predicted_amplitude: float
    predicted_phase_rad: float
    resultant_length: float
    state_cov: list[list[float]]
    state_mean: list[float]
    tangential_variance: float

class _SomaticNode(TypedDict):
    id: str
    index: int
    intensity: float
    label: str

class _TonnetzSnapshot(TypedDict):
    anchor_hz: float
    five_limit_ratios: list[float]
    last_transform: str | None
    mode: str
    pitch_classes: bytes
    rendered_frames: int
    root_pc: int
    tonic_drift_cents: float
    transition_count: int
    voice_freqs_hz: list[float]

class _TopologicalSummary(TypedDict):
    budget_ms: float
    cloud_source: str
    elapsed_ms: float
    evidence_tier: str
    h0_bars: list[_PersistenceBar]
    h0_count: int
    h0_total_lifetime: float
    h1_bars: list[_PersistenceBar]
    h1_count: int | None
    h1_max_lifetime: float | None
    h1_total_lifetime: float | None
    loop_dominance: float | None
    normalised_entropy_total: float | None
    original_point_count: int
    persistent_entropy_h0: float
    persistent_entropy_h1: float | None
    persistent_entropy_total: float | None
    phi_e: float | None
    point_count: int
    research_status: str
    subsampled: bool
    truncated_by_budget: bool
    within_budget: bool

class _UPDEState(TypedDict):
    r_global: float
    step_count: int
    t: float
    theta: list[float]

class _VisualSync(TypedDict):
    clamped: bool
    field_strength: float
    particle_density: float
    pulse_rate: float
    rotation_speed: float
    visual_frequency: float

class _SleepGateSnapshot(TypedDict):
    alpha_fast_ratio: float
    arousal_veto_count: int
    cooldown_remaining_s: float
    cues_admitted: bool
    delta_total_ratio: float
    high_beta_fast_ratio: float
    slow_wave_rms_uv: float
    stage: str
    stage_code: int
    sustained_n2_n3_s: float
    veto_reason: str
    veto_reason_code: int

class _CoherenceScoreDict(TypedDict):
    approved: bool
    h_factual: float
    h_logical: float
    score: float

class _ShrinkagePair(TypedDict):
    dst_key: str
    mean_phase_diff_rad: float
    plv: float
    sample_count: int
    src_key: str
    wpli: float

@final
class CoherenceScore:
    def to_dict(self) -> _CoherenceScoreDict: ...
    @property
    def approved(self) -> bool: ...
    @property
    def score(self) -> float: ...
    @property
    def h_logical(self) -> float: ...
    @property
    def h_factual(self) -> float: ...

@final
class FluctaraConfig:
    def __new__(
        cls,
        coherence_threshold: float = 0.6,
        hard_limit: float = 0.5,
        w_logic: float = 0.6,
        w_fact: float = 0.4,
        window_size: int = 10,
        window_threshold: float = 0.55,
        trend_window: int = 5,
        trend_threshold: float = 0.15,
        history_window: int = 5,
        deadline_ms: int = 50,
        logit_entropy_limit: float = 1.2,
    ) -> Self: ...
    @staticmethod
    def from_json(json: str) -> FluctaraConfig: ...

@final
class RustAcousticDoseTracker:
    def __new__(cls, sample_rate_hz: int = 48000, reference_spl_dba: float = 94.0) -> Self: ...
    def ingest_stereo(self, left: Sequence[float], right: Sequence[float]) -> _AcousticDose: ...
    def snapshot(self) -> _AcousticDose: ...
    def reset(self) -> None: ...

@final
class RustAdaptationRuleEvaluator:
    def __new__(cls) -> Self: ...
    def evaluate(self, metrics: Sequence[float], time_s: float) -> list[_AdaptationOutcome]: ...
    def rule_count(self) -> int: ...

@final
class RustArcaneSapienceEngine:
    def __new__(cls, model_path: str, expected_sha256: str = "") -> Self: ...
    @property
    def is_loaded(self) -> bool: ...
    def generate_response(
        self, system_prompt: str, user_message: str, biometric_context: str
    ) -> str: ...

@final
class RustArtifactPipeline:
    def __new__(
        cls,
        sample_rate_hz: float,
        n_channels: int,
        imu_axes: int = 0,
        imu_mode: str = "rls",
        mains_mode: str = "auto",
        options: Mapping[str, int | float] | None = None,
    ) -> Self: ...
    def active_mode(self) -> str: ...
    def is_asr_calibrated(self) -> bool: ...
    def active_mains_hz(self) -> float | None: ...
    def imu_rls_trace(self) -> float: ...
    def asr_calibration_mad_floor_hit(self) -> bool: ...
    @property
    def sample_rate(self) -> float: ...
    def n_channels(self) -> int: ...
    def imu_axes(self) -> int: ...
    def sibling(self, sample_rate_hz: float) -> RustArtifactPipeline: ...
    def calibrate_asr(self, baseline_channels: Sequence[Sequence[float]]) -> None: ...
    def process_block(
        self,
        eeg_channels: Sequence[Sequence[float]],
        imu_channels: Sequence[Sequence[float]] | None = None,
    ) -> tuple[list[list[float]], _ArtifactReport]: ...
    def reset(self) -> None: ...

@final
class RustBinauralGenerator:
    def __new__(cls, sample_rate: int = 44100) -> Self: ...
    def generate(
        self,
        carrier_hz: float,
        beat_hz: float,
        amplitude: float,
        phase_offset: float,
        num_samples: int,
    ) -> tuple[array[float], array[float]]: ...
    def generate_chaos_modulated(
        self,
        carrier_hz: float,
        beat_hz: float,
        amplitude: float,
        phase_offset: float,
        chaos_engine: RustChaosEngine,
        chaos_intensity: float,
        num_samples: int,
    ) -> tuple[list[float], list[float]]: ...
    def generate_chaos_modulated_from(
        self,
        carrier_hz: float,
        beat_hz: float,
        amplitude: float,
        phase_offset: float,
        chaos_engine: RustChaosEngine,
        chaos_intensity: float,
        start: int,
        num_samples: int,
    ) -> tuple[list[float], list[float]]: ...
    @property
    def sample_rate(self) -> int: ...

@final
class RustBiquadFilter:
    def __new__(
        cls, filter_type: str, sample_rate: float, freq: float, q: float = 0.707
    ) -> Self: ...
    def filter(self, input: Sequence[float]) -> list[float]: ...
    def process_sample(self, sample: float) -> float: ...
    def reset(self) -> None: ...

@final
class RustBurgArPredictor:
    def __new__(cls, order: int, window: int) -> Self: ...
    def push_sample(self, sample: float) -> None: ...
    def push_batch(self, samples: Sequence[float]) -> None: ...
    def fit(self) -> float: ...
    def forecast(self, steps: int) -> list[float]: ...
    def forecast_phase_rad(
        self, sample_rate_hz: float, center_hz: float, horizon_s: float
    ) -> float: ...
    def coefficients(self) -> list[float]: ...
    def reflection_coefficients(self) -> list[float]: ...
    def prediction_error_variance(self) -> float: ...
    def buffered_len(self) -> int: ...
    def is_fitted(self) -> bool: ...
    def reset(self) -> None: ...

@final
class RustChaosEngine:
    def __new__(cls, attractor_type: str = "lorenz", dt: float = 0.01) -> Self: ...
    @staticmethod
    def default_initial_state(attractor_type: str) -> tuple[float, float, float]: ...
    @staticmethod
    def max_stable_dt(attractor_type: str) -> float: ...
    def has_diverged(self) -> bool: ...
    def set_state(self, x: float, y: float, z: float) -> None: ...
    def step(self) -> tuple[float, float, float]: ...
    def generate_modulation(self, n: int) -> list[float]: ...
    def raw_modulation(self, n: int) -> list[float]: ...

@final
class RustCoherenceAnalyzer:
    def __new__(cls) -> Self: ...
    @staticmethod
    def coherence_index(hrv: Sequence[float], eeg: Sequence[float]) -> float: ...
    @staticmethod
    def phi_approximation(channels: Sequence[Sequence[float]]) -> float: ...
    @staticmethod
    def pearson_correlation(x: Sequence[float], y: Sequence[float]) -> float: ...

@final
class RustCoherenceScorer:
    def __new__(
        cls,
        config: FluctaraConfig | None = None,
        nli_callback: Callable[[str, str], float] | None = None,
        knowledge_callback: Callable[[str], str | None] | None = None,
    ) -> Self: ...
    def review(self, prompt: str, action: str) -> tuple[bool, CoherenceScore]: ...
    def compute_divergence(self, prompt: str, action: str) -> float: ...
    def calculate_logical_divergence(self, prompt: str, text_output: str) -> float: ...
    def calculate_factual_divergence(self, prompt: str, text_output: str) -> float: ...
    @property
    def history_len(self) -> int: ...

@final
class RustCompiledKuramoto:
    def __new__(cls, program_json: str) -> Self: ...
    def step(self, n_steps: int = 1) -> _CompiledKuramotoSnapshot: ...
    def snapshot(self) -> _CompiledKuramotoSnapshot: ...
    def phases(self) -> list[float]: ...
    def phase_bits(self) -> list[int]: ...
    def set_phases(self, phases: Sequence[float]) -> None: ...
    def set_stimulus_drives(self, drives: Sequence[float]) -> None: ...
    def set_observations(
        self, observations: Sequence[tuple[int, float, float, float, float]]
    ) -> None: ...
    def clear_observations(self) -> None: ...
    def zero_delay_drift_at(self, theta: Sequence[float]) -> list[float]: ...
    def reset(self) -> None: ...

@final
class RustCompiledKuramotoV2:
    def __new__(cls, program_json: str) -> Self: ...
    def step(self, n_steps: int = 1) -> _KuramotoV2Snapshot: ...
    def snapshot(self) -> _KuramotoV2Snapshot: ...
    def state_bits(self) -> tuple[list[int], list[int]]: ...
    def delayed_state(self, node: int, delay_s: float, ring: str) -> tuple[float, float]: ...
    def node_count(self) -> int: ...
    def fast_ring_capacity(self) -> int: ...
    def slow_ring_capacity(self) -> int: ...
    def reset(self) -> None: ...

@final
class RustEEGProcessor:
    def __new__(cls, sample_rate: float = 256.0, window_size: int = 256) -> Self: ...
    def band_powers(self, signal: Sequence[float]) -> _EEGBandPowers: ...
    def peak_frequency(self, signal: Sequence[float]) -> float | None: ...
    def has_artifact(self, signal: Sequence[float]) -> bool: ...
    def spectral_entropy(self, signal: Sequence[float]) -> float: ...
    def spectral_slope(self, signal: Sequence[float]) -> float: ...

@final
class RustEVSScorer:
    def __new__(
        cls,
        sample_rate: float = 256.0,
        window_seconds: float = 5.0,
        update_interval_ms: int = 500,
        min_samples_for_score: int = 3,
        artifact_threshold_uv: float = 150.0,
    ) -> Self: ...
    def set_target(self, hz: float) -> None: ...
    def start_baseline(self) -> None: ...
    def add_baseline_sample(self, voltage: float) -> None: ...
    def finalize_baseline(self) -> _EVSBaseline | None: ...
    def last_baseline_report(self) -> _BaselineReport | None: ...
    def add_sample(self, voltage: float) -> _EVSSnapshot | None: ...
    def add_samples(self, voltages: Sequence[float]) -> list[_EVSSnapshot]: ...
    def latest_snapshot(self) -> _EVSSnapshot | None: ...
    def history(self, n: int) -> list[_EVSSnapshot]: ...
    def session_summary(self, duration_s: float) -> _EVSSessionSummary: ...
    def reset(self) -> None: ...
    @property
    def has_baseline(self) -> bool: ...
    @property
    def target_hz(self) -> float | None: ...
    @property
    def snapshot_count(self) -> int: ...
    @property
    def artifact_count(self) -> int: ...

@final
class RustFederatedAggregator:
    def __new__(
        cls,
        epsilon: float = 1.0,
        delta: float = 1e-05,
        clip_norm: float = 1.0,
        mechanism: str = "laplace",
    ) -> Self: ...
    def noise_scale(self, n: int) -> float | None: ...
    def aggregate(self, updates: Sequence[RustProtocolWeights]) -> RustProtocolWeights | None: ...

@final
class RustFrequencyTracker:
    def __new__(cls, window: int = 20) -> Self: ...
    def add(self, phase: float, timestamp: float) -> None: ...
    def estimate(self) -> float | None: ...
    def clear(self) -> None: ...
    @property
    def len(self) -> int: ...

@final
class RustGenerativeEngine:
    def __new__(
        cls,
        model_path: str,
        latent_dim: int = 128,
        sample_rate: int = 44100,
        expected_sha256: str = "",
    ) -> Self: ...
    def generate(self, latent: Sequence[float]) -> array[float]: ...
    def create_latent(self, carrier_hz: float, beat_hz: float, phase: float) -> list[float]: ...

@final
class RustHRVAnalyzer:
    def __new__(cls, capacity: int = 300) -> Self: ...
    def add_rr_interval(self, rr_ms: float) -> None: ...
    def buffer_len(self) -> int: ...
    def analyze(self) -> _HRVMetrics | None: ...

@final
class RustHealingKuramoto:
    def __new__(cls, seed: int = 42) -> Self: ...
    def set_target_weights(self, weights: Sequence[float]) -> None: ...
    def set_phases(self, phases: Sequence[float]) -> None: ...
    def step(self, dt: float, biometric_coherence: float) -> _HealingKuramotoStep: ...
    def compute_phi(self) -> float: ...
    def phases(self) -> list[float]: ...

@final
class RustIsochronicGenerator:
    def __new__(cls, sample_rate: int = 44100) -> Self: ...
    def generate(
        self,
        carrier_hz: float,
        pulse_hz: float,
        amplitude: float,
        duty_cycle: float,
        edge_samples: int,
        num_samples: int,
    ) -> array[float]: ...
    def generate_chaos_modulated(
        self,
        carrier_hz: float,
        pulse_hz: float,
        amplitude: float,
        duty_cycle: float,
        edge_samples: int,
        chaos_engine: RustChaosEngine,
        chaos_intensity: float,
        num_samples: int,
    ) -> list[float]: ...
    def generate_chaos_modulated_from(
        self,
        carrier_hz: float,
        pulse_hz: float,
        amplitude: float,
        duty_cycle: float,
        edge_samples: int,
        chaos_engine: RustChaosEngine,
        chaos_intensity: float,
        start: int,
        num_samples: int,
    ) -> list[float]: ...
    @property
    def sample_rate(self) -> int: ...

@final
class RustL16Controller:
    def __new__(
        cls,
        n: int = 16,
        plv_threshold: float = 0.6,
        plv_window: int = 10,
        h_rec_window: int = 5,
        refusal_lr_factor: float = 0.5,
        refusal_d_factor: float = 0.5,
        refusal_tau_factor: float = 1.5,
    ) -> Self: ...
    def step(
        self,
        theta: Sequence[float],
        r_global: float,
        plv: float,
        c7: float,
        c8: float,
        c10: float,
        p_h1: float,
        h_frob: float,
        dt: float,
    ) -> _L16Step: ...
    def plv_gate_open(self) -> bool: ...

@final
class RustLookaheadTruePeakLimiter:
    def __new__(
        cls,
        sample_rate_hz: int = 48000,
        ceiling_dbtp: float = ...,
        lookahead_ms: float = ...,
        release_ms: float = ...,
    ) -> Self: ...
    def reset(self) -> None: ...
    def process_stereo(
        self, left: Sequence[float], right: Sequence[float]
    ) -> tuple[list[float], list[float]]: ...
    @property
    def latency_frames(self) -> int: ...
    @property
    def oversampling_factor(self) -> int: ...
    @property
    def current_gain(self) -> float: ...

@final
class RustMonauralBeatGenerator:
    def __new__(
        cls,
        sample_rate_hz: int = 48000,
        carrier_hz: float = 220.0,
        beat_hz: float = 10.0,
        amplitude: float = 0.8,
    ) -> Self: ...
    def set_params(self, carrier_hz: float, beat_hz: float, amplitude: float) -> None: ...
    def reset(self) -> None: ...
    def generate_stereo(self, num_frames: int) -> tuple[list[float], list[float]]: ...
    @property
    def sample_rate_hz(self) -> int: ...

@final
class RustMultiCarrierMixer:
    def __new__(
        cls,
        carriers: Sequence[Mapping[str, int | float | str]],
        sample_rate: int = 44100,
        master_amplitude: float = 0.85,
        ramp_seconds: float = 2.0,
        normalisation_mode: str = "rms",
    ) -> Self: ...
    def generate_multichannel(self, num_samples: int) -> dict[str, list[float]]: ...
    def generate(self, num_samples: int) -> tuple[list[float], list[float]]: ...
    def generate_range(
        self, frames: int, start: int, num_samples: int
    ) -> tuple[list[float], list[float]]: ...

@final
class RustNoiseGenerator:
    def __new__(cls, seed: int = 42, sample_rate: int = 44100) -> Self: ...
    def sample_rate(self) -> int: ...
    def generate(self, color: str, amplitude: float, num_samples: int) -> array[float]: ...
    def reset(self) -> None: ...

@final
class RustPGBOEngine:
    def __new__(
        cls,
        n: int = 16,
        alpha: float = 0.5,
        kappa: float = 0.3,
        u_cap: float = 10.0,
        traceless: bool = False,
    ) -> Self: ...
    def compute(self, theta: Sequence[float], dt: float) -> _PGBOResult: ...
    def set_boundary_potential(self, a_mu: Sequence[float]) -> None: ...
    def reset(self) -> None: ...
    @property
    def u_norm(self) -> float: ...
    @property
    def h_frob(self) -> float: ...

@final
class RustPartitionedConvolver:
    def __new__(cls, ir: Sequence[float], sample_rate_hz: int = 48000) -> Self: ...
    def reset(self) -> None: ...
    def process(self, input: Sequence[float]) -> list[float]: ...
    @property
    def estimated_memory_bytes(self) -> int: ...
    @property
    def ir_len(self) -> int: ...
    @property
    def num_partitions(self) -> int: ...

@final
class RustPhaseLockLoop:
    def __new__(cls, kp: float = 0.3, ki: float = 0.05, bandwidth: float = 1.0) -> Self: ...
    def update(self, target_phase: float, actual_phase: float, dt: float) -> float: ...
    def reset(self) -> None: ...
    @property
    def integral(self) -> float: ...

@final
class RustPidController:
    def __new__(
        cls, kp: float, ki: float, kd: float, output_min: float = ..., output_max: float = 100.0
    ) -> Self: ...
    def update(self, error: float, dt: float) -> float: ...
    def reset(self) -> None: ...

@final
class RustProtocolRunner:
    def __new__(cls, protocol_id: str) -> Self: ...
    def start(self) -> None: ...
    def pause(self) -> None: ...
    def resume(self) -> None: ...
    def stop(self) -> None: ...
    def tick(self, dt_s: float) -> None: ...
    def current_phase_name(self) -> str | None: ...
    def current_target(self) -> _ProtocolTarget | None: ...
    def snapshot(self) -> _ProtocolSnapshot | None: ...
    @property
    def duration_s(self) -> float: ...
    @property
    def state(self) -> str: ...
    @property
    def progress(self) -> float: ...
    @property
    def protocol_id(self) -> str: ...
    @property
    def name(self) -> str: ...
    @property
    def category(self) -> str: ...
    @property
    def phases(self) -> int: ...

@final
class RustProtocolWeights:
    def __new__(
        cls, protocol_id: str, parameters: Mapping[str, float], evs_score: float
    ) -> Self: ...
    @property
    def parameters(self) -> dict[str, float]: ...
    @property
    def protocol_id(self) -> str: ...
    @property
    def evs_score(self) -> float: ...

@final
class RustSECFunctional:
    def __new__(cls, lambda_omega: float = 0.1, lambda_entropy: float = 0.01) -> Self: ...
    def evaluate(
        self, theta: Sequence[float], theta_prev: Sequence[float] | None = None, dt: float = 0.01
    ) -> _SECEvaluation: ...
    def critical_coupling(self) -> float: ...

@final
class RustSSGFEngine:
    def __new__(
        cls,
        omega: Sequence[float] | None = None,
        k: Sequence[float] | None = None,
        n: int = 16,
        lr_z: float = 0.01,
        n_micro: int = 10,
        noise_amp: float = 0.02,
        pgbo_enabled: bool = True,
        seed: int = 42,
        apply_l16_weights: bool = False,
    ) -> Self: ...
    def run(self, n_outer: int) -> list[_SSGFStepLog]: ...
    def outer_step(self) -> _SSGFStepLog: ...
    def active_cost_weights(self) -> _SSGFCostWeights: ...
    def set_protected_mask(self, mask: Sequence[bool]) -> None: ...
    def audio_mapping(self) -> _SSGFAudioMapping: ...
    def set_tcbo_p_h1(self, p_h1: float) -> None: ...
    def r_global(self) -> float: ...
    def step_count(self) -> int: ...

@final
class RustSafetyKernel:
    def __new__(cls, hard_limit: float = 0.5) -> Self: ...
    def stream_output(
        self, tokens: Sequence[str], coherence_callback: Callable[[str], float]
    ) -> str: ...
    def emergency_stop(self) -> None: ...
    def reactivate(self) -> None: ...
    @property
    def is_active(self) -> bool: ...

@final
class RustSensorProjector:
    def __new__(cls) -> Self: ...
    def configure_channel(
        self,
        stream_id: str,
        channel_index: int,
        mode: str = "auto",
        center_hz: float | None = None,
        transport_latency_s: float = 0.0,
        transport_jitter_s: float = 0.0,
        kuramoto_obs_idx: int | None = None,
    ) -> None: ...
    def ingest_frame_json(self, frame_json: str) -> _ProjectedFrame: ...
    def unplug_stream(self, stream_id: str) -> list[tuple[int, float, float, float, float]]: ...
    def active_stream_count(self) -> int: ...
    def empirical_shrinkage_pairs(self) -> list[_ShrinkagePair]: ...
    def reset(self) -> None: ...

@final
class RustSessionStateMachine:
    def __new__(cls, calibration_s: float = 30.0, cooldown_s: float = 10.0) -> Self: ...
    def tick(self, dt_s: float) -> None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def pause(self) -> None: ...
    def resume(self) -> None: ...
    def begin_adaptation(self) -> None: ...
    def finish_adaptation(self) -> None: ...
    def reset(self) -> None: ...
    @property
    def state(self) -> str: ...

@final
class RustShokzBoneConductionRouter:
    def __new__(
        cls,
        sample_rate_hz: int = 48000,
        bone_delay_ms: float = 0.0,
        bone_trim_db: float = 0.0,
        invert_bone_polarity: bool = False,
    ) -> Self: ...
    def set_safety_scale(self, scale: float) -> None: ...
    def process_four_channel(
        self,
        air_l: Sequence[float],
        air_r: Sequence[float],
        bone_l: Sequence[float],
        bone_r: Sequence[float],
    ) -> tuple[list[float], list[float], list[float], list[float]]: ...
    def reset(self) -> None: ...

@final
class RustSleepCueGate:
    def __new__(
        cls,
        sample_rate_hz: float = 256.0,
        min_sustained_n2_n3_seconds: float = 60.0,
        arousal_cooldown_seconds: float = 30.0,
        min_delta_total_ratio: float = 0.45,
        min_slow_wave_rms_uv: float = 18.0,
        alpha_arousal_ratio_threshold: float = 0.25,
        high_beta_arousal_ratio_threshold: float = 0.18,
    ) -> Self: ...
    @staticmethod
    def from_params(params: Sequence[float]) -> RustSleepCueGate: ...
    def update_sample(self, eeg_uv: float, imu_delta_g: float = 0.0) -> _SleepGateSnapshot: ...
    def update_block(
        self, eeg_uv: Sequence[float], imu_delta_g: Sequence[float] | None = None
    ) -> _SleepGateSnapshot: ...
    def observe_imu_motion(self, imu_delta_g: float) -> _SleepGateSnapshot: ...
    def snapshot(self) -> _SleepGateSnapshot: ...
    def cues_admitted(self) -> bool: ...
    def reset(self) -> None: ...

@final
class RustSomaticEngine:
    def __new__(cls, sample_rate: int = 44100) -> Self: ...
    def generate_pattern(
        self, pattern: str, frequency_hz: float, base_intensity: float, duration_s: float
    ) -> list[float]: ...
    def map_to_nodes(self, frequencies: Sequence[float]) -> list[_SomaticNode]: ...

@final
class RustSpatialAmProcessor:
    def __new__(
        cls,
        sample_rate_hz: int = 48000,
        mod_hz: float = 10.0,
        depth: float = 0.5,
        interaural_phase_offset_rad: float = 0.0,
    ) -> Self: ...
    def set_params(
        self, mod_hz: float, depth: float, interaural_phase_offset_rad: float
    ) -> None: ...
    def reset(self) -> None: ...
    def process_stereo(
        self,
        left: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
        right: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
    ) -> tuple[array[float], array[float]]: ...
    def spatialize_and_modulate(
        self,
        mono: Sequence[float],
        azimuth: float,
        elevation: float,
        distance: float,
        dominant_freq_hz: float,
    ) -> tuple[list[float], list[float]]: ...
    @property
    def sample_rate_hz(self) -> int: ...

@final
class RustSpatialProcessor:
    def __new__(cls, sample_rate: int = 44100) -> Self: ...
    def spatialize(
        self,
        mono: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
        azimuth: float,
        elevation: float,
        distance: float,
        frequency_hz: float,
    ) -> tuple[array[float], array[float]]: ...
    def process(
        self,
        mono: Sequence[float],
        azimuth: float,
        elevation: float,
        distance: float,
        frequency_hz: float,
    ) -> tuple[list[float], list[float]]: ...
    def reset(self) -> None: ...
    def itd(self, azimuth_deg: float) -> float: ...
    def ild(self, azimuth_deg: float, frequency_hz: float) -> tuple[float, float]: ...
    def distance_gain(self, distance: float) -> float: ...

@final
class RustSspeForecaster:
    def __new__(
        cls,
        sample_rate_hz: float,
        center_hz: float,
        damping_a: float = 0.996,
        process_noise_var: float = 0.001,
        observation_noise_var: float = 2.0,
        initial_cov: float = 1.0,
        adaptive_rms: bool = True,
    ) -> Self: ...
    def current_rms_scale(self) -> float: ...
    def update(self, sample: float) -> _SSPEForecast: ...
    def update_batch(self, samples: Sequence[float]) -> _SSPEForecast: ...
    def predict_horizon(self, horizon_s: float) -> _SSPEForecast: ...
    def sample_count(self) -> int: ...
    def omega_rad_s(self) -> float: ...
    def reset(self) -> None: ...

@final
class RustStereoPartitionedConvolver:
    def __new__(
        cls,
        ir_left: Sequence[float],
        ir_right: Sequence[float],
        sample_rate_hz: int = 48000,
        wet_mix: float = 0.5,
    ) -> Self: ...
    def set_wet_mix(self, wet_mix: float) -> None: ...
    def reset(self) -> None: ...
    def process_block_128(
        self, left: Sequence[float], right: Sequence[float]
    ) -> tuple[list[float], list[float]]: ...
    @property
    def estimated_memory_bytes(self) -> int: ...
    @property
    def wet_mix(self) -> float: ...
    @wet_mix.setter
    def wet_mix(self, value: float) -> None: ...

@final
class RustStochasticSCPN:
    def __new__(
        cls, num_oscillators: int, bit_len: int = 1024, dt: float = 0.01, seed: int | None = None
    ) -> Self: ...
    def step(self) -> None: ...
    def set_phases(self, phases: Sequence[float]) -> None: ...
    def set_omegas(self, omegas: Sequence[float]) -> None: ...
    def set_coupling_matrix(self, matrix: Sequence[Sequence[float]]) -> float: ...
    @property
    def last_coupling_scale(self) -> float: ...
    @property
    def phases(self) -> list[float]: ...
    @phases.setter
    def phases(self, value: Sequence[float]) -> None: ...

@final
class RustStreamingKernel:
    def __new__(cls, config: FluctaraConfig | None = None) -> Self: ...
    def stream_tokens(
        self, tokens: Sequence[str], coherence_callback: Callable[[str], float]
    ) -> StreamSession: ...
    def stream_output(
        self, tokens: Sequence[str], coherence_callback: Callable[[str], float]
    ) -> str: ...
    def reactivate(self) -> None: ...
    @property
    def is_active(self) -> bool: ...

@final
class RustStudioNoiseStream:
    def __new__(
        cls, seed: int, color: str, amplitude: float, sample_rate: int | None = None
    ) -> Self: ...
    def sample_rate(self) -> int: ...
    def generate(self, frames: int) -> list[float]: ...
    def ramp_frames(self) -> int: ...
    def set_amplitude(self, amplitude: float) -> None: ...
    def reset(self) -> None: ...

@final
class RustStudioTonalStream:
    def __new__(
        cls,
        sample_rate: int,
        rates: tuple[float, float, float],
        amplitude: float,
        envelope: tuple[bool, float, int],
        initial_phase: tuple[float, float, float],
    ) -> Self: ...
    def generate(self, frames: int) -> tuple[list[float], list[float]]: ...
    def phase(self) -> tuple[float, float, float]: ...
    def ramp_frames(self) -> int: ...
    def set_frequencies_and_amplitude(
        self, left_hz: float, right_hz: float, pulse_hz: float, amplitude: float
    ) -> None: ...
    def reset(self) -> None: ...

@final
class RustSymmetricDcBlocker:
    def __new__(cls, sample_rate_hz: int = 48000, cutoff_hz: float = ...) -> Self: ...
    def reset(self) -> None: ...
    def process_stereo(
        self,
        left: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
        right: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
    ) -> tuple[array[float], array[float]]: ...
    @property
    def cutoff_hz(self) -> float: ...

@final
class RustTCBOController:
    def __new__(
        cls, tau_h1: float = 0.72, kp: float = 0.8, ki: float = 0.2, kappa_max: float = 5.0
    ) -> Self: ...
    def step(self, p_h1: float, current_kappa: float, dt: float) -> float: ...
    def is_gate_open(self, p_h1: float | None = None) -> bool: ...
    def reset(self) -> None: ...

@final
class RustTCBOObserver:
    def __new__(
        cls,
        n: int = 16,
        tau_h1: float = 0.72,
        beta: float = 8.0,
        window_size: int = 50,
        embed_dim: int = 3,
        tau_delay: int = 1,
        subsample_max: int = 100,
    ) -> Self: ...
    def push_and_compute(self, theta: Sequence[float], force: bool) -> float: ...
    def push(self, theta: Sequence[float]) -> None: ...
    def compute(self) -> float: ...
    def topology_summary(
        self, subsample_max: int = ..., budget_ms: float = ...
    ) -> _TopologicalSummary: ...
    def reset(self) -> None: ...
    @property
    def p_h1(self) -> float: ...
    @property
    def is_conscious(self) -> bool: ...
    @property
    def s_h1(self) -> float: ...

@final
class RustTactileProfileShaper:
    def __new__(
        cls,
        profile_id: str,
        sample_rate_hz: int = 48000,
        no_pacemaker_or_implant: bool = False,
        no_acute_thrombosis: bool = False,
        not_pregnant: bool = False,
        intact_contact_skin: bool = False,
    ) -> Self: ...
    def configure_dose(
        self,
        calibration_m_s2_per_fs: float | None = None,
        proxy_eav_a8_fs: float | None = None,
        proxy_elv_a8_fs: float | None = None,
    ) -> None: ...
    def set_user_level(self, level: float) -> None: ...
    def set_safety_scale(self, scale: float) -> None: ...
    def effective_gain_linear(self) -> float: ...
    def process_block(self, input: Sequence[float]) -> list[float]: ...
    def dose_snapshot_json(self) -> str: ...
    def reset(self) -> None: ...

@final
class RustTonnetzHarmonyEngine:
    def __new__(
        cls,
        sample_rate: int = 48000,
        beat_hz: float = 6.0,
        seed: int = 42,
        options: Mapping[str, float | str | None] | None = None,
    ) -> Self: ...
    def snapshot(self) -> _TonnetzSnapshot: ...
    def apply_transform(self, transform: str) -> _TonnetzSnapshot: ...
    def step_procedural(self) -> _TonnetzSnapshot: ...
    def render_stereo(self, frames: int) -> tuple[list[float], list[float]]: ...
    def render_mastered_stereo(
        self, frames: int, target_lufs: float | None = None, ceiling_dbtp: float | None = None
    ) -> _MasteredStereo: ...
    def reset(self) -> None: ...

@final
class RustUPDEStepper:
    def __new__(
        cls, dt: float = 0.01, field_pressure: float = 0.1, noise_amplitude: float = 0.05
    ) -> Self: ...
    @staticmethod
    def create_state(theta: Sequence[float]) -> _UPDEState: ...
    @staticmethod
    def random_state() -> _UPDEState: ...
    def run(self, theta: Sequence[float], n_steps: int) -> _UPDEState: ...

@final
class RustVirtualBassProcessor:
    def __new__(
        cls,
        sample_rate_hz: int = 48000,
        enabled: bool = False,
        crossover_hz: float = ...,
        upper_band_hz: float = ...,
        mix: float = ...,
        high_pass_sub: bool = False,
    ) -> Self: ...
    def set_enabled(self, enabled: bool) -> None: ...
    def reset(self) -> None: ...
    def process_stereo(
        self,
        left: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
        right: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
    ) -> tuple[array[float], array[float]]: ...
    @property
    def enabled(self) -> bool: ...
    @enabled.setter
    def enabled(self, value: bool) -> None: ...

@final
class RustVocalToningTracker:
    def __new__(
        cls, sample_rate_hz: float, target_hz: float = 136.1, lock_tolerance_cents: float = 35.0
    ) -> Self: ...
    def set_target_hz(self, target_hz: float) -> None: ...
    def reset(self) -> None: ...
    def push_samples(self, samples: Sequence[float]) -> bool: ...
    def telemetry(self) -> list[float]: ...

@final
class StreamSession:
    def output(self) -> str: ...
    def token_count(self) -> int: ...
    def avg_coherence(self) -> float: ...
    def min_coherence(self) -> float: ...
    def duration_ms(self) -> float: ...
    @property
    def tokens(self) -> list[str]: ...
    @property
    def coherence_history(self) -> list[float]: ...
    @property
    def halt_index(self) -> int: ...
    @property
    def halt_reason(self) -> str: ...
    @property
    def halted(self) -> bool: ...

def compute_topological_summary(
    cloud: Sequence[Sequence[float]], subsample_max: int = ..., budget_ms: float = ...
) -> _TopologicalSummary: ...
def py_all_positions(jd: float) -> list[tuple[str, float, str, float, float]]: ...
def py_analytic_gaussian_sigma(epsilon: float, delta: float, sensitivity: float) -> float: ...
def py_analyze_audio_quality(
    channels: Sequence[Sequence[float]],
    sample_rate_hz: int,
    boundaries: Sequence[int] = ...,
    config_json: str | None = None,
) -> str: ...
def py_analyze_loopback_capture(
    recorded: Sequence[float],
    sample_rate_hz: int = 48000,
    probe_kind: str = "golay_pair_2048",
    amplitude: float = 0.1,
    repeats: int = 3,
) -> _LoopbackAnalysis: ...
def py_analyze_vocal_toning_frame(
    samples: Sequence[float],
    sample_rate_hz: float,
    target_hz: float = 136.1,
    lock_tolerance_cents: float = 35.0,
) -> list[float]: ...
def py_analyze_voice(
    samples: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
    sample_rate: float = 44100.0,
) -> tuple[float | None, float, float, float]: ...
def py_analyze_voice_with_dispersion(
    samples: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
    sample_rate: float = 44100.0,
) -> tuple[float | None, float, float, float, float]: ...
def py_ascendant(jd: float, longitude: float, latitude: float) -> float: ...
def py_audio_fingerprint(samples: Sequence[float], sample_rate_hz: int) -> str: ...
def py_biometric_goal_bonus(
    stress: float, recovery: float, hrv: float, heart_rate: float, goal: int
) -> float: ...
def py_brainwave_bands() -> list[_BrainwaveBand]: ...
def py_breath_cycle_phase(durations: Sequence[float], elapsed: float) -> tuple[int, float, int]: ...
def py_build_loopback_probe(
    sample_rate_hz: int = 48000,
    probe_kind: str = "golay_pair_2048",
    amplitude: float = 0.1,
    repeats: int = 3,
) -> _LoopbackProbe: ...
def py_build_loopback_timing_report_json(
    recorded: Sequence[float],
    output_device_label: str,
    observed_at_utc: str,
    expires_at_utc: str,
    **options: Unpack[_LoopbackReportOptions],
) -> str: ...
def py_build_procedural_soundscape_asset(request_json: str) -> tuple[list[float], str]: ...
def py_causal_bounded_probability(
    features: Sequence[float],
    coefficients: Sequence[float],
    baseline: float,
    strength: float,
    minimum: float,
    maximum: float,
) -> float: ...
def py_causal_deterministic_draw(
    assignment_seed_sha256: str,
    protocol_sha256: str,
    participant_sha256: str,
    decision_index: int,
    history_sha256: str,
    policy_state_sha256: str,
) -> float: ...
def py_causal_wcls_constant_effect(
    actions: Sequence[bool],
    propensities: Sequence[float],
    outcomes: Sequence[float],
    centring_probability: float,
    hac_lag: int,
) -> tuple[float, float, float, float, float]: ...
def py_cgp_angular_separation(lon1: float, lon2: float) -> float: ...
def py_cgp_ecliptic_longitude(planet: str, jd: float) -> float | None: ...
def py_chladni_pattern(resolution: int, n: int, m: int, frequency: float) -> list[float]: ...
def py_classify_artifact(signal: Sequence[float], sample_rate: float = 256.0) -> str: ...
def py_classify_frequency(hz: float) -> str | None: ...
def py_clip_l1(values: Sequence[float], bound: float) -> list[float]: ...
def py_clip_l2(values: Sequence[float], bound: float) -> list[float]: ...
def py_compute_aspects(jd: float) -> list[tuple[str, str, str, float, float]]: ...
def py_compute_hrv_coherence(
    rr_intervals_ms: Sequence[float],
) -> tuple[float, float, float] | None: ...
def py_compute_streak(timestamps_epoch: Sequence[float]) -> int: ...
def py_contains_suspicious(text: str) -> str | None: ...
def py_convolve_stereo_loudness_compensated(
    left: Sequence[float],
    right: Sequence[float],
    ir_left: Sequence[float],
    ir_right: Sequence[float],
    sample_rate_hz: int = 48000,
    wet_mix: float = 0.5,
) -> _CompensatedConvolution: ...
def py_cross_correlate(
    a: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
    b: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
    max_lag: int = 100,
) -> tuple[float, int]: ...
def py_cymatics_model_version() -> str: ...
def py_detect_cycles(
    data: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
    sample_rate: float,
    min_freq: float = 0.001,
    max_freq: float = 1.0,
) -> list[tuple[float, float, float, float]]: ...
def py_detect_iaf(eeg_data: Sequence[float], sample_rate: float) -> tuple[float, float, bool]: ...
def py_detect_trend(data: Sequence[float]) -> tuple[float, float, int]: ...
def py_dose_effect(
    cumulative_dose: float, e_max: float, ed50: float, decay_rate: float, hours_since_last: float
) -> tuple[float, float, float]: ...
def py_equatorial_to_ecliptic(ra_deg: float, dec_deg: float) -> tuple[float, float]: ...
def py_equatorial_to_galactic(ra_deg: float, dec_deg: float) -> tuple[float, float]: ...
def py_estimate_half_life(
    peak: float, times: Sequence[float], effects: Sequence[float]
) -> float | None: ...
def py_ewma(data: Sequence[float], alpha: float) -> list[float]: ...
def py_f_sf(f: float, d1: float, d2: float) -> float: ...
def py_faraday_pattern(resolution: int, frequency: float, damping: float) -> list[float]: ...
def py_fingerprint_similarity(left: str, right: str) -> float: ...
def py_flower_of_life() -> list[tuple[float, float, float]]: ...
def py_fuse_weighted(
    weighted: Sequence[tuple[float, float]], outlier_z: float = 2.5
) -> tuple[float, float, int, float, int]: ...
def py_generate_golay_pair(length: int = 2048) -> tuple[list[float], list[float]]: ...
def py_generate_mls_11() -> list[float]: ...
def py_generate_soundscape(
    soundscape_type: str,
    sample_rate: int = 44100,
    duration_s: float = 10.0,
    intensity: float = 0.5,
    seed: int = 42,
) -> tuple[list[float], float]: ...
def py_generate_synthetic_room_ir(
    preset: str, sample_rate_hz: int = 48000, duration_s: float = 1.0
) -> tuple[list[float], list[float]]: ...
def py_get_tactile_profile_json(profile_id: str) -> str: ...
def py_gradient_update(
    weights: Sequence[float], features: Sequence[float], error: float, alpha: float
) -> list[float]: ...
def py_harmonic_triad_carrier(
    sample_rate_hz: int,
    num_samples: int,
    tuning: str = "standard_440",
    voicing: str = "major_just",
    beat_hz: float = 7.83,
    root_hz: float | None = None,
    envelope_depth: float = 0.0,
    amplitude: float = 0.45,
) -> tuple[list[float], list[float]]: ...
def py_heart_brain_coherence(
    rr_intervals: Sequence[float], eeg_alpha_power: Sequence[float]
) -> float: ...
def py_hrv_improvement(baseline_rmssd: float, session_rmssd: float) -> float: ...
def py_inv_distance_predict(observations: Sequence[tuple[float, float]]) -> tuple[float, float]: ...
def py_julian_day(
    year: int, month: int, day: int, hour: int, minute: int, second: int
) -> float: ...
def py_iso_vibration_weighting_magnitude(
    weighting: str, sample_rate_hz: int, freq_hz: float
) -> float: ...
def py_lagged_correlation(
    x: Sequence[float], y: Sequence[float], max_lag: int = 7
) -> list[tuple[int, float]]: ...
def py_limit_stereo_true_peak(
    left: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
    right: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
    sample_rate_hz: int = 48000,
    ceiling_dbtp: float = ...,
    lookahead_ms: float = ...,
    release_ms: float = ...,
) -> tuple[array[float], array[float]]: ...
def py_linear_predict(data: Sequence[float], n_ahead: int) -> list[float]: ...
def py_linear_slope(values: Sequence[float]) -> float: ...
def py_lissajous_pattern(
    freq_x: float, freq_y: float, phase: float, n_points: int
) -> list[tuple[float, float]]: ...
def py_list_protocols() -> list[_ProtocolSummary]: ...
def py_list_tactile_profiles_json() -> str: ...
def py_map_metatron_xr(radius: float) -> list[_MetatronNode]: ...
def py_measure_ebu_mode(channels: Sequence[Sequence[float]], sample_rate_hz: int) -> str: ...
def py_measure_pac(
    eeg_data: Sequence[float],
    sample_rate: float = 256.0,
    theta_band: tuple[float, float] = ...,
    gamma_band: tuple[float, float] = ...,
) -> tuple[float, float, float, float, float, float]: ...
def py_metatron_cube() -> list[tuple[float, float]]: ...
def py_mix_environmental_soundscape(
    carrier_channels: Sequence[Sequence[float]], config_json: str
) -> tuple[list[list[float]], list[list[float]], str]: ...
def py_mix_granular_soundscape(
    carrier_channels: Sequence[Sequence[float]],
    config_json: str,
    library_manifest_json: str,
    library_samples: Sequence[float],
    previous_library: tuple[str, Sequence[float]] | None = None,
    ultrasonic_bed_guard: bool = False,
) -> tuple[list[list[float]], list[list[float]], str]: ...
def py_neural_efficiency(evs_score: float, audio_power_rms: float, duration_s: float) -> float: ...
def py_normal_cdf(z: float) -> float: ...
def py_normal_ppf(p: float) -> float: ...
def py_normalise_lufs_dbtp(
    left: Sequence[float],
    right: Sequence[float],
    sample_rate_hz: int = 48000,
    target_lufs: float = ...,
    ceiling_dbtp: float = ...,
) -> _LoudnessNormalisation: ...
def py_normalised_distance(
    params_a: Sequence[float], params_b: Sequence[float], spans: Sequence[float]
) -> float: ...
def py_observe_codec_survival(
    reference: Sequence[Sequence[float]], decoded: Sequence[Sequence[float]]
) -> str: ...
def py_observe_probe_interval(
    probe_json: str,
    carrier_channels: Sequence[Sequence[float]],
    reconstructed_channels: Sequence[Sequence[float]],
    bed_channels: Sequence[Sequence[float]],
    sample_rate_hz: int,
    interval_json: str,
) -> str: ...
def py_observe_source_crest(samples: Sequence[float]) -> str: ...
def py_pearson_r(x: Sequence[float], y: Sequence[float]) -> float: ...
def py_permutation_entropy(signal: Sequence[float], order: int = 3, delay: int = 1) -> float: ...
def py_phase_locking_value(
    eeg_phase: Sequence[float], stimulus_phase: Sequence[float]
) -> float: ...
def py_plan_audio_mastering(
    report_json: str, target_integrated_lufs: float, true_peak_ceiling_dbtp: float
) -> str: ...
def py_planet_longitude(planet: str, jd: float) -> float | None: ...
def py_planetary_frequency_hz(period_days: float) -> float: ...
def py_predict_linear(
    features: Sequence[float], weights: Sequence[float], intercept: float
) -> float: ...
def py_q_update(
    q_val: float, reward: float, max_next_q: float, alpha: float, gamma: float
) -> float: ...
def py_reg_inc_beta(a: float, b: float, x: float) -> float: ...
def py_render_grains(
    samples: Sequence[float] | npt.NDArray[np.float64] | npt.NDArray[np.float32],
    clips: Sequence[tuple[int, int]],
    schedule: tuple[int, int],
    seed: int,
    start_frame: int,
    frame_count: int,
) -> array[float]: ...
def py_render_sonification(request_json: str) -> tuple[list[list[float]], str]: ...
def py_resolve_biosignal_backend(
    model_path: str | None = None, expected_sha256_hex: str | None = None
) -> str: ...
def py_risk_level(score: float) -> str: ...
def py_risk_score(features: Sequence[float], weights: Sequence[float]) -> float: ...
def py_score_effectiveness(metrics: Sequence[float], weights: Sequence[float]) -> float: ...
def py_score_session_record(goal: int, metrics: Sequence[float]) -> float: ...
def py_sma(data: Sequence[float], window: int) -> list[float]: ...
def py_solve_bed_carrier_balance(
    carrier_peak_linear: float,
    carrier_crest_linear: float,
    bed_reference_rms_linear: float,
    bed_crest_db: float,
    requested_ratio_db: float,
    peak_sum_ceiling_linear: float,
    policy: str,
) -> str: ...
def py_std_dev(data: Sequence[float]) -> float: ...
def py_stress_reduction(baseline_stress: float, session_stress: float) -> float: ...
def py_student_t_sf(t: float, df: float) -> float: ...
def py_student_t_two_tailed_p(t: float, df: float) -> float: ...
def py_symmetric_jacobi_eigen(
    matrix: Sequence[float], n: int
) -> tuple[list[float], list[float]]: ...
def py_synthetic_eeg_signal(
    target_hz: float, sample_rate: int = 256, n: int = 256
) -> list[float]: ...
def py_thirteen_fold() -> list[tuple[float, float]]: ...
def py_tonnetz_unanchored_comma_drift_cents(transforms: Sequence[str]) -> float: ...
def py_torus(n_major: int, n_minor: int) -> list[tuple[float, float, float]]: ...
def py_trend_metrics(values: Sequence[float], window: int) -> tuple[float, float]: ...
def py_tuning_lattice_cents(lattice: str) -> list[float]: ...
def py_tuning_lattice_frequency_hz(lattice: str, anchor_hz: float, degree: int) -> float: ...
def py_ucb1_select(arms: Sequence[tuple[float, int]], total: int) -> int: ...
def py_ucb_score(mean: float, exploration: float, variance: float, eps: float = 0.01) -> float: ...
def py_velvet_pink_carrier(
    sample_rate_hz: int,
    num_samples: int,
    alpha: float = 1.0,
    center_hz: float = 220.0,
    q_factor: float = 4.0,
    velvet_density_hz: float = 1800.0,
    velvet_mix: float = 0.35,
    modulation_hz: float = 10.0,
    modulation_depth: float = 0.65,
    interaural_phase_offset_rad: float = 0.0,
    amplitude: float = 0.35,
    seed: int = 1597463007,
) -> tuple[list[float], list[float]]: ...
def py_verify_environmental_mix_receipt(receipt_json: str) -> bool: ...
def py_verify_onnx_model_sha256(path: str, expected_sha256_hex: str) -> str: ...
def py_visual_sync(audio_freq: float, coherence: float) -> _VisualSync: ...
def py_voice_match(text: str, patterns: Sequence[str]) -> tuple[int, list[str]] | None: ...
def py_weighted_effectiveness_mean(scores: Sequence[float], weights: Sequence[float]) -> float: ...
def py_welch_psd(
    signal: Sequence[float], sample_rate: float, segment_len: int = 256, overlap: float = 0.5
) -> tuple[list[float], list[float]]: ...
