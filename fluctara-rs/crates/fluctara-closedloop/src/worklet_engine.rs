// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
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
//! 2. [`CompiledKuramotoV1`](fluctara_physics::CompiledKuramotoV1) conduction-delayed
//!    Kuramoto-Sakaguchi-PRC co-evolution with forward-latency sensor observations ($H_{ik}$),
//! 3. [`StudioTonalStream`](fluctara_audio::StudioTonalStream) and
//!    [`StudioNoiseStream`](fluctara_audio::StudioNoiseStream) zero-allocation stereo PCM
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

use core::f64::consts::{PI, TAU};
use fluctara_audio::{
    MAX_STUDIO_BLOCK_FRAMES, NoiseColor, StudioNoiseStream, StudioTonalConfig, StudioTonalStream,
};
use fluctara_physics::{
    COMPILED_KURAMOTO_MODEL_NAME, COMPILED_KURAMOTO_MODEL_VERSION, COMPILED_KURAMOTO_SCHEMA_V1,
    CompiledDirectedEdge, CompiledKuramotoProgramV1, CompiledKuramotoV1, CompiledObjectiveKind,
    ObservationProjectionLink, PrcKind, RuntimeSensorObservation, StimulusChannelSpec,
    StimulusCouplingLink,
};
use fluctara_signal::{
    ChannelProjectionConfig, MAX_REALTIME_SLOTS, PhaseEstimatorMode, RealtimeChannelProjection,
    RealtimeQualityFlag, SensorProjector, SensorProjectorError, SensorRoutingTier,
};

/// Maximum frames rendered in a single real-time worklet quantum call (`<= 4096`).
pub const MAX_WORKLET_QUANTUM_FRAMES: usize = 4_096;

/// Maximum samples staged in one real-time ring-buffer ingestion call.
pub const MAX_STAGED_SENSOR_SAMPLES: usize = 1_024;

/// Maximum total sensor-to-ear latency in milliseconds admitted for Tier-1 cortical phase-locking.
pub const TIER1_MAX_TOTAL_LATENCY_MS: f64 = 40.0;

/// Raised-cosine / linear de-click envelope ramp duration in seconds (`12 ms`).
pub const GATE_SLEW_SECONDS: f64 = 0.012;

/// Number of `f64` elements in the exported worklet telemetry slice.
pub const CLOSEDLOOP_TELEMETRY_LEN: usize = 16;

/// Default `50 ms` pink-noise burst duration in seconds for Slow-Wave Sleep `PLAS`.
pub const SWS_PLAS_BURST_SECONDS: f64 = 0.050;

/// Default `5 ms` raised-cosine onset/offset edge in seconds for Slow-Wave Sleep `PLAS`.
pub const SWS_PLAS_EDGE_SECONDS: f64 = 0.005;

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
}

/// Numeric wire encoding of [`ClosedLoopTrustGate`] admission decisions.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u32)]
pub enum TrustAdmissionCode {
    /// Contiguous fresh sensor data admits closed-loop actuation.
    Admit = 0,
    /// Recoverable pause; output slews smoothly to silence until a contiguous packet arrives.
    Hold = 1,
    /// Latched refusal after sustained untrusted packets or staleness; requires explicit [`ClosedLoopTrustGate::reset`].
    Off = 2,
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

/// Real-time Rust twin of `fluctara.closedloop.trust.ControlTrustGate`.
#[derive(Debug, Clone)]
pub struct ClosedLoopTrustGate {
    max_consecutive_untrusted: u32,
    max_stale_ms: f64,
    consecutive_untrusted: u32,
    last_admitted_ms: Option<f64>,
    latched_off: bool,
    ring_overflow_slots: u64,
}

impl Default for ClosedLoopTrustGate {
    fn default() -> Self {
        Self::new(3, 2_000.0)
    }
}

impl ClosedLoopTrustGate {
    /// Construct a trust gate with explicit consecutive-untrusted and staleness bounds.
    #[must_use]
    pub fn new(max_consecutive_untrusted: u32, max_stale_ms: f64) -> Self {
        Self {
            max_consecutive_untrusted: max_consecutive_untrusted.max(1),
            max_stale_ms: if max_stale_ms.is_finite() && max_stale_ms > 0.0 {
                max_stale_ms
            } else {
                2_000.0
            },
            consecutive_untrusted: 0,
            last_admitted_ms: None,
            latched_off: false,
            ring_overflow_slots: 0,
        }
    }

