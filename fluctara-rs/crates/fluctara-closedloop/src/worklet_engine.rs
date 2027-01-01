// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
// © Code 2020–2027 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Real-Time Sub-5 ms Closed-Loop AudioWorklet Engine

//! Allocation-free real-time closed-loop acoustic actuation engine for `AudioWorkletGlobalScope`.
//!
//! [`ClosedLoopAudioEngine`] unifies:
//!
//! 1. [`SensorProjector`](fluctara_signal::SensorProjector) zero-allocation real-time slots
//!    (`0..8`) for causal Costas PLL and inter-beat-interval (`IBI`/`RR`) phase, amplitude,
//!    quality, and $\Delta\phi_k$ extraction,
//! 2. [`CompiledKuramotoV1`] conduction-delayed
//!    Kuramoto-Sakaguchi-PRC co-evolution with forward-latency sensor observations ($H_{ik}$),
//! 3. [`StudioTonalCore`](fluctara_dsp_core::StudioTonalCore) and
//!    [`StudioNoiseCore`](fluctara_dsp_core::StudioNoiseCore) zero-allocation `#![no_std]` stereo PCM
//!    synthesis,
//! 4. [`ClosedLoopTrustGate`] (`Admit`, `Hold`, latched `Off`) mirroring backend
//!    `ControlTrustGate` semantics, and
//! 5. [`AudioRouteLatencyProfile`] automatic refusal of high-latency (`> 40 ms`) or uncalibrated
//!    Bluetooth `A2DP` routes for Tier-1 millisecond phase-locked cortical modes.
//!
//! ### Implemented Closed-Loop Actuation Modes
//!
//! - **Slow-Wave Sleep Up-State Phase-Locked Acoustic Stimulation ([`ClosedLoopActuationMode::SwsPlas`]):**
//!   `50 ms` pink-noise bursts with `5 ms` raised-cosine onset/offset edges phase-locked to the
//!   forward-predicted `0.5–2.0 Hz` slow-oscillation up-state under a two-pulse train + `0.80 s`
//!   inter-pulse refractory guard and two-cycle pause (Ngo et al., *Neuron* 78(3):545–553, 2013).
//!   Every burst passes a [`SleepCueGate`]: the one the host configured, or the default gate
//!   (`60 s` of sustained N2/N3, `30 s` arousal veto) that the engine attaches by itself.
//! - **EEG-Locked Theta-Gamma Phase-Amplitude Coupling ([`ClosedLoopActuationMode::ThetaGammaPac`]):**
//!   `40 Hz` dichotic binaural/isochronic gamma carrier modulated by a smooth raised-cosine
//!   $\cos^4((\hat{\theta}_{\text{ear}} - \phi_{\text{PAC}})/2)$ envelope locked to live `4–8 Hz`
//!   theta phase (Tort et al., *J. Neurophysiol.* 104(2):1195–1210, 2010; Lisman & Jensen,
//!   *Neuron* 77(6):1002–1016, 2013).
//! - **`0.1 Hz` Respiratory Sinus Arrhythmia Baroreflex Coupling ([`ClosedLoopActuationMode::RsaBaroreflex`]):**
//!   Cardiorespiratory `IBI` / respiration phase-locked `0.1 Hz` harmonic carrier pacing and
//!   breath-shaped pink-noise bed (Lehrer, Vaschillo & Vaschillo, *Appl. Psychophysiol. Biofeedback*
//!   25(3):177–191, 2000).
//!
//! ### Scope Boundary
//!
//! Synthesised audio buffers, trust states, and phase readouts are deterministic DSP and
//! control-system outputs. They do not establish clinical sleep staging, neurological diagnosis,
//! or therapeutic efficacy.

#![deny(missing_docs)]

use crate::sleep_gate::{SleepCueGate, SleepCueGateConfig, SleepCueGateSnapshot};
use core::f64::consts::{PI, TAU};
use fluctara_dsp_core::{
    MAX_STUDIO_BLOCK_FRAMES, NoiseColor, StudioNoiseCore as StudioNoiseStream, StudioTonalConfig,
    StudioTonalCore as StudioTonalStream, studio_parameter_ramp_frames,
};
use fluctara_physics::{CompiledKuramotoV1, OscillatorRole, RuntimeSensorObservation};
use fluctara_signal::{
    ChannelProjectionConfig, MAX_REALTIME_SLOTS, PhaseEstimatorMode, PhaseForecasterError,
    RealtimeChannelProjection, RealtimeQualityFlag, RealtimeSensorBank, SensorProjectorError,
    SensorRoutingTier, SspeConfig, SspePhaseForecast, SspePhaseForecaster,
};

mod default_program;
mod rr_baseline;
mod sws_plas;
mod trust_gate;

use default_program::default_worklet_kuramoto_program;
use rr_baseline::RrBaselineTracker;
pub use rr_baseline::{
    RR_ARTEFACT_MAX_RELATIVE_DEVIATION, RR_BASELINE_WARMUP_BEATS, RR_BASELINE_WINDOW_BEATS,
};
use sws_plas::SwsPlasState;
pub use sws_plas::{SWS_PLAS_BURST_SECONDS, SWS_PLAS_EDGE_SECONDS};
pub use trust_gate::{ClosedLoopTrustGate, TrustAdmissionCode};

/// Maximum frames rendered in a single real-time worklet quantum call (`<= 4096`).
pub const MAX_WORKLET_QUANTUM_FRAMES: usize = 4_096;

/// Maximum samples staged in one real-time ring-buffer ingestion call.
pub const MAX_STAGED_SENSOR_SAMPLES: usize = 1_024;

/// Maximum total sensor-to-ear latency in milliseconds admitted for Tier-1 cortical phase-locking.
pub const TIER1_MAX_TOTAL_LATENCY_MS: f64 = 40.0;

/// Raised-cosine / linear de-click envelope ramp duration in seconds (`12 ms`).
pub const GATE_SLEW_SECONDS: f64 = 0.012;

/// Longest pause between two slot `0` packets that the sleep gate takes for one recording.
///
/// The default staleness limit of [`ClosedLoopTrustGate`].
const SLEEP_GATE_MAX_GAP_MS: f64 = 2_000.0;

/// Number of `f64` elements in the exported worklet telemetry slice.
pub const CLOSEDLOOP_TELEMETRY_LEN: usize = 16;

#[inline]
fn wrap_tau(angle: f64) -> f64 {
    let rem = libm::fmod(angle, TAU);
    if rem < 0.0 {
        let shifted = rem + TAU;
        if shifted >= TAU { 0.0 } else { shifted }
    } else {
        rem
    }
}

#[inline]
fn wrap_signed_pi(angle: f64) -> f64 {
    let w = wrap_tau(angle + PI);
    w - PI
}

/// Closed-loop acoustic actuation paradigm executed inside the worklet.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u32)]
pub enum ClosedLoopActuationMode {
    /// Slow-Wave Sleep Up-State Phase-Locked Acoustic Stimulation (`0.5–2.0 Hz` SO -> `50 ms` pink burst).
    SwsPlas = 0,
    /// EEG-locked Theta-Gamma Phase-Amplitude Coupling (`4–8 Hz` theta phase -> `40 Hz` gamma envelope).
    ThetaGammaPac = 1,
    /// `0.1 Hz` Respiratory Sinus Arrhythmia cardiorespiratory baroreflex pacing.
    RsaBaroreflex = 2,
}

impl ClosedLoopActuationMode {
    /// Convert a numeric wire discriminator (`0..=2`) into [`Self`].
    #[must_use]
    pub const fn from_code(code: u32) -> Option<Self> {
        match code {
            0 => Some(Self::SwsPlas),
            1 => Some(Self::ThetaGammaPac),
            2 => Some(Self::RsaBaroreflex),
            _ => None,
        }
    }

    /// Return whether this mode requires sub-cycle Tier-1 latency (`<= 40 ms`, non-A2DP).
    #[must_use]
    pub const fn requires_tier1_latency(self) -> bool {
        matches!(self, Self::SwsPlas | Self::ThetaGammaPac)
    }

    /// Return the default real-time sensor slot index (`0..3`) read by this mode.
    #[must_use]
    pub const fn primary_slot(self) -> usize {
        match self {
            Self::SwsPlas => 0,
            Self::ThetaGammaPac => 1,
            Self::RsaBaroreflex => 2,
        }
    }

    /// Return the Kuramoto [`OscillatorRole`] required to phase-couple this mode, if any.
    #[must_use]
    pub const fn required_oscillator_role(self) -> Option<OscillatorRole> {
        match self {
            Self::SwsPlas => None,
            Self::ThetaGammaPac => Some(OscillatorRole::Theta),
            Self::RsaBaroreflex => Some(OscillatorRole::Respiratory),
        }
    }
}

/// Reason why the audio output route or sensor tier refused sub-cycle actuation.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u32)]
pub enum RouteRefusalCode {
    /// Route and sensor tier satisfy the active mode's timing requirements.
    None = 0,
    /// Bluetooth `A2DP` sink refused for Tier-1 cortical phase-locked stimulation.
    BluetoothA2dpRefused = 1,
    /// Combined sensor + audio output latency exceeds [`TIER1_MAX_TOTAL_LATENCY_MS`] (`40 ms`).
    TotalLatencyExceeded40Ms = 2,
    /// Sensor phase uncertainty $\Delta\phi_k > \pi/6$ (`Tier2MacroControl` / `Inactive`) cannot phase-lock Tier-1 modes.
    Tier2InsufficientForSubCycle = 3,
    /// Audio output latency was not measured by the host and no calibrated `< 40 ms` loopback receipt was supplied.
    RouteLatencyUnmeasured = 4,
    /// Loaded oscillator network does not declare the rhythm node role required by the active mode.
    MissingOscillatorRole = 5,
    /// Unified causal N2/N3 sleep authenticity and micro-arousal veto gate refused stimulation.
    SleepGateVetoed = 6,
}

/// Configuration parameters for one preallocated real-time sensor slot (`0..8`).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SensorSlotConfig {
    /// Causal estimator mode (`CausalQuadraturePll` or `IntervalBeatToPhase`).
    pub mode: PhaseEstimatorMode,
    /// Nominal centre frequency in hertz (`(0, 2000]`).
    pub center_hz: f64,
    /// Estimated sensor-to-worklet transport latency in seconds (`[0, 10]`).
    pub transport_latency_s: f64,
    /// Estimated transport timing jitter in seconds (`[0, 10]`).
    pub transport_jitter_s: f64,
    /// Optional `CompiledKuramotoV1` observation channel slot (`0..64`).
    pub kuramoto_obs_idx: Option<usize>,
    /// True when IBI samples are supplied in seconds rather than milliseconds.
    pub unit_is_seconds: bool,
}

/// Observed browser/hardware audio output latency and wireless transport classification.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct AudioRouteLatencyProfile {
    /// Sum of `AudioContext.baseLatency`, `AudioContext.outputLatency`, and quantum duration, in milliseconds.
    pub output_latency_ms: f64,
    /// True when the active sink uses uncalibrated Bluetooth `A2DP` transport.
    pub is_bluetooth_a2dp: bool,
    /// True when `output_latency_ms` reflects a positive host latency measurement or a calibrated `< 40 ms` loopback receipt.
    pub latency_measured: bool,
}

impl AudioRouteLatencyProfile {
    /// Construct a measured audio route latency profile.
    #[must_use]
    pub const fn measured(output_latency_ms: f64, is_bluetooth_a2dp: bool) -> Self {
        Self {
            output_latency_ms,
            is_bluetooth_a2dp,
            latency_measured: true,
        }
    }

    /// Construct a fail-closed profile whose output latency could not be measured by the host.
    #[must_use]
    pub const fn unmeasured(is_bluetooth_a2dp: bool) -> Self {
        Self {
            output_latency_ms: 0.0,
            is_bluetooth_a2dp,
            latency_measured: false,
        }
    }
}

impl Default for AudioRouteLatencyProfile {
    fn default() -> Self {
        // Fail closed until the host reports a measured route latency or calibrated loopback.
        Self::unmeasured(false)
    }
}