    /// Return whether the gate has latched [`TrustAdmissionCode::Off`].
    #[must_use]
    pub const fn is_off(&self) -> bool {
        self.latched_off
    }

    /// Return the cumulative count of dropped sensor ring slots observed since the last reset.
    #[must_use]
    pub const fn ring_overflow_slots(&self) -> u64 {
        self.ring_overflow_slots
    }

    /// Clear all trust counters and unlatch [`TrustAdmissionCode::Off`].
    pub fn reset(&mut self) {
        self.consecutive_untrusted = 0;
        self.last_admitted_ms = None;
        self.latched_off = false;
        self.ring_overflow_slots = 0;
    }

    /// Latch [`TrustAdmissionCode::Off`] when the lock-free sensor ring drops one or more slots.
    ///
    /// Any positive `dropped_slots` delta indicates a real-time stream discontinuity before the
    /// estimator saw those samples, so the gate latches `Off` until [`Self::reset`] is invoked.
    /// A zero delta carries no frame and delegates to [`Self::evaluate_silence`] at `now_ms`,
    /// latching `Off` once the stream exceeds `max_stale_ms` and never admitting on its own.
    pub fn report_ring_overflow(&mut self, dropped_slots: u32, now_ms: f64) -> TrustAdmissionCode {
        if dropped_slots > 0 {
            self.ring_overflow_slots = self
                .ring_overflow_slots
                .saturating_add(u64::from(dropped_slots));
            self.latched_off = true;
            return TrustAdmissionCode::Off;
        }
        self.evaluate_silence(now_ms)
    }

    /// Evaluate admission when no sensor frame has arrived at `now_ms`.
    ///
    /// Matches `fluctara.closedloop.trust.ControlTrustGate.evaluate_silence`: returns
    /// [`TrustAdmissionCode::Off`] when latched or stale beyond `max_stale_ms`, otherwise
    /// [`TrustAdmissionCode::Hold`]. Silence never admits on its own.
    pub fn evaluate_silence(&mut self, now_ms: f64) -> TrustAdmissionCode {
        if self.latched_off {
            return TrustAdmissionCode::Off;
        }
        if self.is_stale(now_ms) {
            self.latched_off = true;
            return TrustAdmissionCode::Off;
        }
        TrustAdmissionCode::Hold
    }

    /// Update trust state on an incoming sensor packet at `now_ms`.
    pub fn evaluate_packet(
        &mut self,
        quality_flag: RealtimeQualityFlag,
        now_ms: f64,
    ) -> TrustAdmissionCode {
        if self.latched_off {
            return TrustAdmissionCode::Off;
        }
        let safe_now = if now_ms.is_finite() { now_ms } else { 0.0 };
        if quality_flag == RealtimeQualityFlag::Normal {
            self.consecutive_untrusted = 0;
            self.last_admitted_ms = Some(safe_now);
            return TrustAdmissionCode::Admit;
        }
        self.consecutive_untrusted = self.consecutive_untrusted.saturating_add(1);
        if self.consecutive_untrusted > self.max_consecutive_untrusted || self.is_stale(safe_now) {
            self.latched_off = true;
            return TrustAdmissionCode::Off;
        }
        TrustAdmissionCode::Hold
    }