/// Refusal reasons returned when constructing or configuring [`ClosedLoopAudioEngine`].
#[derive(Debug, Clone, PartialEq)]
pub enum ClosedLoopEngineError {
    /// Sample rate lies outside `[8000, 192000]` Hz.
    InvalidSampleRate(u32),
    /// Requested quantum frame count exceeds [`MAX_WORKLET_QUANTUM_FRAMES`].
    TooManyFrames(usize),
    /// Mode code or numeric parameter failed validation.
    InvalidParameter(&'static str),
    /// Sensor projector rejected slot configuration or samples.
    Projector(SensorProjectorError),
    /// State-space phase forecaster rejected configuration or samples.
    Forecaster(PhaseForecasterError),
    /// Compiled Kuramoto program JSON failed schema or invariant validation.
    InvalidKuramotoProgram(&'static str),
    /// Loaded oscillator network does not declare the rhythm role required by the requested mode.
    MissingOscillatorRole(OscillatorRole),
    /// Unified causal sleep cue gate configuration failed validation.
    InvalidSleepGate(String),
}

impl core::fmt::Display for ClosedLoopEngineError {
    fn fmt(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
        match self {
            Self::InvalidSampleRate(sr) => {
                write!(f, "sample rate {sr} Hz must lie within [8000, 192000] Hz")
            }
            Self::TooManyFrames(n) => {
                write!(
                    f,
                    "quantum length {n} exceeds maximum {MAX_WORKLET_QUANTUM_FRAMES} frames"
                )
            }
            Self::InvalidParameter(msg) => write!(f, "invalid closed-loop parameter: {msg}"),
            Self::Projector(err) => write!(f, "{err}"),
            Self::Forecaster(err) => write!(f, "{err}"),
            Self::InvalidKuramotoProgram(msg) => write!(f, "{msg}"),
            Self::MissingOscillatorRole(role) => write!(
                f,
                "loaded oscillator network does not declare the {} role required for this closed-loop mode",
                role.as_str()
            ),
            Self::InvalidSleepGate(msg) => write!(f, "invalid sleep cue gate: {msg}"),
        }
    }
}

impl std::error::Error for ClosedLoopEngineError {}

impl From<SensorProjectorError> for ClosedLoopEngineError {
    fn from(value: SensorProjectorError) -> Self {
        Self::Projector(value)
    }
}

impl From<PhaseForecasterError> for ClosedLoopEngineError {
    fn from(value: PhaseForecasterError) -> Self {
        Self::Forecaster(value)
    }
}

#[derive(Debug, Clone, Copy)]
struct PacParams {
    carrier_hz: f64,
    gamma_beat_hz: f64,
    target_theta_phase_rad: f64,
    modulation_depth: f64,
    base_amplitude: f64,
}

impl Default for PacParams {
    fn default() -> Self {
        Self {
            carrier_hz: 200.0,
            gamma_beat_hz: 40.0,
            target_theta_phase_rad: 0.0,
            modulation_depth: 0.85,
            base_amplitude: 0.35,
        }
    }
}

#[derive(Debug, Clone, Copy)]
struct RsaParams {
    base_carrier_hz: f64,
    carrier_excursion_hz: f64,
    binaural_beat_hz: f64,
    target_baroreflex_phase_rad: f64,
    tonal_amplitude: f64,
    pink_bed_amplitude: f64,
}

impl Default for RsaParams {
    fn default() -> Self {
        Self {
            base_carrier_hz: 200.0,
            carrier_excursion_hz: 12.0,
            binaural_beat_hz: 6.0,
            target_baroreflex_phase_rad: 0.0,
            tonal_amplitude: 0.28,
            pink_bed_amplitude: 0.08,
        }
    }
}

/// Zero-allocation real-time closed-loop DSP engine suitable for `AudioWorkletGlobalScope`.
pub struct ClosedLoopAudioEngine {
    sample_rate: u32,
    mode: ClosedLoopActuationMode,
    route_profile: AudioRouteLatencyProfile,
    trust_gate: ClosedLoopTrustGate,
    projector: RealtimeSensorBank,
    kuramoto: CompiledKuramotoV1,
    theta_node_idx: Option<usize>,
    rsa_node_idx: Option<usize>,
    kuramoto_accum_s: f64,
    tonal_stream: StudioTonalStream,
    noise_stream: StudioNoiseStream,
    plas: SwsPlasState,
    pac: PacParams,
    rsa: RsaParams,
    slot_projections: [Option<RealtimeChannelProjection>; MAX_REALTIME_SLOTS],
    slot_is_ibi: [bool; MAX_REALTIME_SLOTS],
    slot_unit_is_seconds: [bool; MAX_REALTIME_SLOTS],
    rr_baselines: [RrBaselineTracker; MAX_REALTIME_SLOTS],
    sspe_slots: [Option<SspePhaseForecaster>; MAX_REALTIME_SLOTS],
    sspe_last_variance_rad2: [f64; MAX_REALTIME_SLOTS],
    sspe_elapsed_s: [f64; MAX_REALTIME_SLOTS],
    sleep_gate: Option<SleepCueGate>,
    /// True while `sleep_gate` is the engine's own default rather than the host's configuration.
    sleep_gate_is_default: bool,
    /// Host time of the last slot `0` packet that the sleep gate read.
    sleep_gate_packet_ms: Option<f64>,
    gate_gain: f64,
    gate_slew_step: f64,
    last_packet_enqueue_ms: Option<f64>,
    last_actuation_latency_ms: f64,
    ingested_packets: u64,
    rendered_frames: u64,
    left_buf: Vec<f32>,
    right_buf: Vec<f32>,
    noise_buf: Vec<f32>,
    safety: crate::safety_supervisor::PhysiologicalSafetySupervisor,
    stim_drive_scratch: Vec<f64>,
    telemetry: [f64; CLOSEDLOOP_TELEMETRY_LEN],
}

impl ClosedLoopAudioEngine {
    /// Construct a preallocated real-time closed-loop engine at `sample_rate` Hz.
    ///
    /// Preallocates all PCM, noise, and Kuramoto drive buffers up to
    /// [`MAX_WORKLET_QUANTUM_FRAMES`] so [`Self::ingest_samples`] and [`Self::render_quantum`]
    /// execute with zero heap allocations on the audio thread.
    ///
    /// # Errors
    ///
    /// Returns [`ClosedLoopEngineError::InvalidSampleRate`] if `sample_rate` lies outside
    /// `[8000, 192000]` Hz.
    pub fn new(
        sample_rate: u32,
        mode: ClosedLoopActuationMode,
    ) -> Result<Self, ClosedLoopEngineError> {
        if !(8_000..=192_000).contains(&sample_rate) {
            return Err(ClosedLoopEngineError::InvalidSampleRate(sample_rate));
        }
        let tonal_stream = StudioTonalStream::new(StudioTonalConfig {
            sample_rate,
            left_hz: 200.0,
            right_hz: 240.0,
            pulse_hz: 40.0,
            amplitude: 0.35,
            isochronic: false,
            duty_cycle: 0.5,
            edge_samples: ((0.005 * f64::from(sample_rate)).round() as u32).max(1),
            initial_phase: [0.0, 0.0, 0.0],
        })
        .map_err(|_| ClosedLoopEngineError::InvalidSampleRate(sample_rate))?;

        let noise_stream =
            StudioNoiseStream::with_sample_rate(0x51F1_7A33, NoiseColor::Pink, 0.35, sample_rate)
                .map_err(|_| ClosedLoopEngineError::InvalidSampleRate(sample_rate))?
                .with_ramp_frames(studio_parameter_ramp_frames(sample_rate));

        let mut projector = RealtimeSensorBank::new();
        // Slot 0: Slow-wave sleep SO frontal EEG (0.85 Hz nominal, bound to Kuramoto obs 0).
        projector.configure_realtime_slot(
            0,
            ChannelProjectionConfig {
                mode: PhaseEstimatorMode::CausalQuadraturePll,
                center_hz: Some(0.85),
                transport_latency_s: 0.004,
                transport_jitter_s: 0.001,
                kuramoto_obs_idx: Some(0),
            },
            PhaseEstimatorMode::CausalQuadraturePll,
            0.85,
            false,
        )?;
        // Slot 1: Theta EEG (6.0 Hz nominal, bound to Kuramoto obs 1).
        projector.configure_realtime_slot(
            1,
            ChannelProjectionConfig {
                mode: PhaseEstimatorMode::CausalQuadraturePll,
                center_hz: Some(6.0),
                transport_latency_s: 0.004,
                transport_jitter_s: 0.001,
                kuramoto_obs_idx: Some(1),
            },
            PhaseEstimatorMode::CausalQuadraturePll,
            6.0,
            false,
        )?;
        // Slot 2: Cardiorespiratory RSA — defaults to IBI/RR in milliseconds (bound to Kuramoto obs 2).
        projector.configure_realtime_slot(
            2,
            ChannelProjectionConfig {
                mode: PhaseEstimatorMode::IntervalBeatToPhase,
                center_hz: Some(0.10),
                transport_latency_s: 0.015,
                transport_jitter_s: 0.003,
                kuramoto_obs_idx: Some(2),
            },
            PhaseEstimatorMode::IntervalBeatToPhase,
            0.10,
            false,
        )?;
        // Slot 3: Respiration belt / continuous 0.10 Hz wave alternative (bound to Kuramoto obs 2).
        projector.configure_realtime_slot(
            3,
            ChannelProjectionConfig {
                mode: PhaseEstimatorMode::CausalQuadraturePll,
                center_hz: Some(0.10),
                transport_latency_s: 0.010,
                transport_jitter_s: 0.002,
                kuramoto_obs_idx: Some(2),
            },
            PhaseEstimatorMode::CausalQuadraturePll,
            0.10,
            false,
        )?;

        let kuramoto = CompiledKuramotoV1::from_program(default_worklet_kuramoto_program())
            .map_err(ClosedLoopEngineError::InvalidKuramotoProgram)?;
        let theta_node_idx = kuramoto.node_index_for_role(OscillatorRole::Theta);
        let rsa_node_idx = kuramoto.node_index_for_role(OscillatorRole::Respiratory);
        let stim_len = kuramoto.program().stimulus_channels.len();

        let gate_slew_step = 1.0 / (GATE_SLEW_SECONDS * f64::from(sample_rate)).max(1.0);
        let mut slot_is_ibi = [false; MAX_REALTIME_SLOTS];
        slot_is_ibi[2] = true;

        let mut engine = Self {
            sample_rate,
            mode,
            route_profile: AudioRouteLatencyProfile::default(),
            trust_gate: ClosedLoopTrustGate::default(),
            projector,
            kuramoto,
            theta_node_idx,
            rsa_node_idx,
            kuramoto_accum_s: 0.0,
            tonal_stream,
            noise_stream,
            plas: SwsPlasState::new(sample_rate),
            pac: PacParams::default(),
            rsa: RsaParams::default(),
            slot_projections: [None; MAX_REALTIME_SLOTS],
            slot_is_ibi,
            slot_unit_is_seconds: [false; MAX_REALTIME_SLOTS],
            rr_baselines: [RrBaselineTracker::new(); MAX_REALTIME_SLOTS],
            sspe_slots: [None; MAX_REALTIME_SLOTS],
            sspe_last_variance_rad2: [0.0; MAX_REALTIME_SLOTS],
            sspe_elapsed_s: [0.0; MAX_REALTIME_SLOTS],
            sleep_gate: None,
            sleep_gate_is_default: true,
            sleep_gate_packet_ms: None,
            gate_gain: 0.0,
            gate_slew_step,
            last_packet_enqueue_ms: None,
            last_actuation_latency_ms: 0.0,
            ingested_packets: 0,
            rendered_frames: 0,
            left_buf: vec![0.0_f32; MAX_WORKLET_QUANTUM_FRAMES],
            right_buf: vec![0.0_f32; MAX_WORKLET_QUANTUM_FRAMES],
            noise_buf: vec![0.0_f32; MAX_WORKLET_QUANTUM_FRAMES],
            safety: crate::safety_supervisor::PhysiologicalSafetySupervisor::default(),
            stim_drive_scratch: vec![0.0_f64; stim_len.max(1)],
            telemetry: [0.0; CLOSEDLOOP_TELEMETRY_LEN],
        };
        engine.refresh_telemetry(
            TrustAdmissionCode::Hold,
            SensorRoutingTier::Inactive,
            RouteRefusalCode::None,
            0.0,
            0.0,
            0.0,
        );
        Ok(engine)
    }

    /// Return the fixed sample rate in hertz.
    #[must_use]
    pub const fn sample_rate(&self) -> u32 {
        self.sample_rate
    }

    /// Return the currently selected [`ClosedLoopActuationMode`].
    #[must_use]
    pub const fn mode(&self) -> ClosedLoopActuationMode {
        self.mode
    }

    /// Return the resolved oscillator index in the loaded Kuramoto network for `role`, if declared.
    #[must_use]
    pub fn resolved_node_index(&self, role: OscillatorRole) -> Option<usize> {
        match role {
            OscillatorRole::Theta => self.theta_node_idx,
            OscillatorRole::Respiratory => self.rsa_node_idx,
            other => self.kuramoto.node_index_for_role(other),
        }
    }

    /// Return the measured RR interval baseline in milliseconds for the active RSA IBI slot, if observed.
    #[must_use]
    pub fn rr_baseline_mean_ms(&self) -> Option<f64> {
        if let Some(ms) = self.rr_baselines[2].baseline_ms() {
            return Some(ms);
        }
        if let Some(ms) = self.rr_baselines[3].baseline_ms() {
            return Some(ms);
        }
        for slot in 0..MAX_REALTIME_SLOTS {
            if self.slot_is_ibi[slot]
                && let Some(ms) = self.rr_baselines[slot].baseline_ms()
            {
                return Some(ms);
            }
        }
        None
    }

    /// Return the measured RR interval baseline in milliseconds for a specific sensor slot, if observed.
    #[must_use]
    pub fn slot_rr_baseline_mean_ms(&self, slot_idx: usize) -> Option<f64> {
        self.rr_baselines
            .get(slot_idx)
            .and_then(RrBaselineTracker::baseline_ms)
    }

    /// Switch actuation mode without resetting oscillator or filter state.
    ///
    /// # Errors
    ///
    /// Returns [`ClosedLoopEngineError::MissingOscillatorRole`] when the loaded oscillator network
    /// does not declare the rhythm role required by `mode`, leaving the previous mode active.
    pub fn set_mode(&mut self, mode: ClosedLoopActuationMode) -> Result<(), ClosedLoopEngineError> {
        if let Some(role) = mode.required_oscillator_role()
            && self.resolved_node_index(role).is_none()
        {
            return Err(ClosedLoopEngineError::MissingOscillatorRole(role));
        }
        self.mode = mode;
        Ok(())
    }

    /// Update the observed audio output route latency profile (`outputLatency`, Bluetooth `A2DP`).
    ///
    /// # Errors
    ///
    /// Refuses negative or non-finite `output_latency_ms`.
    pub fn set_route_profile(
        &mut self,
        profile: AudioRouteLatencyProfile,
    ) -> Result<(), ClosedLoopEngineError> {
        if !profile.output_latency_ms.is_finite()
            || !(0.0..=5_000.0).contains(&profile.output_latency_ms)
        {
            return Err(ClosedLoopEngineError::InvalidParameter(
                "output_latency_ms must be finite and within [0, 5000] ms",
            ));
        }
        self.route_profile = profile;
        Ok(())
    }

    /// Configure Slow-Wave Sleep `PLAS` phase target (radians) and minimum SO amplitude (`uV`).
    ///
    /// # Errors
    ///
    /// Refuses non-finite phase or negative/non-finite amplitude threshold.
    pub fn set_plas_thresholds(
        &mut self,
        target_phase_rad: f64,
        min_amplitude_uv: f64,
    ) -> Result<(), ClosedLoopEngineError> {
        if !target_phase_rad.is_finite() {
            return Err(ClosedLoopEngineError::InvalidParameter(
                "target_phase_rad must be finite",
            ));
        }
        if !min_amplitude_uv.is_finite() || !(0.0..=1_000.0).contains(&min_amplitude_uv) {
            return Err(ClosedLoopEngineError::InvalidParameter(
                "min_amplitude_uv must be finite and within [0, 1000]",
            ));
        }
        self.plas.target_phase_rad = wrap_tau(target_phase_rad);
        self.plas.min_amplitude_uv = min_amplitude_uv;
        Ok(())
    }

    /// Configure Theta-Gamma `PAC` target theta phase (radians) and modulation depth (`[0, 1]`).
    ///
    /// # Errors
    ///
    /// Refuses non-finite phase or modulation depth outside `[0, 1]`.
    pub fn set_pac_parameters(
        &mut self,
        target_theta_phase_rad: f64,
        modulation_depth: f64,
    ) -> Result<(), ClosedLoopEngineError> {
        if !target_theta_rad_ok(target_theta_phase_rad) {
            return Err(ClosedLoopEngineError::InvalidParameter(
                "target_theta_phase_rad must be finite",
            ));
        }
        if !modulation_depth.is_finite() || !(0.0..=1.0).contains(&modulation_depth) {
            return Err(ClosedLoopEngineError::InvalidParameter(
                "modulation_depth must be finite and within [0, 1]",
            ));
        }
        self.pac.target_theta_phase_rad = wrap_tau(target_theta_phase_rad);
        self.pac.modulation_depth = modulation_depth;
        Ok(())
    }

    /// Replace the internal [`CompiledKuramotoV1`] twin from a validated v1 program JSON payload.
    ///
    /// # Errors
    ///
    /// Refuses invalid JSON or programs violating `CompiledKuramotoProgramV1` bounds without
    /// altering the currently active Kuramoto engine.
    pub fn load_compiled_program_json(
        &mut self,
        program_json: &str,
    ) -> Result<(), ClosedLoopEngineError> {
        let next = CompiledKuramotoV1::from_json(program_json)
            .map_err(ClosedLoopEngineError::InvalidKuramotoProgram)?;
        let stim_len = next.program().stimulus_channels.len();
        self.stim_drive_scratch.resize(stim_len.max(1), 0.0);
        self.theta_node_idx = next.node_index_for_role(OscillatorRole::Theta);
        self.rsa_node_idx = next.node_index_for_role(OscillatorRole::Respiratory);
        self.kuramoto = next;
        self.kuramoto_accum_s = 0.0;
        Ok(())
    }

    /// Configure one real-time sensor slot (`0..8`) for causal PLL or IBI extraction.
    ///
    /// # Errors
    ///
    /// Propagates [`SensorProjectorError`] when bounds fail.
    pub fn configure_sensor_slot(
        &mut self,
        slot_idx: usize,
        config: SensorSlotConfig,
    ) -> Result<(), ClosedLoopEngineError> {
        self.projector.configure_realtime_slot(
            slot_idx,
            ChannelProjectionConfig {
                mode: config.mode,
                center_hz: Some(config.center_hz),
                transport_latency_s: config.transport_latency_s,
                transport_jitter_s: config.transport_jitter_s,
                kuramoto_obs_idx: config.kuramoto_obs_idx,
            },
            config.mode,
            config.center_hz,
            config.unit_is_seconds,
        )?;
        let is_ibi = config.mode == PhaseEstimatorMode::IntervalBeatToPhase;
        if slot_idx < MAX_REALTIME_SLOTS {
            if self.slot_is_ibi[slot_idx] || is_ibi {
                self.rr_baselines[slot_idx].reset();
            }
            self.slot_is_ibi[slot_idx] = is_ibi;
            self.slot_unit_is_seconds[slot_idx] = config.unit_is_seconds;
        }
        Ok(())
    }

    /// Attach a causal State-Space Phase Estimator ([`SspePhaseForecaster`]) to `slot_idx`.
    ///
    /// When enabled on the active actuation slot, [`Self::ingest_samples`] updates the Kalman
    /// harmonic oscillator state with zero heap allocations and [`Self::render_quantum`] uses
    /// its forward-predicted phase $\hat\phi(t+\tau)$ and analytical posterior circular variance
    /// $\sigma_\phi^2(t+\tau)$ to gate [`ClosedLoopTrustGate`] (`Hold` whenever variance breaches
    /// the configured ceiling).
    ///
    /// # Errors
    ///
    /// Returns [`ClosedLoopEngineError`] if `slot_idx >= MAX_REALTIME_SLOTS` or `config` is invalid.
    pub fn configure_sspe_slot(
        &mut self,
        slot_idx: usize,
        config: SspeConfig,
    ) -> Result<(), ClosedLoopEngineError> {
        if slot_idx >= MAX_REALTIME_SLOTS {
            return Err(ClosedLoopEngineError::InvalidParameter(
                "slot_idx exceeds MAX_REALTIME_SLOTS",
            ));
        }
        let forecaster = SspePhaseForecaster::new(config)?;
        self.sspe_slots[slot_idx] = Some(forecaster);
        self.sspe_last_variance_rad2[slot_idx] = 0.0;
        self.sspe_elapsed_s[slot_idx] = 0.0;
        Ok(())
    }

    /// Detach any [`SspePhaseForecaster`] attached to `slot_idx`.
    pub fn disable_sspe_slot(&mut self, slot_idx: usize) {
        if slot_idx < MAX_REALTIME_SLOTS {
            self.sspe_slots[slot_idx] = None;
            self.sspe_last_variance_rad2[slot_idx] = 0.0;
            self.sspe_elapsed_s[slot_idx] = 0.0;
            if slot_idx == self.mode.primary_slot() {
                self.trust_gate.clear_phase_uncertainty_hold();
            }
        }
    }

    /// Replace the default N2/N3 sleep authenticity and micro-arousal veto gate
    /// ([`SleepCueGate`]) of [`ClosedLoopActuationMode::SwsPlas`] by one with `config`.
    ///
    /// Slot `0` EEG samples continuously feed the gate during [`Self::ingest_samples`], and
    /// [`Self::render_quantum`] refuses `SwsPlas` stimulation with
    /// [`RouteRefusalCode::SleepGateVetoed`] (slewing output smoothly to silence) until sustained
    /// N2/N3 hysteresis completes with zero active micro-arousal or IMU movement cooldown.
    ///
    /// A host that configures no gate gets [`SleepCueGateConfig::default_for_rate`] at the rate
    /// of its slot `0` packets, attached with the first packet in `SwsPlas` mode. Slow-wave cues
    /// are never rendered without a gate.
    ///
    /// # Errors
    /// Returns [`ClosedLoopEngineError::InvalidSleepGate`] if `config` fails validation.
    pub fn configure_sleep_gate(
        &mut self,
        config: SleepCueGateConfig,
    ) -> Result<(), ClosedLoopEngineError> {
        let gate = SleepCueGate::new(config).map_err(ClosedLoopEngineError::InvalidSleepGate)?;
        self.sleep_gate = Some(gate);
        self.sleep_gate_is_default = false;
        Ok(())
    }

    /// Detach the configured [`SleepCueGate`], so `SwsPlas` returns to the default gate.
    ///
    /// Slow-wave cues stay refused until the default gate, attached with the next slot `0`
    /// packet, has completed its own N2/N3 entry.
    pub fn disable_sleep_gate(&mut self) {
        self.sleep_gate = None;
        self.sleep_gate_is_default = true;
    }

    /// Return the latest [`SleepCueGateSnapshot`] if a sleep gate, configured or default, is attached.
    #[must_use]
    pub fn sleep_gate_snapshot(&self) -> Option<SleepCueGateSnapshot> {
        self.sleep_gate.as_ref().map(SleepCueGate::snapshot)
    }

    /// Feed an asynchronous dynamic IMU acceleration sample (`g`) into the attached
    /// [`SleepCueGate`] without altering EEG biquad filter state.
    pub fn observe_sleep_imu_motion(&mut self, imu_delta_g: f64) -> Option<SleepCueGateSnapshot> {
        self.sleep_gate
            .as_mut()
            .map(|gate| gate.observe_imu_motion(imu_delta_g))
    }

    /// Configure the posterior circular phase-variance ceiling ($\text{rad}^2$) on the internal
    /// [`ClosedLoopTrustGate`].
    ///
    /// # Errors
    ///
    /// Returns [`ClosedLoopEngineError::InvalidParameter`] if `limit_rad2` is non-finite or non-positive.
    pub fn set_max_phase_variance_rad2(
        &mut self,
        limit_rad2: f64,
    ) -> Result<(), ClosedLoopEngineError> {
        self.trust_gate
            .set_max_phase_variance_rad2(limit_rad2)
            .map_err(ClosedLoopEngineError::InvalidParameter)
    }

    /// Return the configured posterior circular phase-variance ceiling ($\text{rad}^2$).
    #[must_use]
    pub const fn max_phase_variance_rad2(&self) -> f64 {
        self.trust_gate.max_phase_variance_rad2()
    }

    /// Return the most recently evaluated SSPE posterior circular phase variance ($\text{rad}^2$)
    /// for `slot_idx`, or `None` when `slot_idx` is out of range or has no SSPE forecaster attached.
    #[must_use]
    pub fn sspe_last_variance_rad2(&self, slot_idx: usize) -> Option<f64> {
        if slot_idx < MAX_REALTIME_SLOTS && self.sspe_slots[slot_idx].is_some() {
            Some(self.sspe_last_variance_rad2[slot_idx])
        } else {
            None
        }
    }

    /// Inspect the current SSPE forward forecast on `slot_idx` at lookahead `horizon_s` seconds,
    /// returning `Ok(None)` when no SSPE forecaster is attached to that slot.
    ///
    /// # Errors
    ///
    /// Returns [`ClosedLoopEngineError`] if `slot_idx` is out of range or `horizon_s` is invalid.
    pub fn sspe_slot_forecast(
        &self,
        slot_idx: usize,
        horizon_s: f64,
    ) -> Result<Option<SspePhaseForecast>, ClosedLoopEngineError> {
        if slot_idx >= MAX_REALTIME_SLOTS {
            return Err(ClosedLoopEngineError::InvalidParameter(
                "slot_idx exceeds MAX_REALTIME_SLOTS",
            ));
        }
        match self.sspe_slots[slot_idx] {
            Some(ref forecaster) => Ok(Some(forecaster.predict_horizon(horizon_s)?)),
            None => Ok(None),
        }
    }

    /// Begin the N2/N3 entry of the attached sleep gate again after its recording was interrupted.
    ///
    /// The gate treats the gap like an unreadable sample: it arms the full arousal cooldown and
    /// forgets the sustained sleep it had counted.
    fn interrupt_sleep_gate(&mut self) {
        if let Some(ref mut gate) = self.sleep_gate {
            let _ = gate.update_sample(f64::NAN, 0.0);
        }
    }

    /// Begin the sleep entry again once slot `0` has been silent for too long at `now_ms`.
    ///
    /// The trust gate takes a packet of any slot for a sign of life, so it does not notice that
    /// only the slow-wave recording has stopped.
    fn watch_sleep_recording(&mut self, now_ms: f64) {
        let paused = self.sleep_gate_packet_ms.is_some_and(|last_ms| {
            let gap_ms = now_ms - last_ms;
            !gap_ms.is_finite() || gap_ms > SLEEP_GATE_MAX_GAP_MS
        });
        if paused {
            self.sleep_gate_packet_ms = None;
            self.interrupt_sleep_gate();
        }
    }

    /// Hot-unplug real-time sensor slot `slot_idx` and zero its bound Kuramoto observation weight.
    ///
    /// Unplugging slot `0` also begins the sleep gate's N2/N3 entry again.
    pub fn unplug_sensor_slot(&mut self, slot_idx: usize) {
        if slot_idx == 0 {
            self.interrupt_sleep_gate();
        }
        if slot_idx < MAX_REALTIME_SLOTS {
            self.slot_projections[slot_idx] = None;
            self.sspe_slots[slot_idx] = None;
            self.sspe_last_variance_rad2[slot_idx] = 0.0;
            self.sspe_elapsed_s[slot_idx] = 0.0;
            if slot_idx == self.mode.primary_slot() {
                self.trust_gate.clear_phase_uncertainty_hold();
            }
            if self.slot_is_ibi[slot_idx] {
                self.rr_baselines[slot_idx].reset();
            }
        }
        if let Some(obs) = self.projector.unplug_realtime_slot(slot_idx)
            && obs.obs_idx < self.kuramoto.program().observation_channel_count
        {
            let _ = self.kuramoto.set_observations(&[RuntimeSensorObservation {
                obs_idx: obs.obs_idx,
                phase_rad: obs.phase_rad,
                omega_rad_s: obs.omega_rad_s,
                quality: 0.0,
                latency_s: obs.latency_s.clamp(0.0, 0.250),
            }]);
        }
    }

    /// Clear a latched [`TrustAdmissionCode::Off`] state on explicit operator command.
    ///
    /// The gate latched because packets were lost, late or unusable, so the sleep that the sleep
    /// gate had counted is no longer continuous: its N2/N3 entry begins again.
    pub fn reset_trust(&mut self) {
        if self.trust_gate.is_off() {
            self.interrupt_sleep_gate();
        }
        self.trust_gate.reset();
    }

    /// Record `dropped_slots` lost in the lock-free sensor ring at `now_ms`.
    ///
    /// When `dropped_slots > 0`, immediately latches the internal [`ClosedLoopTrustGate`] to `Off`
    /// and updates telemetry slot `1` (`trust_state`) so subsequent quanta slew output smoothly to
    /// silence until [`Self::reset_trust`] or [`Self::reset`] is explicitly invoked. When
    /// `dropped_slots == 0`, delegates to [`ClosedLoopTrustGate::evaluate_silence`] at `now_ms`:
    /// latches `Off` (and updates `telemetry[1]`) if stale, and never publishes `Admit` on its own.
    pub fn report_ring_overflow(&mut self, dropped_slots: u32, now_ms: f64) -> TrustAdmissionCode {
        let state = self.trust_gate.report_ring_overflow(dropped_slots, now_ms);
        if state == TrustAdmissionCode::Off {
            self.telemetry[1] = (TrustAdmissionCode::Off as u32) as f64;
        }
        state
    }

    /// Return the cumulative count of dropped sensor ring slots observed since the last reset.
    #[must_use]
    pub const fn ring_overflow_slots(&self) -> u64 {
        self.trust_gate.ring_overflow_slots()
    }

    /// Reset all audio generators, sensor states, trust counters, and Kuramoto oscillators to `t = 0`.
    pub fn reset(&mut self) {
        self.trust_gate.reset();
        self.projector.reset();
        self.kuramoto.reset();
        self.kuramoto_accum_s = 0.0;
        self.tonal_stream.reset();
        self.noise_stream.reset();
        self.plas.reset();
        self.slot_projections = [None; MAX_REALTIME_SLOTS];
        for tracker in &mut self.rr_baselines {
            tracker.reset();
        }
        for sspe in self.sspe_slots.iter_mut().flatten() {
            sspe.reset();
        }
        if let Some(ref mut gate) = self.sleep_gate {
            gate.reset();
        }
        self.sleep_gate_packet_ms = None;
        self.sspe_last_variance_rad2 = [0.0; MAX_REALTIME_SLOTS];
        self.sspe_elapsed_s = [0.0; MAX_REALTIME_SLOTS];
        self.gate_gain = 0.0;
        self.last_packet_enqueue_ms = None;
        self.last_actuation_latency_ms = 0.0;
        self.ingested_packets = 0;
        self.rendered_frames = 0;
        self.refresh_telemetry(
            TrustAdmissionCode::Hold,
            SensorRoutingTier::Inactive,
            RouteRefusalCode::None,
            0.0,
            0.0,
            0.0,
        );
    }

    /// Return whether a sleep gate is attached whose filters run at `sample_rate_hz`.
    fn sleep_gate_runs_at(&self, sample_rate_hz: f64) -> bool {
        self.sleep_gate.as_ref().is_some_and(|gate| {
            let expected_hz = gate.config().sample_rate_hz;
            (sample_rate_hz - expected_hz).abs() <= expected_hz * 1.0e-6
        })
    }

    /// Feed one accepted slot `0` packet to the sleep gate, attaching the default gate first
    /// when `SwsPlas` has none.
    ///
    /// The default gate follows the packets: a new rate starts a new gate and a new N2/N3 entry.
    /// A rate outside [`SleepCueGateConfig::accepts_rate`] leaves no gate, which refuses the cues.
    /// A pause of more than [`SLEEP_GATE_MAX_GAP_MS`] since the last packet begins the entry again.
    fn feed_sleep_gate(
        &mut self,
        samples: &[f64],
        sample_rate_hz: f64,
        quality_flag: RealtimeQualityFlag,
        host_enqueue_ms: f64,
    ) {
        self.watch_sleep_recording(host_enqueue_ms);
        self.sleep_gate_packet_ms = Some(host_enqueue_ms);
        if self.sleep_gate_is_default && !self.sleep_gate_runs_at(sample_rate_hz) {
            let wanted = self.mode == ClosedLoopActuationMode::SwsPlas
                && SleepCueGateConfig::accepts_rate(sample_rate_hz);
            self.sleep_gate = if wanted {
                SleepCueGate::new(SleepCueGateConfig::default_for_rate(sample_rate_hz)).ok()
            } else {
                None
            };
        }
        let Some(ref mut gate) = self.sleep_gate else {
            return;
        };
        if quality_flag == RealtimeQualityFlag::Invalid {
            let _ = gate.update_sample(f64::NAN, 0.0);
        } else {
            for &raw in samples {
                let _ = gate.update_sample(raw, 0.0);
            }
        }
    }

    /// Ingest a contiguous slice of sensor samples into `slot_idx` with zero heap allocations.
    ///
    /// Updates [`ClosedLoopTrustGate`], projects causal phase and $\Delta\phi_k$, and forwards
    /// Tier-1 observations into [`CompiledKuramotoV1`].
    ///
    /// # Errors
    ///
    /// Returns [`ClosedLoopEngineError`] when `slot_idx`, `samples`, or `sample_rate_hz` are invalid.
    pub fn ingest_samples(
        &mut self,
        slot_idx: usize,
        samples: &[f64],
        sample_rate_hz: f64,
        clock_uncertainty_ns: u64,
        quality_flag: RealtimeQualityFlag,
        host_enqueue_ms: f64,
    ) -> Result<RealtimeChannelProjection, ClosedLoopEngineError> {
        if slot_idx == 0 && !self.sleep_gate_is_default && !self.sleep_gate_runs_at(sample_rate_hz)
        {
            return Err(ClosedLoopEngineError::InvalidSleepGate(
                "sleep gate sample rate does not match slot-0 packet sample rate".to_owned(),
            ));
        }
        let proj = self.projector.ingest_realtime_slot(
            slot_idx,
            samples,
            sample_rate_hz,
            clock_uncertainty_ns,
            quality_flag,
        )?;
        self.slot_projections[slot_idx] = Some(proj);
        if quality_flag != RealtimeQualityFlag::Invalid
            && let Some(ref mut sspe) = self.sspe_slots[slot_idx]
        {
            for &raw in samples {
                let _ = sspe.update(raw);
            }
            self.sspe_elapsed_s[slot_idx] = 0.0;
            let total_lat_s =
                (proj.latency_s + self.route_profile.output_latency_ms * 1.0e-3).max(0.0);
            if let Ok(forecast) = sspe.predict_horizon(total_lat_s) {
                self.sspe_last_variance_rad2[slot_idx] = forecast.phase_variance_rad2;
            }
        }
        if slot_idx == 0 {
            self.feed_sleep_gate(samples, sample_rate_hz, quality_flag, host_enqueue_ms);
        }
        if self.slot_is_ibi[slot_idx] && quality_flag != RealtimeQualityFlag::Invalid {
            let unit_scale_ms = if self.slot_unit_is_seconds[slot_idx] {
                1_000.0
            } else {
                1.0
            };
            for &raw in samples {
                self.rr_baselines[slot_idx].observe(raw * unit_scale_ms);
            }
        }
        self.trust_gate
            .evaluate_packet(quality_flag, host_enqueue_ms);
        if host_enqueue_ms.is_finite() {
            self.last_packet_enqueue_ms = Some(host_enqueue_ms);
        }
        self.ingested_packets = self.ingested_packets.saturating_add(1);

        if let Some(obs) = proj.kuramoto_obs
            && obs.obs_idx < self.kuramoto.program().observation_channel_count
        {
            let total_lat_s =
                (obs.latency_s + self.route_profile.output_latency_ms * 1.0e-3).clamp(0.0, 0.250);
            let _ = self.kuramoto.set_observations(&[RuntimeSensorObservation {
                obs_idx: obs.obs_idx,
                phase_rad: obs.phase_rad,
                omega_rad_s: obs.omega_rad_s,
                quality: obs.quality,
                latency_s: total_lat_s,
            }]);
        }
        Ok(proj)
    }

    /// Render `frames` stereo samples into the internal left/right buffers and advance `CompiledKuramotoV1`.
    ///
    /// Performs zero heap allocations. Call [`Self::left_output`], [`Self::right_output`], and
    /// [`Self::telemetry`] immediately after to read the rendered quantum and telemetry vector.
    ///
    /// # Errors
    ///
    /// Returns [`ClosedLoopEngineError::TooManyFrames`] if `frames > MAX_WORKLET_QUANTUM_FRAMES`.
    pub fn render_quantum(
        &mut self,
        frames: usize,
        host_now_ms: f64,
    ) -> Result<(), ClosedLoopEngineError> {
        if frames > MAX_WORKLET_QUANTUM_FRAMES || frames > MAX_STUDIO_BLOCK_FRAMES {
            return Err(ClosedLoopEngineError::TooManyFrames(frames));
        }
        if frames == 0 {
            return Ok(());
        }

        let sr = f64::from(self.sample_rate);
        let dt_sample = 1.0 / sr;
        let quantum_ms = (frames as f64) * 1_000.0 / sr;

        self.watch_sleep_recording(host_now_ms);
        let view = self.quantum_sensor_view();
        let trust = self.trust_gate.evaluate_quantum(host_now_ms);
        let refusal = self.route_refusal(&view);
        let admitted = trust == TrustAdmissionCode::Admit
            && refusal == RouteRefusalCode::None
            && sensor_tier_drives_mode(self.mode, view.tier);
        self.record_actuation_latency(host_now_ms, quantum_ms);

        let (last_ear_phase, last_env) = match self.mode {
            ClosedLoopActuationMode::SwsPlas => self.render_sws_plas(frames, &view, admitted),
            ClosedLoopActuationMode::ThetaGammaPac => {
                self.render_theta_gamma_pac(frames, &view, admitted)
            }
            ClosedLoopActuationMode::RsaBaroreflex => {
                self.render_rsa_baroreflex(frames, &view, admitted)
            }
        };

        let quantum_s = (frames as f64) * dt_sample;
        self.advance_projected_phases(quantum_s);
        self.coevolve_kuramoto(quantum_s, last_env);
        self.apply_safety_scale(frames, host_now_ms);

        self.rendered_frames = self.rendered_frames.saturating_add(frames as u64);
        let eff_hz = self.effective_rhythm_hz(view.omega_rad_s);
        self.refresh_telemetry(
            trust,
            view.tier,
            refusal,
            last_ear_phase,
            view.total_latency_ms,
            last_env,
        );
        self.telemetry[6] = view.quality;
        self.telemetry[7] = view.delta_phi_rad;
        self.telemetry[13] = eff_hz;
        Ok(())
    }

    /// Read the active slot's projection for this quantum, or the SSPE forecast that replaces it.
    ///
    /// When a causal SSPE Kalman forecaster is configured on the active slot, its
    /// forward-predicted phase and analytical posterior circular variance gate admission
    /// through the trust gate; otherwise any earlier phase-uncertainty hold is cleared.
    fn quantum_sensor_view(&mut self) -> QuantumSensorView {
        let active_proj = self.active_projection_for_mode();
        let mut view = match active_proj {
            Some(p) => QuantumSensorView {
                tier: p.tier,
                has_projection: true,
                phase_rad: p.phase_rad,
                omega_rad_s: p.omega_rad_s,
                amplitude: p.amplitude,
                quality: p.quality,
                delta_phi_rad: p.delta_phi_rad,
                total_latency_ms: p.latency_s * 1_000.0 + self.route_profile.output_latency_ms,
            },
            None => QuantumSensorView {
                tier: SensorRoutingTier::Inactive,
                has_projection: false,
                phase_rad: 0.0,
                omega_rad_s: 0.0,
                amplitude: 0.0,
                quality: 0.0,
                delta_phi_rad: 0.0,
                total_latency_ms: self.route_profile.output_latency_ms,
            },
        };
        let total_lat_s = (view.total_latency_ms * 1.0e-3).max(0.0);

        let primary_slot = self.mode.primary_slot();
        if let Some(ref sspe) = self.sspe_slots[primary_slot]
            && sspe.sample_count() > 0
            && let Ok(forecast) =
                sspe.predict_horizon((total_lat_s + self.sspe_elapsed_s[primary_slot]).max(0.0))
        {
            self.sspe_last_variance_rad2[primary_slot] = forecast.phase_variance_rad2;
            self.trust_gate
                .evaluate_phase_variance(forecast.phase_variance_rad2);
            view.omega_rad_s = sspe.omega_rad_s();
            view.phase_rad =
                wrap_tau(forecast.predicted_phase_rad - view.omega_rad_s * total_lat_s);
            view.amplitude = forecast.predicted_amplitude;
            view.delta_phi_rad = forecast.phase_std_rad;
        } else {
            self.trust_gate.clear_phase_uncertainty_hold();
        }
        view
    }

    /// Decide whether the route, the sensor tier or the sleep gate refuses this quantum.
    fn route_refusal(&self, view: &QuantumSensorView) -> RouteRefusalCode {
        let missing_role = match self.mode {
            ClosedLoopActuationMode::SwsPlas => false,
            ClosedLoopActuationMode::ThetaGammaPac => self.theta_node_idx.is_none(),
            ClosedLoopActuationMode::RsaBaroreflex => self.rsa_node_idx.is_none(),
        };
        if missing_role {
            RouteRefusalCode::MissingOscillatorRole
        } else if self.mode.requires_tier1_latency() {
            self.tier1_route_refusal(view)
        } else {
            RouteRefusalCode::None
        }
    }

    /// Apply the Tier-1 checks in order: A2DP, unmeasured route, total latency, sensor tier
    /// and, for slow-wave sleep stimulation, the sleep gate's veto. No gate is a veto too.
    fn tier1_route_refusal(&self, view: &QuantumSensorView) -> RouteRefusalCode {
        if self.route_profile.is_bluetooth_a2dp {
            RouteRefusalCode::BluetoothA2dpRefused
        } else if !self.route_profile.latency_measured {
            RouteRefusalCode::RouteLatencyUnmeasured
        } else if view.total_latency_ms > TIER1_MAX_TOTAL_LATENCY_MS {
            RouteRefusalCode::TotalLatencyExceeded40Ms
        } else if view.has_projection && view.tier != SensorRoutingTier::Tier1SubCyclePhaseLock {
            RouteRefusalCode::Tier2InsufficientForSubCycle
        } else if self.mode == ClosedLoopActuationMode::SwsPlas
            && self
                .sleep_gate
                .as_ref()
                .is_none_or(|gate| !gate.cues_admitted())
        {
            RouteRefusalCode::SleepGateVetoed
        } else {
            RouteRefusalCode::None
        }
    }

    /// Record the latency from the last enqueued sensor packet to the end of this quantum.
    fn record_actuation_latency(&mut self, host_now_ms: f64, quantum_ms: f64) {
        if host_now_ms.is_finite()
            && let Some(enq_ms) = self.last_packet_enqueue_ms.take()
        {
            self.last_actuation_latency_ms = (host_now_ms - enq_ms).max(0.0) + quantum_ms;
        }
    }

    /// Render slow-wave sleep up-state bursts; return the last ear phase and envelope.
    fn render_sws_plas(
        &mut self,
        frames: usize,
        view: &QuantumSensorView,
        admitted: bool,
    ) -> (f64, f64) {
        let sr = f64::from(self.sample_rate);
        let dt_sample = 1.0 / sr;
        let total_lat_s = view.total_latency_ms * 1.0e-3;
        let target_gate = if admitted { 1.0 } else { 0.0 };
        let omega_rad_s = view.omega_rad_s;
        let mut phase_rad = view.phase_rad;
        let mut last_ear_phase = wrap_tau(phase_rad + omega_rad_s * total_lat_s);
        let mut last_env = 0.0_f64;

        let _ = self.noise_stream.set_amplitude(0.45);
        let _ = self
            .noise_stream
            .generate_into(&mut self.noise_buf[..frames]);
        let refractory_samples = (self.plas.refractory_s * sr).round() as usize;
        let pause_samples = (self.plas.pause_s * sr).round() as usize;

        for idx in 0..frames {
            self.slew_gate(target_gate);
            let ear_phase = wrap_tau(phase_rad + omega_rad_s * total_lat_s);
            last_ear_phase = ear_phase;
            let phase_err = wrap_signed_pi(ear_phase - self.plas.target_phase_rad);
            self.plas.observe_sample(
                admitted,
                view.amplitude,
                phase_err,
                refractory_samples,
                pause_samples,
            );

            let win = self.plas.burst_window() * self.gate_gain;
            last_env = win;
            let sample = (f64::from(self.noise_buf[idx]) * win) as f32;
            self.left_buf[idx] = sample;
            self.right_buf[idx] = sample;

            self.plas.advance_burst();
            phase_rad = wrap_tau(phase_rad + omega_rad_s * dt_sample);
        }
        (last_ear_phase, last_env)
    }

    /// Render the theta-locked gamma envelope; return the last blended theta phase and envelope.
    fn render_theta_gamma_pac(
        &mut self,
        frames: usize,
        view: &QuantumSensorView,
        admitted: bool,
    ) -> (f64, f64) {
        let dt_sample = 1.0 / f64::from(self.sample_rate);
        let total_lat_s = view.total_latency_ms * 1.0e-3;
        let target_gate = if admitted { 1.0 } else { 0.0 };
        let omega_rad_s = view.omega_rad_s;
        let mut phase_rad = view.phase_rad;
        let mut last_ear_phase = wrap_tau(phase_rad + omega_rad_s * total_lat_s);
        let mut last_env = 0.0_f64;

        let _ = self.tonal_stream.set_frequencies_and_amplitude(
            self.pac.carrier_hz,
            self.pac.carrier_hz + self.pac.gamma_beat_hz,
            self.pac.gamma_beat_hz,
            self.pac.base_amplitude,
        );
        let _ = self
            .tonal_stream
            .generate_into(&mut self.left_buf[..frames], &mut self.right_buf[..frames]);

        // Blend forward-projected EEG theta phase with the CompiledKuramotoV1 oscillator
        // declared as OscillatorRole::Theta, weighted by estimator quality for flywheel
        // continuity across packet boundaries. When the role is absent, the route refusal
        // already holds the gate at 0.0 (MissingOscillatorRole) and output slews to silence.
        let kuramoto_theta = self
            .theta_node_idx
            .and_then(|idx| self.kuramoto.phases().get(idx).copied())
            .unwrap_or(0.0);

        for idx in 0..frames {
            self.slew_gate(target_gate);
            let sensor_ear = wrap_tau(phase_rad + omega_rad_s * total_lat_s);
            let (ss, cs) = libm::sincos(sensor_ear);
            let (sk, ck) = libm::sincos(kuramoto_theta + omega_rad_s * (idx as f64) * dt_sample);
            let w_s = view.quality.clamp(0.0, 1.0);
            let blended_theta = wrap_tau(libm::atan2(
                w_s * ss + (1.0 - w_s) * sk,
                w_s * cs + (1.0 - w_s) * ck,
            ));
            last_ear_phase = blended_theta;

            let half_cos = 0.5 * (1.0 + libm::cos(blended_theta - self.pac.target_theta_phase_rad));
            let pac_bell = half_cos * half_cos;
            let mod_env = ((1.0 - self.pac.modulation_depth)
                + self.pac.modulation_depth * pac_bell)
                * self.gate_gain;
            last_env = mod_env;
            self.left_buf[idx] = (f64::from(self.left_buf[idx]) * mod_env) as f32;
            self.right_buf[idx] = (f64::from(self.right_buf[idx]) * mod_env) as f32;
            phase_rad = wrap_tau(phase_rad + omega_rad_s * dt_sample);
        }
        (last_ear_phase, last_env)
    }

    /// Render the `0.1 Hz` baroreflex carrier and breath-shaped bed; return the last phase and envelope.
    fn render_rsa_baroreflex(
        &mut self,
        frames: usize,
        view: &QuantumSensorView,
        admitted: bool,
    ) -> (f64, f64) {
        let dt_sample = 1.0 / f64::from(self.sample_rate);
        let total_lat_s = view.total_latency_ms * 1.0e-3;
        let target_gate = if admitted { 1.0 } else { 0.0 };
        let mut last_ear_phase = wrap_tau(view.phase_rad + view.omega_rad_s * total_lat_s);
        let mut last_env = 0.0_f64;

        let breath_omega = rsa_breath_omega(view.omega_rad_s);
        let start_phase = self.rsa_start_phase(view, breath_omega, total_lat_s);
        let mid_phase = wrap_tau(start_phase + 0.5 * (frames as f64) * breath_omega * dt_sample);
        let carrier = self.rsa.base_carrier_hz
            + self.rsa.carrier_excursion_hz
                * libm::cos(mid_phase - self.rsa.target_baroreflex_phase_rad);
        let _ = self.tonal_stream.set_frequencies_and_amplitude(
            carrier,
            carrier + self.rsa.binaural_beat_hz,
            self.rsa.binaural_beat_hz,
            self.rsa.tonal_amplitude,
        );
        let _ = self
            .tonal_stream
            .generate_into(&mut self.left_buf[..frames], &mut self.right_buf[..frames]);
        let _ = self.noise_stream.set_amplitude(self.rsa.pink_bed_amplitude);
        let _ = self
            .noise_stream
            .generate_into(&mut self.noise_buf[..frames]);

        let mut rsa_phase = start_phase;
        for idx in 0..frames {
            self.slew_gate(target_gate);
            last_ear_phase = rsa_phase;
            let breath_wave =
                0.55 + 0.45 * libm::cos(rsa_phase - self.rsa.target_baroreflex_phase_rad);
            let env = breath_wave * self.gate_gain;
            last_env = env;
            let bed = f64::from(self.noise_buf[idx]) * env;
            self.left_buf[idx] = (f64::from(self.left_buf[idx]) * env + bed) as f32;
            self.right_buf[idx] = (f64::from(self.right_buf[idx]) * env + bed) as f32;
            rsa_phase = wrap_tau(rsa_phase + breath_omega * dt_sample);
        }
        (last_ear_phase, last_env)
    }

    /// Return the baroreflex pacing phase at the start of the quantum.
    ///
    /// Converts cardiac beat rate (~1 Hz IBI) or a direct 0.1 Hz respiratory wave into
    /// 0.1 Hz baroreflex pacing phase. When driven by cardiac RR intervals (~0.8-1.5 Hz),
    /// live deviation from the measured running mean RR baseline folds onto the
    /// 6-breaths/min (0.10 Hz) Vaschillo resonance coupled to the oscillator declared as
    /// OscillatorRole::Respiratory.
    fn rsa_start_phase(
        &self,
        view: &QuantumSensorView,
        breath_omega: f64,
        total_lat_s: f64,
    ) -> f64 {
        let kuramoto_rsa = self
            .rsa_node_idx
            .and_then(|idx| self.kuramoto.phases().get(idx).copied())
            .unwrap_or(0.0);
        if view.omega_rad_s > TAU * 0.35 {
            // Couple live cardiac IBI variability (deviation from measured RR baseline
            // on the active RSA slot) into the Kuramoto respiratory oscillator phase.
            let active_rsa_slot = if self.slot_projections[2].is_some() {
                2
            } else {
                3
            };
            let baseline_ms = self.rr_baselines[active_rsa_slot]
                .baseline_ms()
                .unwrap_or(view.amplitude);
            let rr_dev_rad = ((view.amplitude - baseline_ms) / 250.0).clamp(-1.0, 1.0) * 0.5;
            wrap_tau(kuramoto_rsa + rr_dev_rad)
        } else {
            wrap_tau(view.phase_rad + breath_omega * total_lat_s)
        }
    }

    /// Advance projected phase state across the rendered quantum.
    ///
    /// Every initialised SSPE slot and the active slot projection move on, so mode switches
    /// and inter-packet gaps remain time-consistent without stale variance forecasts.
    fn advance_projected_phases(&mut self, quantum_s: f64) {
        for slot in 0..MAX_REALTIME_SLOTS {
            if self.sspe_slots[slot].is_some() {
                self.sspe_elapsed_s[slot] += quantum_s;
            }
        }
        let primary_slot = self.mode.primary_slot();
        if let Some(ref mut p) = self.slot_projections[primary_slot] {
            p.phase_rad = wrap_tau(p.phase_rad + p.omega_rad_s * quantum_s);
        } else if self.mode == ClosedLoopActuationMode::RsaBaroreflex
            && let Some(ref mut p) = self.slot_projections[3]
        {
            p.phase_rad = wrap_tau(p.phase_rad + p.omega_rad_s * quantum_s);
        }
    }

    /// Co-evolve the internal `CompiledKuramotoV1` twin across the quantum duration.
    fn coevolve_kuramoto(&mut self, quantum_s: f64, last_env: f64) {
        if !self.kuramoto.program().stimulus_channels.is_empty() {
            let n_stim = self.kuramoto.program().stimulus_channels.len();
            self.stim_drive_scratch[0] = last_env.clamp(0.0, 1.0);
            for d in self.stim_drive_scratch.iter_mut().take(n_stim).skip(1) {
                *d = 0.0;
            }
            let _ = self
                .kuramoto
                .set_stimulus_drives(&self.stim_drive_scratch[..n_stim]);
        }
        const MAX_KURAMOTO_STEPS_PER_QUANTUM: usize = 256;
        let dt_k = self.kuramoto.program().dt_s;
        if dt_k.is_finite() && dt_k > 0.0 {
            self.kuramoto_accum_s += quantum_s;
            let mut guard = 0_usize;
            while self.kuramoto_accum_s >= dt_k && guard < MAX_KURAMOTO_STEPS_PER_QUANTUM {
                self.kuramoto.step_once();
                self.kuramoto_accum_s -= dt_k;
                guard += 1;
            }
            if !self.kuramoto_accum_s.is_finite() {
                self.kuramoto_accum_s = 0.0;
            } else if self.kuramoto_accum_s >= dt_k {
                // Drain excess backlog past the per-quantum step cap while keeping the
                // sub-step remainder in [0, dt_k) so lag never accumulates permanently.
                self.kuramoto_accum_s = libm::fmod(self.kuramoto_accum_s, dt_k);
                if self.kuramoto_accum_s < 0.0 {
                    self.kuramoto_accum_s = 0.0;
                }
            }
        }
    }

    /// Scale the rendered quantum by the safety supervisor's audio scale.
    ///
    /// A refused clock is not ignored: this quantum plays at scale 0.
    fn apply_safety_scale(&mut self, frames: usize, host_now_ms: f64) {
        let audio_scale = self
            .safety
            .advance(host_now_ms)
            .map(|scales| scales.audio as f32)
            .unwrap_or(0.0);
        if audio_scale < 1.0 {
            for sample in &mut self.left_buf[..frames] {
                *sample *= audio_scale;
            }
            for sample in &mut self.right_buf[..frames] {
                *sample *= audio_scale;
            }
        }
    }

    /// Return the rhythm frequency reported in telemetry: 0.10 Hz pacing for cardiac-driven
    /// or silent baroreflex coupling, otherwise the sensor rhythm.
    fn effective_rhythm_hz(&self, omega_rad_s: f64) -> f64 {
        if self.mode == ClosedLoopActuationMode::RsaBaroreflex
            && (omega_rad_s == 0.0 || omega_rad_s > TAU * 0.35)
        {
            0.10
        } else {
            omega_rad_s / TAU
        }
    }

    /// Evaluate one sensor tick. `None` fields are missing. A present non-finite value trips.
    pub fn evaluate_safety(
        &mut self,
        ts_ms: f64,
        observation: crate::safety_supervisor::SafetyObservation,
    ) -> Result<crate::safety_supervisor::SafetyActuatorScales, &'static str> {
        self.safety.evaluate(ts_ms, observation)
    }

    /// Immediate optical cutoff. Audio and haptic start the grounding ramp.
    pub fn manual_safety_stop(
        &mut self,
        ts_ms: f64,
    ) -> Result<crate::safety_supervisor::SafetyActuatorScales, &'static str> {
        self.safety.manual_stop(ts_ms)
    }

    /// Resume only after the grounding ramp has finished.
    pub fn confirm_safety_resume(
        &mut self,
        confirmed: bool,
        ts_ms: f64,
    ) -> Result<crate::safety_supervisor::SafetyResumeDecision, &'static str> {
        self.safety.confirm_resume(confirmed, ts_ms)
    }

    /// Replace the heart-rate comfort floor and ceiling.
    pub fn set_safety_hr_bounds(
        &mut self,
        hr_min_bpm: f64,
        hr_max_bpm: f64,
    ) -> Result<(), &'static str> {
        self.safety.set_hr_bounds(hr_min_bpm, hr_max_bpm)
    }

    /// Replace comfort bounds used by the next evaluation.
    pub fn set_safety_config(
        &mut self,
        config: crate::safety_supervisor::SafetySupervisorConfig,
    ) -> Result<(), &'static str> {
        self.safety.set_config(config)
    }

    /// Optical, audio, and haptic scales.
    #[must_use]
    pub fn safety_scales(&self) -> crate::safety_supervisor::SafetyActuatorScales {
        self.safety.scales()
    }

    /// Supervisor state.
    #[must_use]
    pub fn safety_state(&self) -> crate::safety_supervisor::SafetySupervisorState {
        self.safety.state()
    }

    /// State in the low byte and trigger reason in the next byte.
    ///
    /// The worklet flight ring hashes these with the scales. The layout matches
    /// `canonical_flight_entry_hash`.
    #[must_use]
    pub fn safety_record_code(&self) -> u32 {
        (self.safety.state() as u32) | ((self.safety.reason() as u32) << 8)
    }

    /// Flight entries the running engine recorded.
    #[cfg(not(target_arch = "wasm32"))]
    #[must_use]
    pub fn safety_flight_records(
        &self,
    ) -> &std::collections::VecDeque<crate::safety_supervisor::SafetyFlightRecordEntry> {
        self.safety.flight_records()
    }

    /// Erase the flight ring this engine wrote.
    pub fn erase_safety_flight_records(&mut self) {
        self.safety.erase_flight_records();
    }

    /// Borrow the left-channel PCM slice produced by the most recent [`Self::render_quantum`] call.
    #[must_use]
    pub fn left_output(&self, frames: usize) -> &[f32] {
        &self.left_buf[..frames.min(self.left_buf.len())]
    }

    /// Borrow the right-channel PCM slice produced by the most recent [`Self::render_quantum`] call.
    #[must_use]
    pub fn right_output(&self, frames: usize) -> &[f32] {
        &self.right_buf[..frames.min(self.right_buf.len())]
    }

    /// Return the raw pointer to the preallocated left output buffer (`MAX_WORKLET_QUANTUM_FRAMES`).
    #[must_use]
    pub fn left_output_ptr(&self) -> *const f32 {
        self.left_buf.as_ptr()
    }

    /// Return the raw pointer to the preallocated right output buffer (`MAX_WORKLET_QUANTUM_FRAMES`).
    #[must_use]
    pub fn right_output_ptr(&self) -> *const f32 {
        self.right_buf.as_ptr()
    }

    /// Borrow the 16-element real-time telemetry vector updated at the end of each quantum.
    #[must_use]
    pub const fn telemetry(&self) -> &[f64; CLOSEDLOOP_TELEMETRY_LEN] {
        &self.telemetry
    }

    /// Return the raw pointer to the 16-element `f64` telemetry vector.
    #[must_use]
    pub fn telemetry_ptr(&self) -> *const f64 {
        self.telemetry.as_ptr()
    }

    #[inline]
    fn slew_gate(&mut self, target: f64) {
        if self.gate_gain < target {
            self.gate_gain = (self.gate_gain + self.gate_slew_step).min(target);
        } else if self.gate_gain > target {
            self.gate_gain = (self.gate_gain - self.gate_slew_step).max(target);
        }
    }

    fn active_projection_for_mode(&self) -> Option<RealtimeChannelProjection> {
        match self.mode {
            ClosedLoopActuationMode::SwsPlas => self.slot_projections[0],
            ClosedLoopActuationMode::ThetaGammaPac => self.slot_projections[1],
            ClosedLoopActuationMode::RsaBaroreflex => {
                self.slot_projections[2].or(self.slot_projections[3])
            }
        }
    }

    fn refresh_telemetry(
        &mut self,
        trust: TrustAdmissionCode,
        tier: SensorRoutingTier,
        refusal: RouteRefusalCode,
        ear_phase_rad: f64,
        total_latency_ms: f64,
        envelope_gain: f64,
    ) {
        let tier_code = match tier {
            SensorRoutingTier::Inactive => 0.0,
            SensorRoutingTier::Tier1SubCyclePhaseLock => 1.0,
            SensorRoutingTier::Tier2MacroControl => 2.0,
        };
        let sensor_phase = self
            .active_projection_for_mode()
            .map(|p| p.phase_rad)
            .unwrap_or(0.0);
        let (r_target, _) = self.kuramoto.target_order_parameter();

        self.telemetry[0] = (self.mode as u32) as f64;
        self.telemetry[1] = (trust as u32) as f64;
        self.telemetry[2] = tier_code;
        self.telemetry[3] = (refusal as u32) as f64;
        self.telemetry[4] = sensor_phase;
        self.telemetry[5] = ear_phase_rad;
        self.telemetry[8] = r_target;
        self.telemetry[9] = total_latency_ms;
        self.telemetry[10] = self.last_actuation_latency_ms;
        self.telemetry[11] = self.plas.burst_count as f64;
        self.telemetry[12] = envelope_gain;
        self.telemetry[14] = self.rendered_frames as f64;
        self.telemetry[15] = self.ingested_packets as f64;
    }
}