    /// Evaluate admission at the start of an audio render quantum at `now_ms`.
    pub fn evaluate_quantum(&mut self, now_ms: f64) -> TrustAdmissionCode {
        if self.latched_off {
            return TrustAdmissionCode::Off;
        }
        let Some(_last) = self.last_admitted_ms else {
            return TrustAdmissionCode::Hold;
        };
        if self.is_stale(now_ms) {
            self.latched_off = true;
            return TrustAdmissionCode::Off;
        }
        if self.consecutive_untrusted > 0 {
            return TrustAdmissionCode::Hold;
        }
        TrustAdmissionCode::Admit
    }

    fn is_stale(&self, now_ms: f64) -> bool {
        let Some(last) = self.last_admitted_ms else {
            return false;
        };
        !now_ms.is_finite() || (now_ms - last) > self.max_stale_ms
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
    /// Compiled Kuramoto program JSON failed schema or invariant validation.
    InvalidKuramotoProgram(&'static str),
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
            Self::InvalidKuramotoProgram(msg) => write!(f, "{msg}"),
        }
    }
}

impl std::error::Error for ClosedLoopEngineError {}

impl From<SensorProjectorError> for ClosedLoopEngineError {
    fn from(value: SensorProjectorError) -> Self {
        Self::Projector(value)
    }
}

#[derive(Debug, Clone)]
struct SwsPlasState {
    target_phase_rad: f64,
    min_amplitude_uv: f64,
    refractory_s: f64,
    pause_s: f64,
    max_pulses_per_train: u32,
    pulses_in_train: u32,
    cooldown_remaining_samples: usize,
    burst_total_samples: usize,
    burst_edge_samples: usize,
    burst_cursor: usize,
    burst_active: bool,
    prev_phase_err: Option<f64>,
    burst_count: u64,
}

impl SwsPlasState {
    fn new(sample_rate: u32) -> Self {
        let sr = f64::from(sample_rate);
        let burst_total_samples = ((SWS_PLAS_BURST_SECONDS * sr).round() as usize).max(4);
        let burst_edge_samples =
            ((SWS_PLAS_EDGE_SECONDS * sr).round() as usize).clamp(1, burst_total_samples / 2);
        Self {
            target_phase_rad: wrap_tau(TAU - 0.35),
            min_amplitude_uv: 15.0,
            refractory_s: 0.80,
            pause_s: 2.35,
            max_pulses_per_train: 2,
            pulses_in_train: 0,
            cooldown_remaining_samples: 0,
            burst_total_samples,
            burst_edge_samples,
            burst_cursor: 0,
            burst_active: false,
            prev_phase_err: None,
            burst_count: 0,
        }
    }

    fn reset(&mut self) {
        self.pulses_in_train = 0;
        self.cooldown_remaining_samples = 0;
        self.burst_cursor = 0;
        self.burst_active = false;
        self.prev_phase_err = None;
        self.burst_count = 0;
    }