/// Sensor readout for one render quantum: the active projection, or the SSPE forecast that
/// overrides it, with the total sensor-to-ear latency.
#[derive(Debug, Clone, Copy)]
struct QuantumSensorView {
    tier: SensorRoutingTier,
    has_projection: bool,
    phase_rad: f64,
    omega_rad_s: f64,
    amplitude: f64,
    quality: f64,
    delta_phi_rad: f64,
    total_latency_ms: f64,
}

/// Return whether the sensor tier can drive `mode`: Tier-1 for the cortical modes, and
/// Tier-1 or Tier-2 for baroreflex pacing.
fn sensor_tier_drives_mode(mode: ClosedLoopActuationMode, tier: SensorRoutingTier) -> bool {
    match mode {
        ClosedLoopActuationMode::SwsPlas | ClosedLoopActuationMode::ThetaGammaPac => {
            tier == SensorRoutingTier::Tier1SubCyclePhaseLock
        }
        ClosedLoopActuationMode::RsaBaroreflex => {
            matches!(
                tier,
                SensorRoutingTier::Tier1SubCyclePhaseLock | SensorRoutingTier::Tier2MacroControl
            )
        }
    }
}

/// Return the breathing rate to pace in rad/s: 0.10 Hz when the slot carries a cardiac rhythm
/// (above 0.35 Hz) or none, otherwise the measured respiratory rhythm.
fn rsa_breath_omega(omega_rad_s: f64) -> f64 {
    if omega_rad_s > TAU * 0.35 {
        TAU * 0.10
    } else if omega_rad_s > 0.0 {
        omega_rad_s
    } else {
        TAU * 0.10
    }
}

#[inline]
fn target_theta_rad_ok(val: f64) -> bool {
    val.is_finite()
}

#[cfg(test)]
mod tests {
    use super::*;
    use fluctara_physics::{
        COMPILED_KURAMOTO_MODEL_NAME, COMPILED_KURAMOTO_MODEL_VERSION, COMPILED_KURAMOTO_SCHEMA_V1,
        CompiledKuramotoProgramV1, CompiledObjectiveKind, PrcKind,
    };

    /// A host's gate that opens after one second of any rhythm, for tests of what follows the gate.
    fn one_second_gate(sample_rate_hz: f64) -> SleepCueGateConfig {
        SleepCueGateConfig {
            min_sustained_n2_n3_seconds: 1.0,
            arousal_cooldown_seconds: 1.0,
            min_delta_total_ratio: 0.1,
            min_slow_wave_rms_uv: 0.0,
            min_arousal_rms_uv: 1.0e9,
            ..SleepCueGateConfig::default_for_rate(sample_rate_hz)
        }
    }

    /// Stream `seconds` of a 0.85 Hz, 60 uV slow wave from `start_s` in 100 ms packets, rendering
    /// each packet's audio; return the burst count after the last quantum.
    fn stream_slow_wave(
        engine: &mut ClosedLoopAudioEngine,
        sample_rate_hz: f64,
        start_s: usize,
        seconds: usize,
    ) -> u64 {
        let per_packet = (sample_rate_hz / 10.0).round() as usize;
        for packet in start_s * 10..(start_s + seconds) * 10 {
            let now_ms = packet as f64 * 100.0;
            let eeg: Vec<f64> = (0..per_packet)
                .map(|k| {
                    let t = (packet * per_packet + k) as f64 / sample_rate_hz;
                    60.0 * libm::cos(TAU * 0.85 * t)
                })
                .collect();
            engine
                .ingest_samples(
                    0,
                    &eeg,
                    sample_rate_hz,
                    500_000,
                    RealtimeQualityFlag::Normal,
                    now_ms,
                )
                .expect("slow-wave packet");
            for quantum in 0..40 {
                engine
                    .render_quantum(120, now_ms + f64::from(quantum) * 2.5)
                    .expect("quantum");
            }
        }
        engine.telemetry()[11] as u64
    }

    /// Return the refusal code of the last rendered quantum.
    fn refusal_code(engine: &ClosedLoopAudioEngine) -> u32 {
        engine.telemetry()[3] as u32
    }

    #[test]
    fn slow_wave_cues_wait_for_the_default_gate_when_the_host_configures_none() {
        let mut engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        engine
            .set_route_profile(AudioRouteLatencyProfile::measured(6.0, false))
            .expect("route");

        // Before the first packet there is no gate, and no gate refuses the cues.
        engine.render_quantum(128, 0.0).expect("quantum");
        assert_eq!(engine.sleep_gate_snapshot(), None);
        assert_eq!(
            refusal_code(&engine),
            RouteRefusalCode::SleepGateVetoed as u32
        );

        assert_eq!(stream_slow_wave(&mut engine, 250.0, 0, 59), 0);
        assert_eq!(
            refusal_code(&engine),
            RouteRefusalCode::SleepGateVetoed as u32
        );
        let bursts = stream_slow_wave(&mut engine, 250.0, 59, 16);
        assert!(bursts >= 2, "verified N3 must admit cues, got {bursts}");
        assert_eq!(refusal_code(&engine), RouteRefusalCode::None as u32);

        // The default gate vetoes movement like a configured one.
        let moved = engine.observe_sleep_imu_motion(0.5).expect("default gate");
        assert!(!moved.cues_admitted);
        assert_eq!(stream_slow_wave(&mut engine, 250.0, 75, 60), bursts);
    }

    #[test]
    fn the_default_gate_follows_the_packet_rate_and_only_guards_slow_wave_cues() {
        let mut engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        engine
            .set_route_profile(AudioRouteLatencyProfile::measured(6.0, false))
            .expect("route");
        stream_slow_wave(&mut engine, 250.0, 0, 65);
        let open = engine.sleep_gate_snapshot().expect("default gate");
        assert!(open.cues_admitted);

        // A new rate starts a new gate, so the entry begins again.
        stream_slow_wave(&mut engine, 500.0, 65, 1);
        let restarted = engine.sleep_gate_snapshot().expect("default gate");
        assert!(!restarted.cues_admitted);
        assert!(restarted.sustained_n2_n3_s <= 1.0);

        // A rate the gate cannot filter leaves no gate and no cues, yet the packet is taken.
        stream_slow_wave(&mut engine, 50.0, 66, 1);
        assert_eq!(engine.sleep_gate_snapshot(), None);
        assert_eq!(
            refusal_code(&engine),
            RouteRefusalCode::SleepGateVetoed as u32
        );

        // The other modes have no sleep gate, and slot 0 attaches none for them.
        engine
            .set_mode(ClosedLoopActuationMode::RsaBaroreflex)
            .expect("mode");
        stream_slow_wave(&mut engine, 250.0, 67, 1);
        assert_eq!(engine.sleep_gate_snapshot(), None);
        assert_ne!(
            refusal_code(&engine),
            RouteRefusalCode::SleepGateVetoed as u32
        );
    }