    #[inline]
    fn burst_window(&self) -> f64 {
        if !self.burst_active || self.burst_cursor >= self.burst_total_samples {
            return 0.0;
        }
        let n = self.burst_cursor;
        let total = self.burst_total_samples;
        let edge = self.burst_edge_samples;
        if n < edge {
            0.5 * (1.0 - libm::cos(PI * (n as f64) / (edge as f64)))
        } else if n >= total - edge {
            let rem = total - 1 - n;
            0.5 * (1.0 - libm::cos(PI * (rem as f64) / (edge as f64)))
        } else {
            1.0
        }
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
    projector: SensorProjector,
    kuramoto: CompiledKuramotoV1,
    kuramoto_accum_s: f64,
    tonal_stream: StudioTonalStream,
    noise_stream: StudioNoiseStream,
    plas: SwsPlasState,
    pac: PacParams,
    rsa: RsaParams,
    slot_projections: [Option<RealtimeChannelProjection>; MAX_REALTIME_SLOTS],
    gate_gain: f64,
    gate_slew_step: f64,
    last_packet_enqueue_ms: Option<f64>,
    last_actuation_latency_ms: f64,
    ingested_packets: u64,
    rendered_frames: u64,
    left_buf: Vec<f32>,
    right_buf: Vec<f32>,
    noise_buf: Vec<f32>,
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

        let noise_stream = StudioNoiseStream::new(0x51F1_7A33, NoiseColor::Pink, 0.35)
            .map_err(|_| ClosedLoopEngineError::InvalidSampleRate(sample_rate))?;

        let mut projector = SensorProjector::new();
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
        let stim_len = kuramoto.program().stimulus_channels.len();

        let gate_slew_step = 1.0 / (GATE_SLEW_SECONDS * f64::from(sample_rate)).max(1.0);

        let mut engine = Self {
            sample_rate,
            mode,
            route_profile: AudioRouteLatencyProfile::default(),
            trust_gate: ClosedLoopTrustGate::default(),
            projector,
            kuramoto,
            kuramoto_accum_s: 0.0,
            tonal_stream,
            noise_stream,
            plas: SwsPlasState::new(sample_rate),
            pac: PacParams::default(),
            rsa: RsaParams::default(),
            slot_projections: [None; MAX_REALTIME_SLOTS],
            gate_gain: 0.0,
            gate_slew_step,
            last_packet_enqueue_ms: None,
            last_actuation_latency_ms: 0.0,
            ingested_packets: 0,
            rendered_frames: 0,
            left_buf: vec![0.0_f32; MAX_WORKLET_QUANTUM_FRAMES],
            right_buf: vec![0.0_f32; MAX_WORKLET_QUANTUM_FRAMES],
            noise_buf: vec![0.0_f32; MAX_WORKLET_QUANTUM_FRAMES],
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

    /// Switch actuation mode without resetting oscillator or filter state.
    pub fn set_mode(&mut self, mode: ClosedLoopActuationMode) {
        self.mode = mode;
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
        Ok(())
    }

    /// Hot-unplug real-time sensor slot `slot_idx` and zero its bound Kuramoto observation weight.
    pub fn unplug_sensor_slot(&mut self, slot_idx: usize) {
        if slot_idx < MAX_REALTIME_SLOTS {
            self.slot_projections[slot_idx] = None;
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
    pub fn reset_trust(&mut self) {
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
        let proj = self.projector.ingest_realtime_slot(
            slot_idx,
            samples,
            sample_rate_hz,
            clock_uncertainty_ns,
            quality_flag,
        )?;
        self.slot_projections[slot_idx] = Some(proj);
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

        let trust = self.trust_gate.evaluate_quantum(host_now_ms);
        let active_proj = self.active_projection_for_mode();

        let (tier, sensor_lat_s, mut phase_rad, omega_rad_s, amplitude, quality, delta_phi_rad) =
            match active_proj {
                Some(p) => (
                    p.tier,
                    p.latency_s,
                    p.phase_rad,
                    p.omega_rad_s,
                    p.amplitude,
                    p.quality,
                    p.delta_phi_rad,
                ),
                None => (SensorRoutingTier::Inactive, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            };

        let total_latency_ms = sensor_lat_s * 1_000.0 + self.route_profile.output_latency_ms;
        let refusal = if self.mode.requires_tier1_latency() {
            if self.route_profile.is_bluetooth_a2dp {
                RouteRefusalCode::BluetoothA2dpRefused
            } else if !self.route_profile.latency_measured {
                RouteRefusalCode::RouteLatencyUnmeasured
            } else if total_latency_ms > TIER1_MAX_TOTAL_LATENCY_MS {
                RouteRefusalCode::TotalLatencyExceeded40Ms
            } else if active_proj.is_some() && tier != SensorRoutingTier::Tier1SubCyclePhaseLock {
                RouteRefusalCode::Tier2InsufficientForSubCycle
            } else {
                RouteRefusalCode::None
            }
        } else {
            RouteRefusalCode::None
        };

        let sensor_active = match self.mode {
            ClosedLoopActuationMode::SwsPlas | ClosedLoopActuationMode::ThetaGammaPac => {
                tier == SensorRoutingTier::Tier1SubCyclePhaseLock
            }
            ClosedLoopActuationMode::RsaBaroreflex => {
                matches!(
                    tier,
                    SensorRoutingTier::Tier1SubCyclePhaseLock
                        | SensorRoutingTier::Tier2MacroControl
                )
            }
        };
        let admitted = trust == TrustAdmissionCode::Admit
            && refusal == RouteRefusalCode::None
            && sensor_active;
        let target_gate = if admitted { 1.0 } else { 0.0 };

        if host_now_ms.is_finite()
            && let Some(enq_ms) = self.last_packet_enqueue_ms.take()
        {
            self.last_actuation_latency_ms = (host_now_ms - enq_ms).max(0.0) + quantum_ms;
        }

        let total_lat_s = total_latency_ms * 1.0e-3;
        let mut last_ear_phase = wrap_tau(phase_rad + omega_rad_s * total_lat_s);
        let mut last_env = 0.0_f64;

        match self.mode {
            ClosedLoopActuationMode::SwsPlas => {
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

                    if self.plas.cooldown_remaining_samples > 0 {
                        self.plas.cooldown_remaining_samples -= 1;
                    }

                    if admitted
                        && !self.plas.burst_active
                        && self.plas.cooldown_remaining_samples == 0
                        && amplitude >= self.plas.min_amplitude_uv
                        && let Some(prev_err) = self.plas.prev_phase_err
                        && prev_err < 0.0
                        && phase_err >= 0.0
                        && (phase_err - prev_err) < PI
                    {
                        self.plas.burst_active = true;
                        self.plas.burst_cursor = 0;
                        self.plas.pulses_in_train += 1;
                        self.plas.burst_count += 1;
                        if self.plas.pulses_in_train >= self.plas.max_pulses_per_train {
                            self.plas.pulses_in_train = 0;
                            self.plas.cooldown_remaining_samples = pause_samples;
                        } else {
                            self.plas.cooldown_remaining_samples = refractory_samples;
                        }
                    }
                    self.plas.prev_phase_err = if admitted { Some(phase_err) } else { None };

                    let win = self.plas.burst_window() * self.gate_gain;
                    last_env = win;
                    let sample = (f64::from(self.noise_buf[idx]) * win) as f32;
                    self.left_buf[idx] = sample;
                    self.right_buf[idx] = sample;

                    if self.plas.burst_active {
                        self.plas.burst_cursor += 1;
                        if self.plas.burst_cursor >= self.plas.burst_total_samples {
                            self.plas.burst_active = false;
                        }
                    }
                    phase_rad = wrap_tau(phase_rad + omega_rad_s * dt_sample);
                }
            }
            ClosedLoopActuationMode::ThetaGammaPac => {
                let _ = self.tonal_stream.set_frequencies_and_amplitude(
                    self.pac.carrier_hz,
                    self.pac.carrier_hz + self.pac.gamma_beat_hz,
                    self.pac.gamma_beat_hz,
                    self.pac.base_amplitude,
                );
                let _ = self
                    .tonal_stream
                    .generate_into(&mut self.left_buf[..frames], &mut self.right_buf[..frames]);

                // Blend forward-projected EEG theta phase with CompiledKuramotoV1 theta node (idx 1)
                // weighted by estimator quality for smooth flywheel continuity across packet boundaries.
                let kuramoto_theta = self.kuramoto.phases().get(1).copied().unwrap_or(0.0);

                for idx in 0..frames {
                    self.slew_gate(target_gate);
                    let sensor_ear = wrap_tau(phase_rad + omega_rad_s * total_lat_s);
                    let (ss, cs) = libm::sincos(sensor_ear);
                    let (sk, ck) =
                        libm::sincos(kuramoto_theta + omega_rad_s * (idx as f64) * dt_sample);
                    let w_s = quality.clamp(0.0, 1.0);
                    let blended_theta = wrap_tau(libm::atan2(
                        w_s * ss + (1.0 - w_s) * sk,
                        w_s * cs + (1.0 - w_s) * ck,
                    ));
                    last_ear_phase = blended_theta;

                    let half_cos =
                        0.5 * (1.0 + libm::cos(blended_theta - self.pac.target_theta_phase_rad));
                    let pac_bell = half_cos * half_cos;
                    let mod_env = ((1.0 - self.pac.modulation_depth)
                        + self.pac.modulation_depth * pac_bell)
                        * self.gate_gain;
                    last_env = mod_env;
                    self.left_buf[idx] = (f64::from(self.left_buf[idx]) * mod_env) as f32;
                    self.right_buf[idx] = (f64::from(self.right_buf[idx]) * mod_env) as f32;
                    phase_rad = wrap_tau(phase_rad + omega_rad_s * dt_sample);
                }
            }
            ClosedLoopActuationMode::RsaBaroreflex => {
                // Convert cardiac beat rate (~1 Hz IBI) or direct 0.1 Hz respiratory wave into
                // 0.1 Hz baroreflex pacing phase; when driven by cardiac RR intervals (~0.8-1.5 Hz),
                // fold harmonic cardiac phase onto the 6-breaths/min (0.10 Hz) Vaschillo resonance
                // coupled to the autonomic Kuramoto oscillator (idx 3).
                let kuramoto_rsa = self.kuramoto.phases().get(3).copied().unwrap_or(0.0);
                let breath_omega = if omega_rad_s > TAU * 0.35 {
                    TAU * 0.10
                } else if omega_rad_s > 0.0 {
                    omega_rad_s
                } else {
                    TAU * 0.10
                };
                let start_phase = if omega_rad_s > TAU * 0.35 {
                    // Couple live cardiac IBI variability (deviation from 1000 ms) into Kuramoto RSA phase.
                    let rr_dev_rad = ((amplitude - 1_000.0) / 250.0).clamp(-1.0, 1.0) * 0.5;
                    wrap_tau(kuramoto_rsa + rr_dev_rad)
                } else {
                    wrap_tau(phase_rad + breath_omega * total_lat_s)
                };

                let mid_phase =
                    wrap_tau(start_phase + 0.5 * (frames as f64) * breath_omega * dt_sample);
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
            }
        }

        // Advance projected phase state on the active slot across the rendered quantum so consecutive
        // quanta between sensor packets remain continuous without step jumps.
        let primary_slot = self.mode.primary_slot();
        if let Some(ref mut p) = self.slot_projections[primary_slot] {
            p.phase_rad = wrap_tau(p.phase_rad + p.omega_rad_s * (frames as f64) * dt_sample);
        } else if self.mode == ClosedLoopActuationMode::RsaBaroreflex
            && let Some(ref mut p) = self.slot_projections[3]
        {
            p.phase_rad = wrap_tau(p.phase_rad + p.omega_rad_s * (frames as f64) * dt_sample);
        }

        // Co-evolve the internal CompiledKuramotoV1 twin across the quantum duration.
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
        let dt_k = self.kuramoto.program().dt_s;
        self.kuramoto_accum_s += (frames as f64) * dt_sample;
        let mut guard = 0_usize;
        while self.kuramoto_accum_s >= dt_k && guard < 256 {
            self.kuramoto.step_once();
            self.kuramoto_accum_s -= dt_k;
            guard += 1;
        }

        self.rendered_frames = self.rendered_frames.saturating_add(frames as u64);
        let eff_hz = if self.mode == ClosedLoopActuationMode::RsaBaroreflex
            && (omega_rad_s == 0.0 || omega_rad_s > TAU * 0.35)
        {
            0.10
        } else {
            omega_rad_s / TAU
        };
        self.refresh_telemetry(
            trust,
            tier,
            refusal,
            last_ear_phase,
            total_latency_ms,
            last_env,
        );
        self.telemetry[6] = quality;
        self.telemetry[7] = delta_phi_rad;
        self.telemetry[13] = eff_hz;
        Ok(())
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

#[inline]
fn target_theta_rad_ok(val: f64) -> bool {
    val.is_finite()
}

fn default_worklet_kuramoto_program() -> CompiledKuramotoProgramV1 {
    CompiledKuramotoProgramV1 {
        schema: COMPILED_KURAMOTO_SCHEMA_V1.to_owned(),
        model_name: COMPILED_KURAMOTO_MODEL_NAME.to_owned(),
        model_version: COMPILED_KURAMOTO_MODEL_VERSION.to_owned(),
        program_sha256: "7f4a2e91c80b3d5619a4f08e2c7b6d1350a9e4f281c7d30b6e95a214c8f0d371"
            .to_owned(),
        calibrated: false,
        passport_sha256: None,
        iaf_source_record_id: None,
        breath_resonance_source_record_id: None,
        illustrative: true,
        frequency_recipe: "closedloop_worklet_4node_default_v1".to_owned(),
        seed: 0xC105_ED10_09F4_01A7,
        dt_s: 0.001,
        objective: CompiledObjectiveKind::PhaseSynchronisation,
        node_names: vec![
            "frontal_slow_oscillation".to_owned(),
            "hippocampal_cortical_theta".to_owned(),
            "auditory_cortical_gamma".to_owned(),
            "cardiorespiratory_baroreflex".to_owned(),
        ],
        omega_rad_s: vec![TAU * 0.85, TAU * 6.0, TAU * 40.0, TAU * 0.10],
        sigma: vec![0.02, 0.03, 0.04, 0.01],
        prc_kinds: vec![
            PrcKind::TypeI,
            PrcKind::TypeIi,
            PrcKind::TypeIi,
            PrcKind::TypeI,
        ],
        initial_phases_rad: vec![0.0, 0.5, 1.0, 0.0],
        edges: vec![
            CompiledDirectedEdge {
                src: 0,
                dst: 1,
                coupling_rad_s: 1.2,
                delay_s: 0.012,
                phase_offset_rad: 0.0,
                plastic: false,
            },
            CompiledDirectedEdge {
                src: 1,
                dst: 2,
                coupling_rad_s: 2.0,
                delay_s: 0.006,
                phase_offset_rad: 0.0,
                plastic: false,
            },
            CompiledDirectedEdge {
                src: 3,
                dst: 1,
                coupling_rad_s: 0.8,
                delay_s: 0.025,
                phase_offset_rad: 0.0,
                plastic: false,
            },
            CompiledDirectedEdge {
                src: 1,
                dst: 0,
                coupling_rad_s: 0.9,
                delay_s: 0.012,
                phase_offset_rad: 0.0,
                plastic: false,
            },
        ],
        stimulus_channels: vec![StimulusChannelSpec {
            channel_id: "acoustic_worklet_drive".to_owned(),
            initial_phase_rad: 0.0,
            omega_rad_s: TAU * 6.0,
            drive: 0.0,
        }],
        stimulus_links: vec![
            StimulusCouplingLink {
                osc_idx: 0,
                stim_idx: 0,
                gain_rad_s: 1.5,
                phase_offset_rad: 0.0,
            },
            StimulusCouplingLink {
                osc_idx: 1,
                stim_idx: 0,
                gain_rad_s: 2.2,
                phase_offset_rad: 0.0,
            },
            StimulusCouplingLink {
                osc_idx: 2,
                stim_idx: 0,
                gain_rad_s: 2.5,
                phase_offset_rad: 0.0,
            },
            StimulusCouplingLink {
                osc_idx: 3,
                stim_idx: 0,
                gain_rad_s: 1.1,
                phase_offset_rad: 0.0,
            },
        ],
        observation_channel_count: 4,
        observation_links: vec![
            ObservationProjectionLink {
                osc_idx: 0,
                obs_idx: 0,
                weight_rad_s: 3.5,
            },
            ObservationProjectionLink {
                osc_idx: 1,
                obs_idx: 1,
                weight_rad_s: 4.0,
            },
            ObservationProjectionLink {
                osc_idx: 3,
                obs_idx: 2,
                weight_rad_s: 3.0,
            },
            ObservationProjectionLink {
                osc_idx: 2,
                obs_idx: 3,
                weight_rad_s: 2.5,
            },
        ],
        target_indices: vec![0, 1, 2, 3],
        cluster_indices: vec![],
        metastability_window: 64,
        plasticity_enabled: false,
        plasticity_eta: 0.0,
        plasticity_decay: 0.0,
        plasticity_beta_rad: 0.0,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sws_plas_fires_two_pulse_upstate_bursts_and_enforces_refractory_pause() {
        let mut engine =
            ClosedLoopAudioEngine::new(48_000, ClosedLoopActuationMode::SwsPlas).expect("engine");
        engine
            .set_route_profile(AudioRouteLatencyProfile::measured(6.0, false))
            .expect("route");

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
        engine.set_mode(ClosedLoopActuationMode::RsaBaroreflex);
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

    #[test]
    fn trust_gate_matches_shared_python_rust_parity_vectors() {
        let raw = include_str!("../../../../tests/fixtures/closedloop_trust_vectors.json");
        let doc: serde_json::Value = serde_json::from_str(raw).expect("valid parity vectors JSON");
        assert_eq!(
            doc["schema"].as_str(),
            Some("fluctara.closedloop-trust-parity-vectors.v1")
        );
        let scenarios = doc["scenarios"].as_array().expect("scenarios array");
        assert!(!scenarios.is_empty());

        for scenario in scenarios {
            let name = scenario["name"].as_str().expect("scenario name");
            let max_untrusted = scenario["max_consecutive_untrusted"]
                .as_u64()
                .expect("max_consecutive_untrusted") as u32;
            let max_stale_ms = scenario["max_stale_ms"].as_f64().expect("max_stale_ms");
            let mut gate = ClosedLoopTrustGate::new(max_untrusted, max_stale_ms);

            for (idx, ev) in scenario["events"]
                .as_array()
                .expect("events")
                .iter()
                .enumerate()
            {
                let op = ev["op"].as_str().expect("op");
                let actual = match op {
                    "packet" => {
                        let flag = match ev["quality"].as_str().expect("quality") {
                            "normal" => RealtimeQualityFlag::Normal,
                            "warning" => RealtimeQualityFlag::Warning,
                            "invalid" => RealtimeQualityFlag::Invalid,
                            other => panic!("unknown quality {other} in {name}[{idx}]"),
                        };
                        Some(gate.evaluate_packet(flag, ev["now_ms"].as_f64().expect("now_ms")))
                    }
                    "silence" => {
                        Some(gate.evaluate_silence(ev["now_ms"].as_f64().expect("now_ms")))
                    }
                    "ring_overflow" => Some(gate.report_ring_overflow(
                        ev["dropped_slots"].as_u64().expect("dropped_slots") as u32,
                        ev["now_ms"].as_f64().expect("now_ms"),
                    )),
                    "reset" => {
                        gate.reset();
                        None
                    }
                    other => panic!("unknown op {other} in {name}[{idx}]"),
                };
                if let Some(code) = actual {
                    let expected = match ev["expect"].as_str().expect("expect") {
                        "admit" => TrustAdmissionCode::Admit,
                        "hold" => TrustAdmissionCode::Hold,
                        "off" => TrustAdmissionCode::Off,
                        other => panic!("unknown expect {other} in {name}[{idx}]"),
                    };
                    assert_eq!(code, expected, "admission mismatch in {name}[{idx}]");
                }
                assert_eq!(
                    gate.is_off(),
                    ev["is_off"].as_bool().expect("is_off"),
                    "is_off mismatch in {name}[{idx}]"
                );
                assert_eq!(
                    gate.ring_overflow_slots(),
                    ev["overflow_slots"].as_u64().expect("overflow_slots"),
                    "overflow_slots mismatch in {name}[{idx}]"
                );
            }
        }
    }
}