    #[test]
    fn an_interrupted_recording_begins_the_sleep_entry_again() {
        type Interruption = fn(&mut ClosedLoopAudioEngine);
        let interruptions: [(&str, Interruption); 4] = [
            ("only another sensor goes on", |engine| {
                let bursts = engine.telemetry()[11];
                for packet in 80..110 {
                    let now_ms = f64::from(packet) * 100.0;
                    engine
                        .ingest_samples(
                            1,
                            &[1.0; 25],
                            250.0,
                            500_000,
                            RealtimeQualityFlag::Normal,
                            now_ms,
                        )
                        .expect("theta packet");
                    engine.render_quantum(128, now_ms).expect("quantum");
                }
                assert_eq!(
                    refusal_code(engine),
                    RouteRefusalCode::SleepGateVetoed as u32
                );
                assert!(engine.telemetry()[11] <= bursts + 2.0);
            }),
            ("sensor unplugged", |engine| engine.unplug_sensor_slot(0)),
            ("packets lost", |engine| {
                engine.report_ring_overflow(1, 8_000.0);
                engine.reset_trust();
            }),
            ("three seconds without a packet", |engine| {
                stream_slow_wave(engine, 250.0, 11, 1);
            }),
        ];
        for (label, interrupt) in interruptions {
            let mut engine = ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas)
                .expect("engine");
            engine
                .set_route_profile(AudioRouteLatencyProfile::measured(6.0, false))
                .expect("route");
            engine
                .configure_sleep_gate(SleepCueGateConfig {
                    arousal_cooldown_seconds: 2.0,
                    ..one_second_gate(250.0)
                })
                .expect("gate");
            stream_slow_wave(&mut engine, 250.0, 0, 8);
            let before = engine.sleep_gate_snapshot().expect("gate");
            assert!(before.cues_admitted, "{label}");

            // A reset of a trust gate that is not latched is no interruption.
            engine.reset_trust();
            assert_eq!(engine.sleep_gate_snapshot(), Some(before), "{label}");

            interrupt(&mut engine);
            let after = engine.sleep_gate_snapshot().expect("gate");
            assert!(!after.cues_admitted, "{label}");
            assert_eq!(after.sustained_n2_n3_s, 0.0, "{label}");
            assert_eq!(
                after.arousal_veto_count,
                before.arousal_veto_count + 1,
                "{label}"
            );
        }
    }

    #[test]
    fn detaching_the_configured_gate_returns_to_the_default_gate() {
        let mut engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        engine
            .set_route_profile(AudioRouteLatencyProfile::measured(6.0, false))
            .expect("route");
        engine
            .configure_sleep_gate(one_second_gate(250.0))
            .expect("gate");
        let bursts = stream_slow_wave(&mut engine, 250.0, 0, 8);
        assert!(bursts >= 2, "the configured gate must open, got {bursts}");

        engine.disable_sleep_gate();
        assert_eq!(engine.sleep_gate_snapshot(), None);
        assert_eq!(stream_slow_wave(&mut engine, 250.0, 8, 30), bursts);
        let default_gate = engine.sleep_gate_snapshot().expect("default gate");
        assert!(!default_gate.cues_admitted);
        assert_eq!(
            refusal_code(&engine),
            RouteRefusalCode::SleepGateVetoed as u32
        );
    }

    #[test]
    fn sws_plas_fires_two_pulse_upstate_bursts_and_enforces_refractory_pause() {
        let mut engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        engine
            .set_route_profile(AudioRouteLatencyProfile::measured(6.0, false))
            .expect("route");
        engine
            .configure_sleep_gate(one_second_gate(250.0))
            .expect("gate");

        // Stream 8 seconds of 0.85 Hz 60 uV slow-oscillation EEG at 250 Hz in 25-sample (100 ms) chunks,
        // rendering matching 4800-frame (100 ms) audio blocks in 128-frame worklet quanta.
        let fs_eeg = 250.0_f64;
        let mut sample_idx = 0_usize;
        let mut now_ms = 0.0_f64;
        let mut max_pcm = 0.0_f32;

        for _chunk in 0..80 {
            let eeg: Vec<f64> = (0..25)
                .map(|k| {
                    let t = ((sample_idx + k) as f64) / fs_eeg;
                    60.0 * libm::cos(TAU * 0.85 * t)
                })
                .collect();
            sample_idx += 25;
            let proj = engine
                .ingest_samples(
                    0,
                    &eeg,
                    fs_eeg,
                    500_000,
                    RealtimeQualityFlag::Normal,
                    now_ms,
                )
                .expect("ingest so");
            assert!(proj.amplitude >= 0.0);

            let mut remaining = 4_800_usize;
            while remaining > 0 {
                let q = remaining.min(128);
                engine.render_quantum(q, now_ms).expect("render");
                for &s in engine.left_output(q) {
                    max_pcm = max_pcm.max(s.abs());
                }
                now_ms += (q as f64) * 1_000.0 / 48_000.0;
                remaining -= q;
            }
        }

        let bursts = engine.telemetry()[11] as u64;
        assert!(
            (2..=5).contains(&bursts),
            "expected Ngo two-pulse train with pause over 8 s, got {bursts} bursts"
        );
        assert!(max_pcm > 0.02, "expected audible pink-noise PLAS burst");
        assert_eq!(engine.telemetry()[3] as u32, RouteRefusalCode::None as u32);
        assert!(
            engine.telemetry()[10] < 5.0,
            "quantum actuation latency must be < 5 ms"
        );
    }

    #[test]
    fn tier1_modes_refuse_bluetooth_a2dp_and_over_40ms_latency_while_rsa_admits() {
        let mut engine = ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::ThetaGammaPac)
            .expect("engine");

        // Warm up 6 Hz theta EEG at 250 Hz.
        let theta: Vec<f64> = (0..250)
            .map(|n| 35.0 * libm::cos(TAU * 6.0 * (n as f64) / 250.0))
            .collect();
        engine
            .ingest_samples(
                1,
                &theta,
                250.0,
                500_000,
                RealtimeQualityFlag::Normal,
                100.0,
            )
            .expect("theta ingest");

        // 0. Default unmeasured route is refused on ThetaGammaPac -> strict silence.
        engine
            .render_quantum(128, 100.5)
            .expect("render unmeasured");
        assert_eq!(
            engine.telemetry()[3] as u32,
            RouteRefusalCode::RouteLatencyUnmeasured as u32
        );
        assert!(engine.left_output(128).iter().all(|&s| s == 0.0));

        // 1. Bluetooth A2DP refused on ThetaGammaPac -> slews/stays at 0 output.
        engine
            .set_route_profile(AudioRouteLatencyProfile::measured(15.0, true))
            .expect("a2dp profile");
        engine.render_quantum(128, 101.0).expect("render a2dp");
        assert_eq!(
            engine.telemetry()[3] as u32,
            RouteRefusalCode::BluetoothA2dpRefused as u32
        );
        assert!(engine.left_output(128).iter().all(|&s| s == 0.0));

        // 2. Wired route with > 40 ms total latency (4 ms sensor + 38 ms output = 42 ms) refused.
        engine
            .set_route_profile(AudioRouteLatencyProfile::measured(38.0, false))
            .expect("high latency profile");
        engine.render_quantum(128, 103.0).expect("render >40ms");
        assert_eq!(
            engine.telemetry()[3] as u32,
            RouteRefusalCode::TotalLatencyExceeded40Ms as u32
        );

        // 3. Wired route with 8 ms measured output latency (12 ms total <= 40 ms) admits ThetaGammaPac!
        engine
            .set_route_profile(AudioRouteLatencyProfile::measured(8.0, false))
            .expect("wired low-latency profile");
        for step in 0..6 {
            engine
                .render_quantum(128, 105.0 + (step as f64) * 2.66)
                .expect("render wired pac");
        }
        assert_eq!(engine.telemetry()[3] as u32, RouteRefusalCode::None as u32);
        assert!(engine.left_output(128).iter().any(|&s| s.abs() > 0.01));
        assert!(
            engine
                .left_output(128)
                .iter()
                .zip(engine.right_output(128))
                .any(|(l, r)| (l - r).abs() > 1.0e-3),
            "dichotic 40 Hz binaural offset must preserve distinct L/R channels"
        );

        // 4. Switching to 0.1 Hz RSA Baroreflex admits even on A2DP wireless or unmeasured routes.
        engine
            .set_mode(ClosedLoopActuationMode::RsaBaroreflex)
            .expect("rsa role present in default 4-node network");
        engine
            .set_route_profile(AudioRouteLatencyProfile::unmeasured(true))
            .expect("a2dp rsa");
        engine
            .ingest_samples(
                2,
                &[980.0, 1010.0, 995.0],
                1.0,
                2_000_000,
                RealtimeQualityFlag::Normal,
                120.0,
            )
            .expect("rsa ibi");
        engine.render_quantum(128, 122.0).expect("render rsa");
        assert_eq!(engine.telemetry()[3] as u32, RouteRefusalCode::None as u32);
        assert!(engine.left_output(128).iter().any(|&s| s.abs() > 0.01));
    }

    #[test]
    fn trust_gate_holds_and_latches_off_until_explicit_reset() {
        let mut engine = ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::RsaBaroreflex)
            .expect("engine");
        // Before any frame: Hold, silent.
        engine.render_quantum(128, 0.0).expect("initial hold");
        assert_eq!(
            engine.telemetry()[1] as u32,
            TrustAdmissionCode::Hold as u32
        );
        assert!(engine.left_output(128).iter().all(|&s| s == 0.0));

        // Admit valid IBI packet.
        engine
            .ingest_samples(
                2,
                &[1000.0, 1005.0],
                1.0,
                0,
                RealtimeQualityFlag::Normal,
                10.0,
            )
            .expect("admit");
        engine.render_quantum(128, 12.0).expect("admitted render");
        assert_eq!(
            engine.telemetry()[1] as u32,
            TrustAdmissionCode::Admit as u32
        );

        // 4 consecutive Warning packets -> latches OFF (> max_consecutive_untrusted = 3).
        for k in 0..4 {
            engine
                .ingest_samples(
                    2,
                    &[1000.0],
                    1.0,
                    0,
                    RealtimeQualityFlag::Warning,
                    20.0 + (k as f64),
                )
                .expect("warn");
        }
        // Even a Normal packet stays OFF until reset_trust()!
        engine
            .ingest_samples(2, &[1000.0], 1.0, 0, RealtimeQualityFlag::Normal, 30.0)
            .expect("still off");
        engine.render_quantum(128, 31.0).expect("render while off");
        assert_eq!(engine.telemetry()[1] as u32, TrustAdmissionCode::Off as u32);

        engine.reset_trust();
        engine
            .ingest_samples(
                2,
                &[1000.0, 990.0],
                1.0,
                0,
                RealtimeQualityFlag::Normal,
                40.0,
            )
            .expect("recovered");
        engine.render_quantum(128, 41.0).expect("render recovered");
        assert_eq!(
            engine.telemetry()[1] as u32,
            TrustAdmissionCode::Admit as u32
        );

        // Staleness > 2000 ms also latches OFF.
        engine.render_quantum(128, 2_500.0).expect("stale off");
        assert_eq!(engine.telemetry()[1] as u32, TrustAdmissionCode::Off as u32);
    }

    #[test]
    fn parameter_validation_unplug_and_program_loader_behave_atomically() {
        let mut engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        assert!(ClosedLoopAudioEngine::new(4_000, ClosedLoopActuationMode::SwsPlas).is_err());
        assert!(
            engine
                .render_quantum(MAX_WORKLET_QUANTUM_FRAMES + 1, 0.0)
                .is_err()
        );
        assert!(engine.set_plas_thresholds(f64::NAN, 15.0).is_err());
        assert!(engine.set_plas_thresholds(0.0, -1.0).is_err());
        engine.set_plas_thresholds(0.2, 10.0).expect("plas ok");
        assert!(engine.set_pac_parameters(f64::INFINITY, 0.5).is_err());
        assert!(engine.set_pac_parameters(0.0, 1.5).is_err());
        engine.set_pac_parameters(PI, 0.7).expect("pac ok");
        assert!(
            engine
                .set_route_profile(AudioRouteLatencyProfile::measured(-1.0, false))
                .is_err()
        );
        assert!(engine.load_compiled_program_json("{not-json}").is_err());

        engine
            .configure_sensor_slot(
                0,
                SensorSlotConfig {
                    mode: PhaseEstimatorMode::CausalQuadraturePll,
                    center_hz: 1.0,
                    transport_latency_s: 0.005,
                    transport_jitter_s: 0.001,
                    kuramoto_obs_idx: Some(0),
                    unit_is_seconds: false,
                },
            )
            .expect("slot reconfig");
        engine.unplug_sensor_slot(0);
        engine.reset();
        assert_eq!(engine.telemetry()[14], 0.0);
        assert_eq!(
            ClosedLoopActuationMode::from_code(0),
            Some(ClosedLoopActuationMode::SwsPlas)
        );
        assert_eq!(ClosedLoopActuationMode::from_code(9), None);
    }

    #[test]
    fn ring_overflow_delta_latches_trust_gate_off_and_slews_output_to_silence() {
        let mut engine = ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::ThetaGammaPac)
            .expect("engine");
        engine
            .set_route_profile(AudioRouteLatencyProfile::measured(8.0, false))
            .expect("measured wired route");

        // Zero overflow delta before any packet returns Hold (silence semantics).
        assert_eq!(
            engine.report_ring_overflow(0, 0.0),
            TrustAdmissionCode::Hold
        );
        assert_eq!(engine.ring_overflow_slots(), 0);

        let theta: Vec<f64> = (0..125)
            .map(|n| 35.0 * libm::cos(TAU * 6.0 * (n as f64) / 250.0))
            .collect();
        engine
            .ingest_samples(1, &theta, 250.0, 500_000, RealtimeQualityFlag::Normal, 10.0)
            .expect("admit theta");
        for step in 0..8 {
            engine
                .render_quantum(128, 12.0 + (step as f64) * 2.66)
                .expect("admitted pac");
        }
        assert_eq!(
            engine.telemetry()[1] as u32,
            TrustAdmissionCode::Admit as u32
        );
        assert!(engine.left_output(128).iter().any(|&s| s.abs() > 0.01));

        // Zero overflow delta carries no frame: returns Hold while fresh and leaves telemetry[1] intact.
        assert_eq!(
            engine.report_ring_overflow(0, 35.0),
            TrustAdmissionCode::Hold
        );
        assert_eq!(
            engine.telemetry()[1] as u32,
            TrustAdmissionCode::Admit as u32
        );

        // Zero overflow delta on a stale gate latches Off and updates telemetry[1] immediately.
        let mut stale_engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::ThetaGammaPac)
                .expect("stale engine");
        stale_engine
            .set_route_profile(AudioRouteLatencyProfile::measured(8.0, false))
            .expect("measured");
        stale_engine
            .ingest_samples(1, &theta, 250.0, 500_000, RealtimeQualityFlag::Normal, 10.0)
            .expect("admit stale");
        stale_engine.render_quantum(128, 12.0).expect("render");
        assert_eq!(
            stale_engine.report_ring_overflow(0, 20_010.0),
            TrustAdmissionCode::Off
        );
        assert_eq!(
            stale_engine.telemetry()[1] as u32,
            TrustAdmissionCode::Off as u32
        );

        // Positive overflow delta immediately latches Off and records dropped slots.
        assert_eq!(
            engine.report_ring_overflow(3, 36.0),
            TrustAdmissionCode::Off
        );
        assert_eq!(engine.ring_overflow_slots(), 3);
        assert_eq!(engine.telemetry()[1] as u32, TrustAdmissionCode::Off as u32);

        // Zero delta while already latched stays Off; subsequent Normal packets stay latched Off.
        assert_eq!(
            engine.report_ring_overflow(0, 37.0),
            TrustAdmissionCode::Off
        );
        engine
            .ingest_samples(
                1,
                &theta[..10],
                250.0,
                500_000,
                RealtimeQualityFlag::Normal,
                40.0,
            )
            .expect("normal after overflow");
        // Render 8 quanta (~21.3 ms > 12 ms slew ramp) -> audio must reach strict silence.
        for step in 0..8 {
            engine
                .render_quantum(128, 42.0 + (step as f64) * 2.66)
                .expect("slew to silence");
        }
        assert_eq!(engine.telemetry()[1] as u32, TrustAdmissionCode::Off as u32);
        assert!(engine.left_output(128).iter().all(|&s| s == 0.0));
        assert!(engine.right_output(128).iter().all(|&s| s == 0.0));

        // Explicit operator reset_trust clears the latch and overflow count.
        engine.reset_trust();
        assert_eq!(engine.ring_overflow_slots(), 0);
        engine
            .ingest_samples(
                1,
                &theta[..25],
                250.0,
                500_000,
                RealtimeQualityFlag::Normal,
                70.0,
            )
            .expect("recovered packet");
        engine.render_quantum(128, 72.0).expect("recovered quantum");
        assert_eq!(
            engine.telemetry()[1] as u32,
            TrustAdmissionCode::Admit as u32
        );
        assert!(engine.left_output(128).iter().any(|&s| s.abs() > 0.001));
    }

    fn build_16_node_connectome_json(
        theta_role_idx: Option<usize>,
        resp_role_idx: Option<usize>,
        initial_phases: &[f64; 16],
    ) -> String {
        let mut node_roles = vec![None; 16];
        node_roles[2] = Some(OscillatorRole::Gamma);
        if let Some(idx) = theta_role_idx {
            node_roles[idx] = Some(OscillatorRole::Theta);
        }
        if let Some(idx) = resp_role_idx {
            node_roles[idx] = Some(OscillatorRole::Respiratory);
        }
        let mut omega_rad_s = vec![TAU * 10.0; 16];
        omega_rad_s[2] = TAU * 40.0;
        omega_rad_s[3] = TAU * 40.0;
        omega_rad_s[6] = TAU * 6.0;
        omega_rad_s[15] = TAU * 0.10;
        let prog = CompiledKuramotoProgramV1 {
            schema: COMPILED_KURAMOTO_SCHEMA_V1.to_owned(),
            model_name: COMPILED_KURAMOTO_MODEL_NAME.to_owned(),
            model_version: COMPILED_KURAMOTO_MODEL_VERSION.to_owned(),
            program_sha256: "f".repeat(64),
            calibrated: false,
            passport_sha256: None,
            iaf_source_record_id: None,
            breath_resonance_source_record_id: None,
            illustrative: true,
            frequency_recipe: "connectome_16_role_binding_test_v1".to_owned(),
            seed: 42,
            dt_s: 0.001,
            objective: CompiledObjectiveKind::PhaseSynchronisation,
            node_names: vec![
                "auditory_a1_left".to_owned(),
                "auditory_a1_right".to_owned(),
                "auditory_belt_assoc".to_owned(),
                "visual_v1_calcarine".to_owned(),
                "visual_extrastriate".to_owned(),
                "thalamocortical_relay".to_owned(),
                "hippocampal_theta".to_owned(),
                "prefrontal_dlpf".to_owned(),
                "parietal_precuneus".to_owned(),
                "sensorimotor_c3c4".to_owned(),
                "anterior_insula_salience".to_owned(),
                "posterior_cingulate_dmn".to_owned(),
                "locus_coeruleus_arousal".to_owned(),
                "vagal_nts_nucleus".to_owned(),
                "cardiac_sa_pacemaker".to_owned(),
                "respiratory_pacer".to_owned(),
            ],
            node_roles,
            omega_rad_s,
            sigma: vec![0.0; 16],
            prc_kinds: vec![PrcKind::TypeIi; 16],
            initial_phases_rad: initial_phases.to_vec(),
            edges: vec![],
            stimulus_channels: vec![],
            stimulus_links: vec![],
            observation_channel_count: 6,
            observation_links: vec![],
            target_indices: (0..9).collect(),
            cluster_indices: vec![],
            metastability_window: 16,
            plasticity_enabled: false,
            plasticity_eta: 0.0,
            plasticity_decay: 0.0,
            plasticity_beta_rad: 0.0,
        };
        serde_json::to_string(&prog).expect("serialise 16-node program")
    }

    #[test]
    fn default_four_node_network_binds_named_roles_with_unchanged_indices() {
        let engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        assert_eq!(
            engine.resolved_node_index(OscillatorRole::SlowOscillation),
            Some(0)
        );
        assert_eq!(engine.resolved_node_index(OscillatorRole::Theta), Some(1));
        assert_eq!(engine.resolved_node_index(OscillatorRole::Gamma), Some(2));
        assert_eq!(
            engine.resolved_node_index(OscillatorRole::Respiratory),
            Some(3)
        );
        assert_eq!(engine.rr_baseline_mean_ms(), None);
    }

    #[test]
    fn sixteen_node_connectome_binds_pac_to_theta_node_and_rsa_to_respiratory_node() {
        // Place distinct phases on hippocampal_theta (idx 6 = 2.40 rad) and respiratory_pacer
        // (idx 15 = 4.10 rad), while legacy hardcoded decoy indices 1 and 3 sit at 0.0 rad.
        let mut init_phases = [0.0_f64; 16];
        init_phases[1] = 0.0;
        init_phases[3] = 0.0;
        init_phases[6] = 2.40;
        init_phases[15] = 4.10;
        let json = build_16_node_connectome_json(Some(6), Some(15), &init_phases);

        // 1. Theta-Gamma PAC follows node 6 (theta), NOT decoy index 1 (auditory_a1_right).
        let mut pac_engine = ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas)
            .expect("pac engine");
        pac_engine
            .load_compiled_program_json(&json)
            .expect("load 16-node");
        assert_eq!(
            pac_engine.resolved_node_index(OscillatorRole::Theta),
            Some(6)
        );
        assert_eq!(
            pac_engine.resolved_node_index(OscillatorRole::Respiratory),
            Some(15)
        );
        pac_engine
            .set_mode(ClosedLoopActuationMode::ThetaGammaPac)
            .expect("theta role declared");
        pac_engine
            .set_route_profile(AudioRouteLatencyProfile::measured(8.0, false))
            .expect("wired route");
        // Single short burst gives finite positive quality (< 0.5), so Kuramoto flywheel weight
        // (1 - w_s) visibly steers the blended ear phase toward node 6 (2.40 rad) rather than 0.0.
        let theta_short: Vec<f64> = (0..12)
            .map(|n| 35.0 * libm::cos(TAU * 6.0 * (n as f64) / 250.0))
            .collect();
        pac_engine
            .ingest_samples(
                1,
                &theta_short,
                250.0,
                500_000,
                RealtimeQualityFlag::Normal,
                10.0,
            )
            .expect("theta ingest");
        pac_engine.render_quantum(128, 10.5).expect("render pac");
        assert_eq!(
            pac_engine.telemetry()[3] as u32,
            RouteRefusalCode::None as u32
        );
        let ear_phase_pac = pac_engine.telemetry()[5];
        // Decoy index 1 at 0.0 rad would pull blended phase near ~0.2 rad; node 6 at 2.40 rad
        // pulls blended phase well above 1.2 rad.
        assert!(
            ear_phase_pac > 1.2 && ear_phase_pac < 3.0,
            "expected PAC ear phase to follow declared theta node (idx 6, 2.40 rad), got {ear_phase_pac}"
        );

        // 2. RSA Baroreflex follows node 15 (respiratory), NOT decoy index 3 (visual_v1_calcarine).
        let mut rsa_engine = ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas)
            .expect("rsa engine");
        rsa_engine
            .load_compiled_program_json(&json)
            .expect("load 16-node");
        rsa_engine
            .set_mode(ClosedLoopActuationMode::RsaBaroreflex)
            .expect("respiratory role declared");
        // Steady 70 bpm RR stream -> zero deviation from measured mean, so start_phase == kuramoto_rsa.
        let rr_70bpm = 60_000.0 / 70.0;
        rsa_engine
            .ingest_samples(
                2,
                &[rr_70bpm, rr_70bpm, rr_70bpm],
                1.0,
                1_000_000,
                RealtimeQualityFlag::Normal,
                10.0,
            )
            .expect("rr ingest");
        rsa_engine.render_quantum(128, 10.5).expect("render rsa");
        assert_eq!(
            rsa_engine.telemetry()[3] as u32,
            RouteRefusalCode::None as u32
        );
        let ear_phase_rsa = rsa_engine.telemetry()[5];
        let expected_rsa_end = wrap_tau(4.10 + (127.0 / 48_000.0) * TAU * 0.10);
        let err_rsa = wrap_signed_pi(ear_phase_rsa - expected_rsa_end).abs();
        assert!(
            err_rsa < 1.0e-3,
            "expected RSA ear phase near node 15 ({expected_rsa_end:.6} rad), got {ear_phase_rsa:.6} (err={err_rsa:.6})"
        );
    }

    #[test]
    fn missing_oscillator_role_refuses_mode_switch_and_holds_render_silent() {
        let init_phases = [0.0_f64; 16];
        // Network declaring respiratory (idx 15) but NO theta role.
        let no_theta_json = build_16_node_connectome_json(None, Some(15), &init_phases);
        // Network declaring theta (idx 6) but NO respiratory role.
        let no_resp_json = build_16_node_connectome_json(Some(6), None, &init_phases);

        let mut engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        engine
            .load_compiled_program_json(&no_theta_json)
            .expect("load no-theta");

        // Switching to ThetaGammaPac is refused with a caller-safe message and preserves SwsPlas.
        let err = engine
            .set_mode(ClosedLoopActuationMode::ThetaGammaPac)
            .expect_err("missing theta role must be refused");
        assert_eq!(
            err,
            ClosedLoopEngineError::MissingOscillatorRole(OscillatorRole::Theta)
        );
        assert!(err.to_string().contains("theta"));
        assert_eq!(engine.mode(), ClosedLoopActuationMode::SwsPlas);

        // Switching to RsaBaroreflex succeeds because respiratory role IS declared.
        engine
            .set_mode(ClosedLoopActuationMode::RsaBaroreflex)
            .expect("respiratory role present");

        // Loading a network that lacks the currently active mode's role refuses render_quantum
        // with RouteRefusalCode::MissingOscillatorRole and keeps output strictly silent.
        engine
            .load_compiled_program_json(&no_resp_json)
            .expect("load no-resp");
        engine
            .ingest_samples(
                2,
                &[857.0, 857.0],
                1.0,
                0,
                RealtimeQualityFlag::Normal,
                10.0,
            )
            .expect("ingest rr");
        engine
            .render_quantum(128, 12.0)
            .expect("render refused missing role");
        assert_eq!(
            engine.telemetry()[3] as u32,
            RouteRefusalCode::MissingOscillatorRole as u32
        );
        assert!(engine.left_output(128).iter().all(|&s| s == 0.0));
        assert!(engine.right_output(128).iter().all(|&s| s == 0.0));

        // Now switching to ThetaGammaPac succeeds, while switching back to RsaBaroreflex refuses.
        engine
            .set_mode(ClosedLoopActuationMode::ThetaGammaPac)
            .expect("theta now declared");
        let rsa_err = engine
            .set_mode(ClosedLoopActuationMode::RsaBaroreflex)
            .expect_err("missing respiratory role must be refused");
        assert_eq!(
            rsa_err,
            ClosedLoopEngineError::MissingOscillatorRole(OscillatorRole::Respiratory)
        );
        assert!(rsa_err.to_string().contains("respiratory"));
    }

    #[test]
    fn seventy_bpm_rr_stream_keeps_deviation_centred_around_measured_mean() {
        let mut engine = ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::RsaBaroreflex)
            .expect("rsa engine");
        // Use a 16-node zero-coupling network with respiratory node fixed at phase 1.50 rad and
        // omega = 0 on that node so we measure the exact RR deviation directly from telemetry[5].
        let mut init_phases = [0.0_f64; 16];
        init_phases[15] = 1.50;
        let json = build_16_node_connectome_json(Some(6), Some(15), &init_phases);
        engine
            .load_compiled_program_json(&json)
            .expect("load 16-node");

        let mean_70bpm_ms = 60_000.0 / 70.0; // 857.1428571428571 ms
        // Constant 70 bpm RR stream produces exact zero phase deviation (whereas a hardcoded
        // 1000 ms baseline introduced a permanent -0.2857 rad bias).
        engine
            .ingest_samples(
                2,
                &[mean_70bpm_ms, mean_70bpm_ms],
                1.0,
                0,
                RealtimeQualityFlag::Normal,
                0.0,
            )
            .expect("ingest constant 70bpm");
        let k_const_before = engine.kuramoto.phases()[15];
        engine
            .render_quantum(128, 1.0)
            .expect("render constant 70bpm");
        let quantum_advance = (127.0 / 48_000.0) * TAU * 0.10;
        let const_start = wrap_tau(engine.telemetry()[5] - quantum_advance);
        let const_dev = wrap_signed_pi(const_start - k_const_before);
        assert!(
            const_dev.abs() < 1.0e-9,
            "expected zero phase deviation at steady 70 bpm, got {const_dev:.9} rad"
        );

        // Reset and warm up over 60 beats (6 symmetric 0.1 Hz respiratory cycles around 70 bpm),
        // then verify a full subsequent cycle keeps phase deviation symmetrically centred near 0.
        engine.reset();
        let mut signed_devs = Vec::new();
        let mut now_ms = 0.0;
        for beat in 0..70 {
            let phase_cycle = TAU * (beat as f64) / 10.0;
            let rr_ms = mean_70bpm_ms + 40.0 * libm::sin(phase_cycle);
            engine
                .ingest_samples(2, &[rr_ms], 1.0, 0, RealtimeQualityFlag::Normal, now_ms)
                .expect("ingest 70bpm beat");
            if beat >= 60 {
                let k_rsa_before = engine.kuramoto.phases()[15];
                engine
                    .render_quantum(128, now_ms + 1.0)
                    .expect("render 70bpm");
                let observed_start = wrap_tau(engine.telemetry()[5] - quantum_advance);
                signed_devs.push(wrap_signed_pi(observed_start - k_rsa_before));
            }
            now_ms += 100.0;
        }
        let baseline = engine.rr_baseline_mean_ms().expect("measured baseline");
        assert!(
            (baseline - mean_70bpm_ms).abs() < 2.0,
            "expected measured baseline near {mean_70bpm_ms:.6} ms, got {baseline:.6} ms"
        );
        let mean_dev: f64 = signed_devs.iter().sum::<f64>() / (signed_devs.len() as f64);
        let max_pos = signed_devs
            .iter()
            .copied()
            .fold(f64::NEG_INFINITY, f64::max);
        let min_neg = signed_devs.iter().copied().fold(f64::INFINITY, f64::min);
        assert!(
            mean_dev.abs() < 5.0e-3,
            "expected 70 bpm RR phase deviation centred near 0, got mean={mean_dev:.6} rad (min={min_neg:.4}, max={max_pos:.4})"
        );
        assert!(
            max_pos > 0.05 && min_neg < -0.05,
            "expected symmetric bidirectional RSA excursion around 70 bpm mean, got [{min_neg:.4}, {max_pos:.4}]"
        );
    }

    #[test]
    fn rr_baseline_covers_seconds_unit_invalid_exclusion_lifecycle_resets_and_moving_window() {
        let mut engine = ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::RsaBaroreflex)
            .expect("rsa engine");

        // (NC-6) Seconds-unit IBI slot scales 0.857 s -> 857.0 ms with zero RSA phase deviation.
        engine
            .configure_sensor_slot(
                2,
                SensorSlotConfig {
                    mode: PhaseEstimatorMode::IntervalBeatToPhase,
                    center_hz: 0.10,
                    transport_latency_s: 0.015,
                    transport_jitter_s: 0.003,
                    kuramoto_obs_idx: Some(2),
                    unit_is_seconds: true,
                },
            )
            .expect("configure seconds IBI slot");
        for beat in 0..8 {
            engine
                .ingest_samples(
                    2,
                    &[0.857],
                    1.0,
                    0,
                    RealtimeQualityFlag::Normal,
                    (beat as f64) * 857.0,
                )
                .expect("ingest seconds beat");
        }
        let sec_base = engine.rr_baseline_mean_ms().expect("seconds baseline");
        assert!(
            (sec_base - 857.0).abs() < 1.0e-9,
            "expected 857.0 ms from 0.857 s beats, got {sec_base}"
        );

        // (NC-7) Invalid quality beats must never move the RR baseline.
        engine
            .ingest_samples(2, &[0.950], 1.0, 0, RealtimeQualityFlag::Invalid, 8_000.0)
            .expect("ingest invalid beat");
        assert!(
            (engine.rr_baseline_mean_ms().expect("still 857") - 857.0).abs() < 1.0e-9,
            "Invalid beat contaminated RR baseline"
        );

        // Independent per-slot baseline: configuring slot 3 as non-IBI preserves slot 2's baseline,
        // and unplugging another IBI slot (slot 3 configured as IBI) does not wipe slot 2.
        engine
            .configure_sensor_slot(
                3,
                SensorSlotConfig {
                    mode: PhaseEstimatorMode::IntervalBeatToPhase,
                    center_hz: 0.10,
                    transport_latency_s: 0.010,
                    transport_jitter_s: 0.002,
                    kuramoto_obs_idx: Some(2),
                    unit_is_seconds: false,
                },
            )
            .expect("configure second IBI slot");
        engine
            .ingest_samples(3, &[700.0], 1.0, 0, RealtimeQualityFlag::Normal, 8_500.0)
            .expect("ingest slot 3 beat");
        assert_eq!(engine.slot_rr_baseline_mean_ms(3), Some(700.0));
        engine.unplug_sensor_slot(3);
        assert_eq!(engine.slot_rr_baseline_mean_ms(3), None);
        assert!(
            (engine.slot_rr_baseline_mean_ms(2).expect("slot 2 intact") - 857.0).abs() < 1.0e-9
        );

        // (NC-8) Unplugging the IBI slot clears its RR baseline.
        engine.unplug_sensor_slot(2);
        assert_eq!(engine.rr_baseline_mean_ms(), None);

        // (NC-9) Reconfiguring the IBI slot clears its RR baseline.
        engine
            .ingest_samples(2, &[0.857], 1.0, 0, RealtimeQualityFlag::Normal, 9_000.0)
            .expect("re-seed slot 2");
        assert!(engine.rr_baseline_mean_ms().is_some());
        engine
            .configure_sensor_slot(
                2,
                SensorSlotConfig {
                    mode: PhaseEstimatorMode::IntervalBeatToPhase,
                    center_hz: 0.10,
                    transport_latency_s: 0.015,
                    transport_jitter_s: 0.003,
                    kuramoto_obs_idx: Some(2),
                    unit_is_seconds: false,
                },
            )
            .expect("reconfigure slot 2 to ms");
        assert_eq!(engine.rr_baseline_mean_ms(), None);

        // (NC-10) Engine reset clears the RR baseline.
        engine
            .ingest_samples(2, &[800.0], 1.0, 0, RealtimeQualityFlag::Normal, 10_000.0)
            .expect("seed 800 ms");
        assert_eq!(engine.rr_baseline_mean_ms(), Some(800.0));
        engine.reset();
        assert_eq!(engine.rr_baseline_mean_ms(), None);

        // (NC-11) Moving 60-beat window tracks gradual physiological HR drift (800 -> 920 ms, +15%)
        // after > 60 beats, whereas an unbounded cumulative average lags far behind.
        let mut t_ms = 0.0;
        for _ in 0..300 {
            engine
                .ingest_samples(2, &[800.0], 1.0, 0, RealtimeQualityFlag::Normal, t_ms)
                .expect("steady 800 ms");
            t_ms += 800.0;
        }
        assert!((engine.rr_baseline_mean_ms().expect("800") - 800.0).abs() < 1.0e-9);
        for _ in 0..120 {
            engine
                .ingest_samples(2, &[920.0], 1.0, 0, RealtimeQualityFlag::Normal, t_ms)
                .expect("drifted 920 ms");
            t_ms += 920.0;
        }
        // Moving EMA (1/60) after 120 beats: 800 + 120 * (1 - (59/60)^120) ~= 904.0 ms.
        // Unbounded cumulative average after 300+120 beats would sit at 834.3 ms (< 840 ms).
        let drifted = engine.rr_baseline_mean_ms().expect("drifted baseline");
        assert!(
            drifted > 895.0 && drifted <= 920.0,
            "expected 60-beat moving window to converge near 904 ms, got {drifted:.3} ms"
        );
    }

    #[test]
    fn rr_baseline_rejects_missed_peak_artefacts_during_warmup_and_steady_state() {
        let mean_70bpm_ms = 60_000.0 / 70.0;
        let quantum_advance = (127.0 / 48_000.0) * TAU * 0.10;
        let mut engine = ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::RsaBaroreflex)
            .expect("rsa engine");

        // Case 1: single 2900 ms missed-peak artefact as beat 2 during warm-up.
        // Beat 2 itself holds beat 1, and every subsequent normal beat stays locked on
        // 70 bpm (857.14 ms) with zero RSA phase bias.
        let mut t_ms = 0.0;
        for beat in 1..=25 {
            let rr = if beat == 2 { 2_900.0 } else { mean_70bpm_ms };
            engine
                .ingest_samples(2, &[rr], 1.0, 0, RealtimeQualityFlag::Normal, t_ms)
                .expect("ingest beat");
            let base = engine.rr_baseline_mean_ms().expect("baseline");
            assert!(
                (base - mean_70bpm_ms).abs() < 1.0e-9,
                "beat-2 artefact corrupted baseline at beat {beat}: got {base:.3} ms"
            );
            let k_before = engine.kuramoto.phases()[3];
            engine.render_quantum(128, t_ms + 1.0).expect("render rsa");
            if beat >= 3 {
                let start_phase = wrap_tau(engine.telemetry()[5] - quantum_advance);
                let dev = wrap_signed_pi(start_phase - k_before);
                assert!(
                    dev.abs() < 1.0e-9,
                    "beat-2 artefact biased RSA phase at beat {beat}: got {dev:.6} rad"
                );
            }
            t_ms += 100.0;
        }

        // Case 2: single 2900 ms artefact after 70 steady beats must produce 0.000 ms shift.
        for _ in 0..50 {
            engine
                .ingest_samples(
                    2,
                    &[mean_70bpm_ms],
                    1.0,
                    0,
                    RealtimeQualityFlag::Normal,
                    t_ms,
                )
                .expect("steady beat");
            t_ms += 100.0;
        }
        engine
            .ingest_samples(2, &[2_900.0], 1.0, 0, RealtimeQualityFlag::Warning, t_ms)
            .expect("artefact beat at 75+");
        t_ms += 100.0;
        let after_artefact = engine
            .rr_baseline_mean_ms()
            .expect("post-artefact baseline");
        assert!(
            (after_artefact - mean_70bpm_ms).abs() < 1.0e-9,
            "single post-warmup 2900 ms artefact shifted baseline to {after_artefact:.3} ms"
        );

        // Case 3: interleaved artefacts (every other beat is an 1800 ms missed peak)
        // must never accumulate to re-seed the baseline because each normal beat clears the run.
        for _ in 0..6 {
            engine
                .ingest_samples(2, &[1_800.0], 1.0, 0, RealtimeQualityFlag::Normal, t_ms)
                .expect("interleaved artefact");
            t_ms += 100.0;
            engine
                .ingest_samples(
                    2,
                    &[mean_70bpm_ms],
                    1.0,
                    0,
                    RealtimeQualityFlag::Normal,
                    t_ms,
                )
                .expect("interleaved normal beat");
            t_ms += 100.0;
            let base = engine.rr_baseline_mean_ms().expect("interleaved baseline");
            assert!(
                (base - mean_70bpm_ms).abs() < 1.0e-9,
                "interleaved artefacts corrupted or re-seeded baseline to {base:.3} ms"
            );
        }

        // Case 4: genuine sustained physiological HR jump (857 ms -> 600 ms, -30% > 25%)
        // re-seeds cleanly after 5 consecutive consistent beats so the tracker never locks up.
        for _ in 0..RR_BASELINE_WARMUP_BEATS {
            engine
                .ingest_samples(2, &[600.0], 1.0, 0, RealtimeQualityFlag::Normal, t_ms)
                .expect("sustained 100 bpm beat");
            t_ms += 100.0;
        }
        let reseeded = engine.rr_baseline_mean_ms().expect("reseeded baseline");
        assert!(
            (reseeded - 600.0).abs() < 1.0e-9,
            "expected sustained 5-beat shift to re-seed at 600 ms, got {reseeded:.3} ms"
        );
    }

    #[test]
    fn rr_baseline_tracks_large_amplitude_rsa_without_clamp_pinning() {
        // Large-amplitude 0.1 Hz RSA: RR(t) = 900 * (1 + 0.35 * sin(2*pi*t / 10 s)) over 240
        // physical beats, tested from both zero-crossing and steepest rising slope.
        let quantum_advance = (127.0 / 48_000.0) * TAU * 0.10;
        for &phi0 in &[0.0_f64, 1.5 * PI] {
            let mut engine =
                ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::RsaBaroreflex)
                    .expect("rsa engine");
            let mut init_phases = [0.0_f64; 16];
            init_phases[15] = 1.50;
            let json = build_16_node_connectome_json(Some(6), Some(15), &init_phases);
            engine
                .load_compiled_program_json(&json)
                .expect("load 16-node");

            let mut t_s = 0.0_f64;
            let mut tail_rrs = Vec::with_capacity(120);
            let mut tail_devs = Vec::with_capacity(120);
            let mut clamped_pos = 0_usize;
            let mut clamped_neg = 0_usize;

            for beat in 0..240_usize {
                let rr_ms = 900.0 * (1.0 + 0.35 * libm::sin(TAU * t_s / 10.0 + phi0));
                let now_ms = t_s * 1_000.0;
                engine
                    .ingest_samples(2, &[rr_ms], 1.0, 0, RealtimeQualityFlag::Normal, now_ms)
                    .expect("ingest rsa beat");
                let k_before = engine.kuramoto.phases()[15];
                engine
                    .render_quantum(128, now_ms + 1.0)
                    .expect("render rsa");
                if beat >= 120 {
                    tail_rrs.push(rr_ms);
                    let start_phase = wrap_tau(engine.telemetry()[5] - quantum_advance);
                    let dev = wrap_signed_pi(start_phase - k_before);
                    tail_devs.push(dev);
                    if dev >= 0.499_999 {
                        clamped_pos += 1;
                    } else if dev <= -0.499_999 {
                        clamped_neg += 1;
                    }
                }
                t_s += rr_ms * 1.0e-3;
            }

            let true_mean = tail_rrs.iter().sum::<f64>() / (tail_rrs.len() as f64);
            let baseline = engine.rr_baseline_mean_ms().expect("large-rsa baseline");
            let rel_err = (baseline - true_mean).abs() / true_mean;
            assert!(
                rel_err < 0.03,
                "phi0={phi0:.2}: expected baseline within 3% of true mean ({true_mean:.2} ms), got {baseline:.2} ms ({:.2}%)",
                rel_err * 100.0
            );

            // Must not pin at either +-0.5 rad clamp (a baseline-referenced gate pins 74/120 beats).
            assert!(
                clamped_pos <= 36 && clamped_neg <= 36,
                "phi0={phi0:.2}: clamp pinning detected (pos={clamped_pos}/120, neg={clamped_neg}/120, base={baseline:.2} ms)"
            );
            let mean_dev = tail_devs.iter().sum::<f64>() / (tail_devs.len() as f64);
            assert!(
                mean_dev.abs() < 0.08,
                "phi0={phi0:.2}: expected centred RSA phase deviation, got mean={mean_dev:.4} rad"
            );
        }

        // Beat-5 artefact during warm-up must not poison last_normal_ms: beat 6 (900 ms, +12.5%
        // from normal 800 ms) must be accepted rather than rejected against the 2900 ms outlier.
        let mut engine = ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::RsaBaroreflex)
            .expect("rsa engine");
        for (i, &rr) in [800.0, 800.0, 800.0, 800.0, 2_900.0, 900.0]
            .iter()
            .enumerate()
        {
            engine
                .ingest_samples(
                    2,
                    &[rr],
                    1.0,
                    0,
                    RealtimeQualityFlag::Normal,
                    (i as f64) * 100.0,
                )
                .expect("warmup beat-5 artefact");
        }
        let after_beat6 = engine.rr_baseline_mean_ms().expect("beat-6 accepted");
        assert!(
            (after_beat6 - (800.0 + 100.0 / 6.0)).abs() < 1.0e-9,
            "expected beat 6 (900 ms) accepted after beat-5 artefact, got {after_beat6:.4} ms"
        );

        // Steep rising RSA warm-up must hand off the latest normal beat (1060 ms) rather than
        // the 3-beat-stale median (840 ms) so beat 6 (1145 ms, +8% from 1060) is accepted.
        engine.reset();
        for (i, &rr) in [650.0, 740.0, 840.0, 950.0, 1_060.0, 1_145.0]
            .iter()
            .enumerate()
        {
            engine
                .ingest_samples(
                    2,
                    &[rr],
                    1.0,
                    0,
                    RealtimeQualityFlag::Normal,
                    (i as f64) * 100.0,
                )
                .expect("steep warmup slope");
        }
        let after_steep = engine.rr_baseline_mean_ms().expect("steep beat-6 accepted");
        assert!(
            (after_steep - (840.0 + (1_145.0 - 840.0) / 6.0)).abs() < 1.0e-9,
            "expected steep beat 6 (1145 ms) accepted via latest normal handoff, got {after_steep:.4} ms"
        );
    }

    #[test]
    fn closedloop_noise_stream_ramp_scales_with_sample_rate() {
        for &(sr, expected_frames) in &[
            (44_100_u32, 529_usize),
            (48_000_u32, 576_usize),
            (96_000_u32, 1_152_usize),
        ] {
            let mut engine = ClosedLoopAudioEngine::new(sr, ClosedLoopActuationMode::RsaBaroreflex)
                .expect("valid sample rate");
            assert_eq!(
                engine.noise_stream.ramp_frames(),
                studio_parameter_ramp_frames(sr)
            );
            assert_eq!(engine.noise_stream.ramp_frames(), expected_frames);
            assert_eq!(engine.tonal_stream.ramp_frames(), expected_frames);

            // Verify actual rendered sample glide scales with sample rate rather than a fixed 576.
            let mut ref_unit =
                StudioNoiseStream::with_sample_rate(0x51F1_7A33, NoiseColor::Pink, 1.0, sr)
                    .expect("reference pink stream");
            engine.noise_stream.set_amplitude(0.95).expect("step amp");
            let mut got = [0.0_f32; 8];
            let mut unit = [0.0_f32; 8];
            engine
                .noise_stream
                .generate_into(&mut got)
                .expect("render ramped noise");
            ref_unit.generate_into(&mut unit).expect("render ref noise");
            let expected_first_amp = 0.35 + (0.95 - 0.35) / (expected_frames as f64);
            let actual_first_amp = f64::from(got[0]) / f64::from(unit[0]);
            assert!(
                (actual_first_amp - expected_first_amp).abs() < 1e-5,
                "sr={sr}: first sample gain {actual_first_amp} != expected {expected_first_amp}"
            );
        }
    }

    #[test]
    fn sspe_trust_gate_holds_pure_noise_and_admits_clean_upstate_pulses_across_units() {
        // One fixed unit-independent default narrowband (AdaptiveRms) SSPE configuration
        // must hold pure Gaussian noise with ZERO bursts and admit clean 0.85 Hz slow waves
        // identically at both microvolt (40-50 uV) and volt (4e-5 - 5e-5 V) scales.
        let sspe_cfg = SspeConfig::narrowband(256.0, 0.85).expect("default narrowband sspe");
        assert!(SspeConfig::narrowband(256.0, 0.85).is_ok());

        for &(label, noise_sd, wave_amp, min_amp) in &[
            ("microvolt", 40.0_f64, 50.0_f64, 1.0_f64),
            ("volt", 40.0e-6_f64, 50.0e-6_f64, 1.0e-6_f64),
        ] {
            let mut engine = ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas)
                .expect("sws plas engine");
            engine
                .set_route_profile(AudioRouteLatencyProfile::measured(8.0, false))
                .expect("measured route");
            engine
                .set_plas_thresholds(0.0, min_amp)
                .expect("plas thresholds");
            assert!(
                engine
                    .configure_sspe_slot(MAX_REALTIME_SLOTS, sspe_cfg)
                    .is_err()
            );
            assert!(engine.set_max_phase_variance_rad2(0.0).is_err());
            assert_eq!(engine.sspe_last_variance_rad2(0), None);
            engine
                .configure_sspe_slot(0, sspe_cfg)
                .expect("sspe slot 0");
            engine
                .set_max_phase_variance_rad2(0.25)
                .expect("phase variance ceiling");
            engine
                .configure_sleep_gate(one_second_gate(256.0))
                .expect("gate");

            let mut rng_state: u64 = 0xCAFE_BABE_1234_5678;
            let mut next_gauss = |std_dev: f64| -> f64 {
                let mut step = || -> f64 {
                    rng_state = rng_state.wrapping_add(0x9E37_79B9_7F4A_7C15);
                    let mut z = rng_state;
                    z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
                    z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
                    let bits = ((z ^ (z >> 31)) >> 11) as f64;
                    (bits + 0.5) / ((1_u64 << 53) as f64)
                };
                let u1 = step();
                let u2 = step();
                std_dev * libm::sqrt(-2.0 * libm::log(u1)) * libm::cos(TAU * u2)
            };

            // Phase 1: pure Gaussian noise -> trust gate holds (>95% quanta), ZERO pulses,
            // and sspe_last_variance_rad2(0) strictly exceeds ceiling (0.25).
            let mut now_ms = 0.0_f64;
            let mut hold_quanta = 0_usize;
            let mut eval_quanta = 0_usize;
            let mut chunk = [0.0_f64; 16];
            for pkt in 0..128 {
                for s in &mut chunk {
                    *s = next_gauss(noise_sd);
                }
                engine
                    .ingest_samples(
                        0,
                        &chunk,
                        256.0,
                        200_000,
                        RealtimeQualityFlag::Normal,
                        now_ms,
                    )
                    .expect("ingest noise");
                if pkt >= 16 {
                    let v_ingest = engine
                        .sspe_last_variance_rad2(0)
                        .expect("variance on ingest");
                    assert!(
                        v_ingest > 0.25,
                        "{label} pkt={pkt}: ingest variance {v_ingest} must exceed 0.25 on noise"
                    );
                }
                for q in 0..8 {
                    engine
                        .render_quantum(375, now_ms + (q as f64) * 7.8125)
                        .expect("render noise");
                    if pkt >= 16 {
                        eval_quanta += 1;
                        if engine.telemetry()[1] as u32 == TrustAdmissionCode::Hold as u32 {
                            hold_quanta += 1;
                        }
                    }
                }
                now_ms += 62.5;
            }
            assert_eq!(
                engine.telemetry()[11] as u64,
                0,
                "{label}: pure Gaussian noise must fire ZERO SwsPlas pulses"
            );
            assert!(
                (hold_quanta as f64) / (eval_quanta as f64) > 0.95,
                "{label}: trust gate must hold (>95%) on pure noise, got {hold_quanta}/{eval_quanta}"
            );

            // Phase 2: clean 0.85 Hz slow wave on the EXACT SAME default config (no reconfiguration!).
            let mut sample_idx = 0_usize;
            let mut admit_quanta = 0_usize;
            for pkt in 0..128 {
                for s in &mut chunk {
                    *s = wave_amp * libm::cos(TAU * 0.85 * (sample_idx as f64) / 256.0)
                        + next_gauss(wave_amp * 0.1);
                    sample_idx += 1;
                }
                engine
                    .ingest_samples(
                        0,
                        &chunk,
                        256.0,
                        200_000,
                        RealtimeQualityFlag::Normal,
                        now_ms,
                    )
                    .expect("ingest clean");
                for q in 0..8 {
                    engine
                        .render_quantum(375, now_ms + (q as f64) * 7.8125)
                        .expect("render clean");
                    if pkt >= 32 && engine.telemetry()[1] as u32 == TrustAdmissionCode::Admit as u32
                    {
                        admit_quanta += 1;
                    }
                }
                now_ms += 62.5;
            }
            assert!(
                admit_quanta > 500,
                "{label}: clean 0.85 Hz slow wave must return trust gate to Admit, got {admit_quanta}"
            );
            assert!(
                engine.telemetry()[11] >= 2.0,
                "{label}: clean 0.85 Hz slow wave must fire SwsPlas bursts, got {}",
                engine.telemetry()[11]
            );
            let last_clean_var = engine.sspe_last_variance_rad2(0).expect("clean variance");
            assert!(
                last_clean_var < engine.max_phase_variance_rad2(),
                "{label}: clean variance {last_clean_var} must sit below ceiling"
            );

            // Latched Off must dominate even low phase variance, and disable clears getter to None.
            engine.report_ring_overflow(1, now_ms);
            engine
                .render_quantum(128, now_ms + 2.0)
                .expect("render off");
            assert_eq!(engine.telemetry()[1] as u32, TrustAdmissionCode::Off as u32);
            engine.disable_sspe_slot(0);
            assert_eq!(engine.sspe_last_variance_rad2(0), None);
        }
    }

    #[test]
    fn sws_plas_with_sleep_gate_enforces_wake_n3_micro_arousal_30s_veto() {
        let mut engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        engine
            .set_route_profile(AudioRouteLatencyProfile::measured(6.0, false))
            .expect("route");
        engine
            .configure_sleep_gate(SleepCueGateConfig::default_for_rate(256.0))
            .expect("sleep gate");

        let sr = 256.0_f64;
        let mut now_ms = 0.0_f64;
        let mut sample_idx: usize = 0;

        // 1. 15 s of wakefulness (10 Hz alpha + 22 Hz beta, weak delta): ZERO SwsPlas bursts!
        for _ in 0..(15 * 16) {
            let mut chunk = [0.0_f64; 16];
            for dst in &mut chunk {
                let t = sample_idx as f64 / sr;
                *dst = 28.0 * libm::sin(TAU * 10.0 * t) + 12.0 * libm::sin(TAU * 22.0 * t);
                sample_idx += 1;
            }
            engine
                .ingest_samples(0, &chunk, sr, 200_000, RealtimeQualityFlag::Normal, now_ms)
                .expect("ingest wake");
            for q in 0..8 {
                engine
                    .render_quantum(375, now_ms + (q as f64) * 7.8125)
                    .expect("render wake");
            }
            assert_eq!(
                engine.telemetry()[3] as u32,
                RouteRefusalCode::SleepGateVetoed as u32
            );
            assert_eq!(
                engine.telemetry()[11],
                0.0,
                "zero bursts during wakefulness"
            );
            now_ms += 62.5;
        }

        // 2. 105 s of clean N3 slow-wave sleep (0.85 Hz, 60 uV):
        //    First ~85 s refused (post-wake 30 s cooldown + 60 s hysteresis), then bursts fire!
        for sec in 0..105 {
            for _ in 0..16 {
                let mut chunk = [0.0_f64; 16];
                for dst in &mut chunk {
                    let t = sample_idx as f64 / sr;
                    *dst = 60.0 * libm::sin(TAU * 0.85 * t);
                    sample_idx += 1;
                }
                engine
                    .ingest_samples(0, &chunk, sr, 200_000, RealtimeQualityFlag::Normal, now_ms)
                    .expect("ingest n3");
                for q in 0..8 {
                    engine
                        .render_quantum(375, now_ms + (q as f64) * 7.8125)
                        .expect("render n3");
                }
                now_ms += 62.5;
            }
            if sec < 85 {
                assert_eq!(
                    engine.telemetry()[11],
                    0.0,
                    "no burst may fire before cooldown + 60 s hysteresis (sec={sec})"
                );
            }
        }
        let bursts_after_n3 = engine.telemetry()[11];
        assert!(
            bursts_after_n3 >= 2.0,
            "verified N3 must admit SwsPlas bursts, got {bursts_after_n3}"
        );

        // 3. Inject 2 s 10 Hz alpha micro-arousal -> immediate SleepGateVetoed!
        for _ in 0..(2 * 16) {
            let mut chunk = [0.0_f64; 16];
            for dst in &mut chunk {
                let t = sample_idx as f64 / sr;
                *dst = 48.0 * libm::sin(TAU * 10.0 * t) + 10.0 * libm::sin(TAU * 0.85 * t);
                sample_idx += 1;
            }
            engine
                .ingest_samples(0, &chunk, sr, 200_000, RealtimeQualityFlag::Normal, now_ms)
                .expect("ingest arousal");
            for q in 0..8 {
                engine
                    .render_quantum(375, now_ms + (q as f64) * 7.8125)
                    .expect("render arousal");
            }
            now_ms += 62.5;
        }
        assert_eq!(
            engine.telemetry()[3] as u32,
            RouteRefusalCode::SleepGateVetoed as u32
        );
        let bursts_at_arousal = engine.telemetry()[11];

        // 4. Return to clean N3 slow waves for 30 s -> ZERO additional bursts inside cooldown!
        for _ in 0..(30 * 16) {
            let mut chunk = [0.0_f64; 16];
            for dst in &mut chunk {
                let t = sample_idx as f64 / sr;
                *dst = 60.0 * libm::sin(TAU * 0.85 * t);
                sample_idx += 1;
            }
            engine
                .ingest_samples(0, &chunk, sr, 200_000, RealtimeQualityFlag::Normal, now_ms)
                .expect("ingest cooldown");
            for q in 0..8 {
                engine
                    .render_quantum(375, now_ms + (q as f64) * 7.8125)
                    .expect("render cooldown");
            }
            assert_eq!(
                engine.telemetry()[11],
                bursts_at_arousal,
                "zero bursts permitted inside 30 s micro-arousal cooldown"
            );
            now_ms += 62.5;
        }
    }

    #[test]
    fn sws_plas_refuses_sleep_gate_sample_rate_mismatch() {
        // Closes R2: a sleep gate configured at 256 Hz MUST refuse 512 Hz slot-0 packets
        // fail-closed instead of silently stepping filters at half the true frequency.
        let mut engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        let cfg = SleepCueGateConfig {
            sample_rate_hz: 256.0,
            min_sustained_n2_n3_seconds: 5.0,
            ..SleepCueGateConfig::default_for_rate(256.0)
        };
        engine.configure_sleep_gate(cfg).expect("configure gate");
        let block = vec![50.0_f64; 128];
        let err = engine
            .ingest_samples(0, &block, 512.0, 500_000, RealtimeQualityFlag::Normal, 10.0)
            .expect_err("512 Hz packet into 256 Hz sleep gate must be refused");
        assert!(matches!(err, ClosedLoopEngineError::InvalidSleepGate(_)));
        assert!(
            !engine
                .sleep_gate_snapshot()
                .is_some_and(|s| s.cues_admitted)
        );
    }

    #[test]
    fn kuramoto_accumulator_drains_excess_backlog_without_permanent_lag() {
        let mut engine =
            ClosedLoopAudioEngine::new(8_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        let dt_k = engine.kuramoto.program().dt_s;
        assert!(dt_k > 0.0 && dt_k.is_finite());
        // 4096 frames at 8 kHz = 0.512 s = 512 steps at dt_k = 1 ms (> 256 per-quantum cap).
        engine
            .render_quantum(MAX_WORKLET_QUANTUM_FRAMES, 512.0)
            .expect("first large quantum");
        assert!(
            engine.kuramoto_accum_s.is_finite()
                && engine.kuramoto_accum_s >= 0.0
                && engine.kuramoto_accum_s < dt_k,
            "kuramoto_accum_s must drain below dt_k ({dt_k}), got {}",
            engine.kuramoto_accum_s
        );
        // Repeated large quanta must never accumulate unbounded lag.
        engine
            .render_quantum(MAX_WORKLET_QUANTUM_FRAMES, 1024.0)
            .expect("second large quantum");
        assert!(
            engine.kuramoto_accum_s.is_finite()
                && engine.kuramoto_accum_s >= 0.0
                && engine.kuramoto_accum_s < dt_k,
            "repeated large quantum leaked backlog: {}",
            engine.kuramoto_accum_s
        );
    }

    #[test]
    fn sspe_elapsed_time_advances_across_all_initialised_slots_not_only_primary() {
        let mut engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        engine
            .set_route_profile(AudioRouteLatencyProfile {
                output_latency_ms: 10.0,
                is_bluetooth_a2dp: false,
                latency_measured: true,
            })
            .expect("route profile");
        let sspe_cfg_so = SspeConfig {
            sample_rate_hz: 256.0,
            center_hz: 0.85,
            damping_a: 0.996,
            process_noise_var: 1.0e-3,
            observation_noise_var: 2.0,
            initial_cov: 1.0,
            scale_mode: fluctara_signal::SspeScaleMode::AdaptiveRms,
        };
        let sspe_cfg_theta = SspeConfig {
            sample_rate_hz: 256.0,
            center_hz: 6.0,
            damping_a: 0.992,
            process_noise_var: 1.0e-3,
            observation_noise_var: 2.0,
            initial_cov: 1.0,
            scale_mode: fluctara_signal::SspeScaleMode::AdaptiveRms,
        };
        engine.configure_sspe_slot(0, sspe_cfg_so).expect("sspe 0");
        engine
            .configure_sspe_slot(1, sspe_cfg_theta)
            .expect("sspe 1");

        let so_samples: Vec<f64> = (0..128)
            .map(|i| 50.0 * libm::sin(TAU * 0.85 * (i as f64) / 256.0))
            .collect();
        let theta_samples: Vec<f64> = (0..128)
            .map(|i| 30.0 * libm::sin(TAU * 6.0 * (i as f64) / 256.0))
            .collect();
        engine
            .ingest_samples(
                0,
                &so_samples,
                256.0,
                200_000,
                RealtimeQualityFlag::Normal,
                0.0,
            )
            .expect("ingest slot 0");
        engine
            .ingest_samples(
                1,
                &theta_samples,
                256.0,
                200_000,
                RealtimeQualityFlag::Normal,
                0.0,
            )
            .expect("ingest slot 1");
        let fresh_theta_var = engine
            .sspe_last_variance_rad2(1)
            .expect("fresh theta variance");

        // Render 1.0 s (375 * 128 frames @ 48 kHz) while slot 0 (SwsPlas) is primary.
        for q in 0..375_usize {
            let now_ms = (q as f64) * (128.0 * 1_000.0 / 48_000.0);
            engine.render_quantum(128, now_ms).expect("render sws");
        }
        assert!(
            (engine.sspe_elapsed_s[0] - 1.0).abs() < 1.0e-9,
            "primary slot 0 elapsed mismatch: {}",
            engine.sspe_elapsed_s[0]
        );
        assert!(
            (engine.sspe_elapsed_s[1] - 1.0).abs() < 1.0e-9,
            "secondary slot 1 elapsed must also advance by 1.0 s, got {}",
            engine.sspe_elapsed_s[1]
        );
        // Switching to ThetaGammaPac must immediately evaluate the ~1.0 s aged horizon variance.
        engine
            .set_mode(ClosedLoopActuationMode::ThetaGammaPac)
            .expect("switch to theta_gamma_pac");
        engine
            .render_quantum(128, 1_000.0)
            .expect("render theta after 1 s");
        let aged_theta_var = engine
            .sspe_last_variance_rad2(1)
            .expect("aged theta variance");
        assert!(
            aged_theta_var > fresh_theta_var * 2.0,
            "aged slot-1 SSPE variance ({aged_theta_var}) must reflect 1.0 s elapsed vs fresh ({fresh_theta_var})"
        );
    }

    fn admitted_pac_peak(stop_at_ms: Option<f64>) -> (f32, f32) {
        let mut engine = ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::ThetaGammaPac)
            .expect("engine");
        let theta: Vec<f64> = (0..250)
            .map(|n| 35.0 * libm::cos(TAU * 6.0 * (n as f64) / 250.0))
            .collect();
        engine
            .ingest_samples(
                1,
                &theta,
                250.0,
                500_000,
                RealtimeQualityFlag::Normal,
                100.0,
            )
            .expect("theta");
        engine
            .set_route_profile(AudioRouteLatencyProfile::measured(8.0, false))
            .expect("route");
        for step in 0..6 {
            engine
                .render_quantum(128, 105.0 + (step as f64) * 2.66)
                .expect("warmup");
        }
        if let Some(ts) = stop_at_ms {
            engine.manual_safety_stop(ts).expect("stop");
        }
        engine.render_quantum(128, 10_500.0).expect("probe");
        let peak = engine
            .left_output(128)
            .iter()
            .map(|sample| sample.abs())
            .fold(0.0_f32, f32::max);
        (peak, engine.safety_scales().audio as f32)
    }

    #[test]
    fn safety_stop_scales_rendered_audio_and_erases_the_same_ring() {
        let (full, full_scale) = admitted_pac_peak(None);
        let (ramped, ramp_scale) = admitted_pac_peak(Some(9_000.0));
        assert!(full > 0.01);
        assert_eq!(full_scale, 1.0);
        assert!((ramp_scale - 0.5).abs() < 1.0e-9);
        assert!((ramped / full - 0.5).abs() < 1.0e-3);

        let mut engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        engine.manual_safety_stop(7_000.0).expect("stop");
        assert_eq!(engine.safety_scales().optical, 0.0);
        assert!(!engine.safety_flight_records().is_empty());
        engine.erase_safety_flight_records();
        assert!(engine.safety_flight_records().is_empty());
        let early = engine.confirm_safety_resume(true, 7_100.0).expect("early");
        assert!(!early.resumed);
        assert_eq!(early.scales.optical, 0.0);
        assert!(early.scales.haptic < 1.0);
    }

    #[test]
    fn render_advances_a_stop_without_later_sensor_ticks() {
        let mut engine = ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::ThetaGammaPac)
            .expect("engine");
        engine.manual_safety_stop(0.0).expect("stop");
        engine.render_quantum(128, 0.0).expect("ramp start");
        assert!((engine.safety_scales().audio - 1.0).abs() < 1.0e-12);
        assert!((engine.safety_scales().haptic - 1.0).abs() < 1.0e-12);
        engine.render_quantum(128, 1_500.0).expect("ramp middle");
        assert!((engine.safety_scales().audio - 0.5).abs() < 1.0e-12);
        assert!((engine.safety_scales().haptic - 0.5).abs() < 1.0e-12);
        engine.render_quantum(128, 3_000.0).expect("ramp end");
        assert_eq!(engine.safety_scales().audio, 0.0);
        assert_eq!(engine.safety_scales().haptic, 0.0);
        assert_eq!(engine.safety_scales().optical, 0.0);
    }

    #[test]
    fn a_backwards_render_clock_fails_closed_to_silence() {
        let mut engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        engine.manual_safety_stop(5_000.0).expect("stop");
        engine
            .render_quantum(128, 1_000.0)
            .expect("refused clock writes silence");
        assert!(engine.left_output(128).iter().all(|sample| *sample == 0.0));
        assert!(engine.right_output(128).iter().all(|sample| *sample == 0.0));
        assert_eq!(
            engine.safety_state(),
            crate::SafetySupervisorState::GroundingRamp
        );
    }
}
