// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Data-Compiled Conduction-Delayed Kuramoto-Sakaguchi-PRC Engine

//! Heterogeneous conduction-delayed Kuramoto-Sakaguchi-PRC stochastic oscillator network.
//!
//! [`CompiledKuramotoV1`] integrates $N \in [2, 64]$ coupled phase oscillators under
//! exact conduction delays $\tau_{ij} \ge 0$, intrinsic Sakaguchi phase frustration
//! $\alpha_{ij}^0$, Type-I or Type-II Phase Response Curves (PRCs), runtime-attachable
//! biometric observation projections $H_{ik}$ with latency forward-projection, and
//! optional bounded spike-timing-dependent plasticity (STDP) on selected edges.
//!
//! ### Numerical Scheme and Complexity
//!
//! - **Conduction-delay history ring:** Each node stores a bounded circular history of
//!   past $(\sin\theta_j, \cos\theta_j)$ samples, so delayed coupling reads
//!   $\theta_j(t - \tau_{ij})$ without assuming node $j$ oscillates at its uncoupled
//!   natural rate $\omega_j$. Fractional-step delays linearly interpolate adjacent
//!   $(\sin\theta_j, \cos\theta_j)$ samples without per-edge `hypot` renormalisation,
//!   introducing a bounded chord shrinkage of at most $1 - \cos(\omega_j \Delta t / 2)$
//!   (about $0.79\,\%$ at $40\,\text{Hz}$ and $\Delta t = 1\,\text{ms}$).
//! - **Compressed-sparse-row (CSR) edge sweep:** Directed edges $e = (j \to i)$ are
//!   grouped by target row $i$ with precomputed $(A_e, B_e) = K_e(\cos\alpha_e^0, \sin\alpha_e^0)$.
//!   One stochastic Heun step evaluates drift twice (predictor and corrector), requiring
//!   $2N$ calls to [`libm::sincos`] for the oscillator state plus $\mathcal{O}(|E|)$
//!   pure fused arithmetic across edges.
//! - **Cross-target bit determinism:** Every transcendental and remainder operation uses
//!   the pure-Rust [`libm`] crate alongside a self-contained 128-bit `Pcg64Mcg`
//!   generator and Marsaglia polar normal sampler, yielding identical IEEE-754 `f64`
//!   phase bit patterns across `x86_64`, PyO3, and `wasm32-unknown-unknown`.
//!
//! ### Scientific Scope Boundary
//!
//! All state variables, order parameters, and plastic coupling trajectories represent
//! computational hypotheses over a mathematical oscillator graph. Execution neither
//! measures biological tissue nor establishes clinical or therapeutic efficacy.

use core::f64::consts::{FRAC_PI_2, PI, TAU};
use serde::{Deserialize, Serialize};

/// Canonical model identifier included in every snapshot and response.
pub const COMPILED_KURAMOTO_MODEL_NAME: &str = "fluctara.compiled-kuramoto-sakaguchi-prc";

/// Semantic model version of [`CompiledKuramotoV1`].
pub const COMPILED_KURAMOTO_MODEL_VERSION: &str = "1.0.0";

/// JSON schema tag required on serialised [`CompiledKuramotoProgramV1`] artefacts.
pub const COMPILED_KURAMOTO_SCHEMA_V1: &str = "fluctara.compiled-kuramoto-program.v1";

/// Minimum number of coupled oscillators in a compiled program.
pub const MIN_OSCILLATORS: usize = 2;

/// Maximum number of coupled oscillators admitted at the compiler/runtime boundary.
pub const MAX_OSCILLATORS: usize = 64;

/// Maximum number of external sensory/actuation channels $M$.
pub const MAX_STIMULUS_CHANNELS: usize = 16;

/// Maximum number of runtime-attachable sensor observation channels $K$.
pub const MAX_OBSERVATION_CHANNELS: usize = 64;

/// Maximum per-node circular delay-ring length in integration steps.
pub const MAX_HISTORY_STEPS: usize = 4096;

/// Upper bound on directed coupling strength $K_{ij}$, in radians per second.
pub const MAX_COUPLING_RAD_S: f64 = 50.0;

/// Upper bound on axonal or autonomic conduction delay $\tau_{ij}$, in seconds.
pub const MAX_DELAY_S: f64 = 0.250;

/// Upper bound on additive Wiener diffusion $\sigma_i$, in $\text{rad}/\sqrt{\text{s}}$.
pub const MAX_NOISE_SIGMA: f64 = 20.0;

/// Minimum admitted integration step $\Delta t$, in seconds.
pub const MIN_DT_S: f64 = 1.0e-5;

/// Maximum admitted integration step $\Delta t$, in seconds.
pub const MAX_DT_S: f64 = 0.050;

/// Maximum absolute natural or stimulus angular velocity $|\omega|$, in radians per second.
pub const MAX_OMEGA_RAD_S: f64 = 2_000.0;

/// Maximum STDP learning rate $\eta$, in radians per second squared.
pub const MAX_PLASTICITY_ETA: f64 = 5.0;

/// Maximum STDP weight decay factor $\gamma_{\text{decay}}$ (dimensionless).
pub const MAX_PLASTICITY_DECAY: f64 = 10.0;

/// Maximum sliding window length (in steps) for Shanahan metastability $\mathcal{M}$.
pub const MAX_METASTABILITY_WINDOW: usize = 512;

fn sort_csr_triples(items: &mut [(usize, usize, usize)]) {
    let n = items.len();
    if n < 2 {
        return;
    }
    let sift = |arr: &mut [(usize, usize, usize)], mut root: usize, end: usize| {
        while root * 2 + 1 < end {
            let mut child = root * 2 + 1;
            if child + 1 < end && arr[child] < arr[child + 1] {
                child += 1;
            }
            if arr[root] < arr[child] {
                arr.swap(root, child);
                root = child;
            } else {
                break;
            }
        }
    };
    for start in (0..n / 2).rev() {
        sift(items, start, n);
    }
    for end in (1..n).rev() {
        items.swap(0, end);
        sift(items, 0, end);
    }
}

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

/// Infinitesimal Phase Response Curve (iPRC) family governing oscillator sensitivity $\mathcal{Z}_i(\theta_i)$.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PrcKind {
    /// Non-negative monophasic Type-I SNIC excitability $\mathcal{Z}_{\text{I}}(\theta) = 1 - \cos\theta \ge 0$,
    /// vanishing at $\theta = 0$ and peaking at $\theta = \pi$
    /// (Ermentrout, *Neural Comput.* 8(5):979–1001, 1996).
    TypeI,
    /// Biphasic Type-II resonator sensitivity $\mathcal{Z}_{\text{II}}(\theta) = -\sin\theta \in [-1, 1]$,
    /// delaying phase on $\theta \in (0, \pi)$ and advancing phase on $\theta \in (\pi, 2\pi)$
    /// (Hansel, Mato & Meunier, *Neural Comput.* 7(2):307–337, 1995).
    TypeIi,
}

impl PrcKind {
    #[inline]
    fn evaluate(self, sin_theta: f64, cos_theta: f64) -> f64 {
        match self {
            Self::TypeI => 1.0 - cos_theta,
            Self::TypeIi => -sin_theta,
        }
    }
}

/// Mathematical control objective selected for closed-loop carrier phase recommendations.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CompiledObjectiveKind {
    /// Increase phase coherence $R_{\mathcal{S}}$ across `target_indices`.
    PhaseSynchronisation,
    /// Apply $M$-phase staggered stimulation across `cluster_indices` to reduce $R_{\mathcal{C}}$.
    ClusterDesynchronisation,
}

/// Semantic closed-loop rhythm role declared on an oscillator node.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum OscillatorRole {
    /// Cortical slow oscillation (`0.5–2.0 Hz`) for Slow-Wave Sleep PLAS.
    SlowOscillation,
    /// Hippocampal or cortical theta rhythm (`4–8 Hz`) for Theta-Gamma PAC.
    Theta,
    /// Auditory or cortical gamma carrier node (`30–80 Hz`).
    Gamma,
    /// Cardiorespiratory baroreflex / respiratory pacing rhythm (`~0.10 Hz`) for RSA.
    Respiratory,
}

impl OscillatorRole {
    #[inline]
    const fn bit_mask(self) -> u8 {
        match self {
            Self::SlowOscillation => 1 << 0,
            Self::Theta => 1 << 1,
            Self::Gamma => 1 << 2,
            Self::Respiratory => 1 << 3,
        }
    }

    /// Return the stable snake-case wire label for this oscillator role.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::SlowOscillation => "slow_oscillation",
            Self::Theta => "theta",
            Self::Gamma => "gamma",
            Self::Respiratory => "respiratory",
        }
    }

    /// Parse a canonical snake-case wire label into an [`OscillatorRole`].
    #[must_use]
    pub fn from_label(label: &str) -> Option<Self> {
        match label {
            "slow_oscillation" => Some(Self::SlowOscillation),
            "theta" => Some(Self::Theta),
            "gamma" => Some(Self::Gamma),
            "respiratory" => Some(Self::Respiratory),
            _ => None,
        }
    }
}

impl Serialize for OscillatorRole {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        serializer.serialize_str(self.as_str())
    }
}

impl<'de> Deserialize<'de> for OscillatorRole {
    fn deserialize<D: serde::Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct RoleVisitor;
        impl serde::de::Visitor<'_> for RoleVisitor {
            type Value = OscillatorRole;
            fn expecting(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
                f.write_str("oscillator role label")
            }
            fn visit_str<E: serde::de::Error>(self, v: &str) -> Result<Self::Value, E> {
                OscillatorRole::from_label(v).ok_or_else(|| E::custom("unknown oscillator role"))
            }
        }
        deserializer.deserialize_str(RoleVisitor)
    }
}

/// Directed structural/functional coupling edge $j \to i$ in a compiled program.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CompiledDirectedEdge {
    /// Source oscillator index $j \in [0, N)$.
    pub src: usize,
    /// Destination oscillator index $i \in [0, N)$, with $i \ne j$.
    pub dst: usize,
    /// Non-negative coupling gain $K_{ij} \in [0, K_{\max}]$, in radians per second.
    pub coupling_rad_s: f64,
    /// Non-negative conduction delay $\tau_{ij} \in [0, \tau_{\max}]$, in seconds.
    pub delay_s: f64,
    /// Intrinsic Sakaguchi phase frustration $\alpha_{ij}^0 \in [-\pi, \pi]$, in radians.
    #[serde(default)]
    pub phase_offset_rad: f64,
    /// Whether slow STDP updates may modify `coupling_rad_s` when plasticity is enabled.
    #[serde(default)]
    pub plastic: bool,
}

/// External actuation channel specification (auditory carrier, isochronic envelope, or pacer).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct StimulusChannelSpec {
    /// Stable descriptive identifier of the actuation channel.
    pub channel_id: String,
    /// Initial stimulus phase $\psi_m(0)$, in radians.
    pub initial_phase_rad: f64,
    /// Nominal stimulus angular velocity $\omega_{\text{stim},m}$, in radians per second.
    pub omega_rad_s: f64,
    /// Initial normalised drive envelope $u_m \in [0, 1]$.
    pub drive: f64,
}

/// Coupling link from stimulus channel $m$ into oscillator $i$.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct StimulusCouplingLink {
    /// Target oscillator index $i \in [0, N)$.
    pub osc_idx: usize,
    /// Source stimulus channel index $m \in [0, M)$.
    pub stim_idx: usize,
    /// Non-negative input gain $g_{im} \in [0, K_{\max}]$, in radians per second.
    pub gain_rad_s: f64,
    /// Target phase offset $\phi_{im}$, in radians (for example $\frac{2\pi m}{M}$ in staggered reset).
    #[serde(default)]
    pub phase_offset_rad: f64,
}

/// Sparse projection entry $H_{ik}$ mapping runtime sensor channel $k$ to oscillator $i$.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ObservationProjectionLink {
    /// Target oscillator index $i \in [0, N)$.
    pub osc_idx: usize,
    /// Sensor observation channel index $k \in [0, K_{\text{obs}})$.
    pub obs_idx: usize,
    /// Precision/coupling weight $H_{ik} \in [0, K_{\max}]$, in radians per second.
    pub weight_rad_s: f64,
}

/// Live sensor phase observation attached at runtime (hot-pluggable, $K(t) \ge 0$).
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct RuntimeSensorObservation {
    /// Registered observation channel index $k \in [0, K_{\text{obs}})$.
    pub obs_idx: usize,
    /// Estimated instantaneous sensor phase $\hat{\theta}_k(t)$, in radians.
    pub phase_rad: f64,
    /// Instantaneous angular frequency $\omega_k(t)$ used for latency forward-projection, in rad/s.
    pub omega_rad_s: f64,
    /// Signal quality confidence $q_k(t) \in [0, 1]$ (`0.0` detaches the channel cleanly).
    pub quality: f64,
    /// Measured sensor-to-actuator pipeline latency $\hat{\tau}_{\text{lat},k} \in [0, \tau_{\max}]$, in seconds.
    pub latency_s: f64,
}

/// Immutable, SHA-256-attested program specification consumed by [`CompiledKuramotoV1`].
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CompiledKuramotoProgramV1 {
    /// Schema discriminator; must equal [`COMPILED_KURAMOTO_SCHEMA_V1`].
    pub schema: String,
    /// Canonical model name; must equal [`COMPILED_KURAMOTO_MODEL_NAME`].
    pub model_name: String,
    /// Semantic model version; must equal [`COMPILED_KURAMOTO_MODEL_VERSION`].
    pub model_version: String,
    /// Hexadecimal SHA-256 digest of the canonicalised program specification (64 lowercase hex chars).
    pub program_sha256: String,
    /// Whether server-verified personal calibration records anchored this program (`false` on defaults or typed values).
    pub calibrated: bool,
    /// Canonical 64-char SHA-256 digest of the server-owned `CalibrationPassport` when `calibrated` is `true`.
    #[serde(default)]
    pub passport_sha256: Option<String>,
    /// Server-owned EEG IAF measurement record identifier when `calibrated` is `true`.
    #[serde(default)]
    pub iaf_source_record_id: Option<String>,
    /// Server-owned HRV resonance sweep record identifier when `calibrated` is `true`.
    #[serde(default)]
    pub breath_resonance_source_record_id: Option<String>,
    /// Whether underlying structural prior weights/lengths are illustrative rather than individual tractography.
    pub illustrative: bool,
    /// Identifier of the frequency-anchor recipe that produced `omega_rad_s`.
    pub frequency_recipe: String,
    /// Determinism seed for `Pcg64Mcg` Wiener increments.
    pub seed: u64,
    /// Fixed simulation timestep $\Delta t \in [10^{-5}, 0.05]$, in seconds.
    pub dt_s: f64,
    /// Closed-loop control objective.
    pub objective: CompiledObjectiveKind,
    /// Oscillator labels of length $N$.
    pub node_names: Vec<String>,
    /// Optional per-oscillator closed-loop rhythm role metadata of length `0` or $N$.
    ///
    /// When non-empty, each entry declares whether oscillator $i$ serves a canonical closed-loop
    /// rhythm role (`slow_oscillation`, `theta`, `gamma`, `respiratory`) or `None` for an
    /// auxiliary node. At most one oscillator may declare each role.
    #[serde(default)]
    pub node_roles: Vec<Option<OscillatorRole>>,
    /// Natural angular velocities $\omega_i$ of length $N$, in radians per second.
    pub omega_rad_s: Vec<f64>,
    /// Additive Wiener diffusion scales $\sigma_i \ge 0$ of length $N$, in $\text{rad}/\sqrt{\text{s}}$.
    pub sigma: Vec<f64>,
    /// Per-oscillator Phase Response Curve family of length $N$.
    pub prc_kinds: Vec<PrcKind>,
    /// Initial oscillator phases $\theta_i(0)$ of length $N$, in radians.
    pub initial_phases_rad: Vec<f64>,
    /// Directed coupling edges $e = (j \to i)$.
    pub edges: Vec<CompiledDirectedEdge>,
    /// Stimulus channel definitions of length $M \le 16$.
    #[serde(default)]
    pub stimulus_channels: Vec<StimulusChannelSpec>,
    /// Sparse stimulus-to-oscillator coupling links.
    #[serde(default)]
    pub stimulus_links: Vec<StimulusCouplingLink>,
    /// Number of declared runtime sensor observation slots $K_{\text{obs}} \le 64$.
    #[serde(default)]
    pub observation_channel_count: usize,
    /// Sparse sensor-to-oscillator projection entries $H_{ik}$.
    #[serde(default)]
    pub observation_links: Vec<ObservationProjectionLink>,
    /// Non-empty subset $\mathcal{S} \subseteq [0, N)$ used for $R_{\mathcal{S}}$ and metastability.
    pub target_indices: Vec<usize>,
    /// Optional cluster subset $\mathcal{C} \subseteq [0, N)$ monitored during desynchronisation.
    #[serde(default)]
    pub cluster_indices: Vec<usize>,
    /// Sliding window length $W \in [2, 512]$ for Shanahan metastability $\operatorname{Var}_W(R_{\mathcal{S}})$.
    pub metastability_window: usize,
    /// Enable slow STDP weight adaptation on edges marked `plastic: true`.
    #[serde(default)]
    pub plasticity_enabled: bool,
    /// STDP learning rate $\eta \in [0, 5]$, in radians per second squared.
    #[serde(default)]
    pub plasticity_eta: f64,
    /// STDP decay coefficient $\gamma_{\text{decay}} \in [0, 10]$ (dimensionless).
    #[serde(default)]
    pub plasticity_decay: f64,
    /// STDP phase-window offset $\beta_{\text{stdp}} \in [-\pi, \pi]$, in radians.
    #[serde(default)]
    pub plasticity_beta_rad: f64,
}

impl CompiledKuramotoProgramV1 {
    /// Return the unique oscillator index declaring `role`, or `None` when absent.
    #[must_use]
    pub fn node_index_for_role(&self, role: OscillatorRole) -> Option<usize> {
        self.node_roles
            .iter()
            .position(|entry| *entry == Some(role))
    }
}

/// Observable state emitted after stepping or inspecting [`CompiledKuramotoV1`].
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CompiledKuramotoSnapshot {
    /// Canonical model identifier (`fluctara.compiled-kuramoto-sakaguchi-prc`).
    pub model_name: String,
    /// Semantic model version (`1.0.0`).
    pub model_version: String,
    /// Attested 64-char SHA-256 digest of the compiled program.
    pub program_sha256: String,
    /// Whether personal calibration measurements were supplied (`false` when defaults are active).
    pub calibrated: bool,
    /// Whether structural connectome weights are illustrative literature priors.
    pub illustrative: bool,
    /// Current oscillator phases $\theta_i \in [0, 2\pi)$, in radians.
    pub theta: Vec<f64>,
    /// Current stimulus phases $\psi_m \in [0, 2\pi)$, in radians.
    pub stimulus_phases: Vec<f64>,
    /// Cumulative simulated time $t$, in seconds.
    pub t_s: f64,
    /// Cumulative integration step count.
    pub step_count: u64,
    /// Global Kuramoto order parameter $R \in [0, 1]$.
    pub r_global: f64,
    /// Global mean resultant angle $\Psi \in (-\pi, \pi]$, in radians.
    pub psi_global: f64,
    /// Target-subnetwork order parameter $R_{\mathcal{S}} \in [0, 1]$.
    pub r_target: f64,
    /// Cluster-subnetwork order parameter $R_{\mathcal{C}} \in [0, 1]$ (`0.0` when `cluster_indices` is empty).
    pub r_cluster: f64,
    /// Windowed Shanahan metastability $\mathcal{M} = \operatorname{Var}_W(R_{\mathcal{S}}) \ge 0$.
    pub metastability: f64,
    /// Mean directed coupling weight $\overline{K}$ across all edges, in radians per second.
    pub mean_coupling_k: f64,
    /// Number of currently active (`quality > 0`) runtime sensor observations.
    pub active_observations: usize,
    /// Closed-loop recommended angular velocities $\dot{\psi}_m^*$ for each stimulus channel, in rad/s.
    pub recommended_carrier_omegas: Vec<f64>,
}

/// Deterministic 128-bit `Pcg64Mcg` (XSL-RR) pseudo-random generator with Marsaglia polar normal sampling.
#[derive(Debug, Clone)]
struct DeterministicPcg64Mcg {
    state: u128,
    spare_normal: Option<f64>,
}

impl DeterministicPcg64Mcg {
    const MULTIPLIER: u128 = 0x2360_ED05_1FC6_5DA4_4385_DF64_9FCC_F645;

    fn splitmix64(mut x: u64) -> u64 {
        x = x.wrapping_add(0x9E37_79B9_7F4A_7C15);
        x = (x ^ (x >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        x = (x ^ (x >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        x ^ (x >> 31)
    }

    fn new(seed: u64) -> Self {
        let lo = Self::splitmix64(seed);
        let hi = Self::splitmix64(seed.wrapping_add(0x9E37_79B9_7F4A_7C15));
        let state = ((hi as u128) << 64) | (lo as u128) | 1;
        Self {
            state,
            spare_normal: None,
        }
    }

    #[inline]
    fn next_u64(&mut self) -> u64 {
        self.state = self.state.wrapping_mul(Self::MULTIPLIER);
        let xsl = ((self.state >> 64) as u64) ^ (self.state as u64);
        let rot = (self.state >> 122) as u32;
        xsl.rotate_right(rot)
    }

    #[inline]
    fn next_f64(&mut self) -> f64 {
        const SCALE: f64 = 1.0 / ((1u64 << 53) as f64);
        ((self.next_u64() >> 11) as f64) * SCALE
    }

    #[inline]
    fn next_normal(&mut self) -> f64 {
        if let Some(spare) = self.spare_normal.take() {
            return spare;
        }
        loop {
            let u = 2.0 * self.next_f64() - 1.0;
            let v = 2.0 * self.next_f64() - 1.0;
            let s = u * u + v * v;
            if s > 1.0e-300 && s < 1.0 {
                let scale = libm::sqrt((-2.0 * libm::log(s)) / s);
                self.spare_normal = Some(v * scale);
                return u * scale;
            }
        }
    }
}

#[derive(Debug, Clone)]
struct CsrEdge {
    src: usize,
    initial_k: f64,
    k: f64,
    cos_alpha0: f64,
    sin_alpha0: f64,
    a_weight: f64,
    b_weight: f64,
    delay_steps_int: usize,
    delay_steps_frac: f64,
    is_zero_delay: bool,
    plastic: bool,
    cos_gamma_stdp: f64,
    sin_gamma_stdp: f64,
}

#[derive(Debug, Clone)]
struct CsrStimLink {
    stim_idx: usize,
    gain: f64,
    cos_offset: f64,
    sin_offset: f64,
}

#[derive(Debug, Clone)]
struct CsrObsLink {
    obs_idx: usize,
    weight: f64,
}

#[derive(Debug, Clone, Copy)]
struct ObsSlotState {
    projected_sin: f64,
    projected_cos: f64,
    quality: f64,
    omega_rad_s: f64,
    phase_rad: f64,
    latency_s: f64,
}

impl Default for ObsSlotState {
    fn default() -> Self {
        Self {
            projected_sin: 0.0,
            projected_cos: 1.0,
            quality: 0.0,
            omega_rad_s: 0.0,
            phase_rad: 0.0,
            latency_s: 0.0,
        }
    }
}

/// Precompiled $\mathcal{O}(N + |E|)$ conduction-delayed Sakaguchi-Kuramoto-PRC solver.
pub struct CompiledKuramotoV1 {
    program: CompiledKuramotoProgramV1,
    n: usize,
    dt: f64,
    sqrt_dt: f64,
    theta: Vec<f64>,
    omega: Vec<f64>,
    sigma: Vec<f64>,
    prc_kinds: Vec<PrcKind>,
    // CSR directed oscillator coupling (grouped by dst row 0..N)
    edge_row_ptr: Vec<usize>,
    edges: Vec<CsrEdge>,
    // Circular per-node (sin, cos) delay history ring of length `n * history_len`
    history_len: usize,
    hist_head: usize,
    hist_sin: Vec<f64>,
    hist_cos: Vec<f64>,
    // Stimulus channels & CSR links (grouped by osc_idx row 0..N)
    stim_phases: Vec<f64>,
    stim_omegas: Vec<f64>,
    stim_drives: Vec<f64>,
    stim_row_ptr: Vec<usize>,
    stim_links: Vec<CsrStimLink>,
    // Runtime sensor observation slots & CSR links (grouped by osc_idx row 0..N)
    obs_slots: Vec<ObsSlotState>,
    obs_row_ptr: Vec<usize>,
    obs_links: Vec<CsrObsLink>,
    // Metastability ring buffer over R_target
    meta_ring: Vec<f64>,
    meta_head: usize,
    meta_count: usize,
    // Pre-allocated Heun scratch buffers (zero heap allocation in `step`)
    cur_sin: Vec<f64>,
    cur_cos: Vec<f64>,
    pred_theta: Vec<f64>,
    pred_sin: Vec<f64>,
    pred_cos: Vec<f64>,
    drift_pred: Vec<f64>,
    drift_corr: Vec<f64>,
    dw: Vec<f64>,
    stim_sin: Vec<f64>,
    stim_cos: Vec<f64>,
    // Counters & deterministic RNG
    t_s: f64,
    step_count: u64,
    rng: DeterministicPcg64Mcg,
}

impl CompiledKuramotoV1 {
    /// Validate and compile a [`CompiledKuramotoProgramV1`] into CSR tables and delay rings.
    ///
    /// # Errors
    ///
    /// Returns a caller-safe static refusal sentence if any dimension, index, coupling
    /// bound, delay bound, timestep, or schema invariant is violated.
    pub fn from_program(program: CompiledKuramotoProgramV1) -> Result<Self, &'static str> {
        Self::validate_program(&program)?;

        let n = program.node_names.len();
        let dt = program.dt_s;
        let sqrt_dt = libm::sqrt(dt);

        let mut max_delay_steps = 0usize;
        for edge in &program.edges {
            let steps = libm::ceil(edge.delay_s / dt) as usize;
            if steps > max_delay_steps {
                max_delay_steps = steps;
            }
        }
        let history_len = (max_delay_steps + 3).max(2);
        if history_len > MAX_HISTORY_STEPS {
            return Err("delay_s divided by dt_s exceeds maximum delay ring capacity");
        }

        // Build CSR edges sorted by (dst, src) for deterministic accumulation order.
        let mut edge_order: Vec<(usize, usize, usize)> = program
            .edges
            .iter()
            .enumerate()
            .map(|(i, e)| (e.dst, e.src, i))
            .collect();
        sort_csr_triples(&mut edge_order);
        let sorted_edges: Vec<&CompiledDirectedEdge> = edge_order
            .iter()
            .map(|&(_, _, i)| &program.edges[i])
            .collect();

        let mut edge_row_ptr = vec![0usize; n + 1];
        let mut csr_edges = Vec::with_capacity(sorted_edges.len());
        for edge in sorted_edges {
            edge_row_ptr[edge.dst + 1] += 1;
            let (sin_alpha0, cos_alpha0) = libm::sincos(edge.phase_offset_rad);
            let gamma = edge.phase_offset_rad + program.plasticity_beta_rad;
            let (sin_gamma_stdp, cos_gamma_stdp) = libm::sincos(gamma);
            let exact_steps = edge.delay_s / dt;
            let int_steps = libm::floor(exact_steps) as usize;
            let frac_steps = exact_steps - (int_steps as f64);
            csr_edges.push(CsrEdge {
                src: edge.src,
                initial_k: edge.coupling_rad_s,
                k: edge.coupling_rad_s,
                cos_alpha0,
                sin_alpha0,
                a_weight: edge.coupling_rad_s * cos_alpha0,
                b_weight: edge.coupling_rad_s * sin_alpha0,
                delay_steps_int: int_steps,
                delay_steps_frac: frac_steps,
                is_zero_delay: edge.delay_s == 0.0,
                plastic: edge.plastic,
                cos_gamma_stdp,
                sin_gamma_stdp,
            });
        }
        for i in 0..n {
            edge_row_ptr[i + 1] += edge_row_ptr[i];
        }

        // Build CSR stimulus links sorted by (osc_idx, stim_idx).
        let mut stim_order: Vec<(usize, usize, usize)> = program
            .stimulus_links
            .iter()
            .enumerate()
            .map(|(i, l)| (l.osc_idx, l.stim_idx, i))
            .collect();
        sort_csr_triples(&mut stim_order);
        let sorted_stim: Vec<&StimulusCouplingLink> = stim_order
            .iter()
            .map(|&(_, _, i)| &program.stimulus_links[i])
            .collect();
        let mut stim_row_ptr = vec![0usize; n + 1];
        let mut stim_links = Vec::with_capacity(sorted_stim.len());
        for link in sorted_stim {
            stim_row_ptr[link.osc_idx + 1] += 1;
            let (sin_offset, cos_offset) = libm::sincos(link.phase_offset_rad);
            stim_links.push(CsrStimLink {
                stim_idx: link.stim_idx,
                gain: link.gain_rad_s,
                cos_offset,
                sin_offset,
            });
        }
        for i in 0..n {
            stim_row_ptr[i + 1] += stim_row_ptr[i];
        }

        // Build CSR observation links sorted by (osc_idx, obs_idx).
        let mut obs_order: Vec<(usize, usize, usize)> = program
            .observation_links
            .iter()
            .enumerate()
            .map(|(i, l)| (l.osc_idx, l.obs_idx, i))
            .collect();
        sort_csr_triples(&mut obs_order);
        let sorted_obs: Vec<&ObservationProjectionLink> = obs_order
            .iter()
            .map(|&(_, _, i)| &program.observation_links[i])
            .collect();
        let mut obs_row_ptr = vec![0usize; n + 1];
        let mut obs_links = Vec::with_capacity(sorted_obs.len());
        for link in sorted_obs {
            obs_row_ptr[link.osc_idx + 1] += 1;
            obs_links.push(CsrObsLink {
                obs_idx: link.obs_idx,
                weight: link.weight_rad_s,
            });
        }
        for i in 0..n {
            obs_row_ptr[i + 1] += obs_row_ptr[i];
        }

        let theta: Vec<f64> = program
            .initial_phases_rad
            .iter()
            .map(|&angle| wrap_tau(angle))
            .collect();
        let stim_phases: Vec<f64> = program
            .stimulus_channels
            .iter()
            .map(|ch| wrap_tau(ch.initial_phase_rad))
            .collect();
        let stim_omegas: Vec<f64> = program
            .stimulus_channels
            .iter()
            .map(|ch| ch.omega_rad_s)
            .collect();
        let stim_drives: Vec<f64> = program
            .stimulus_channels
            .iter()
            .map(|ch| ch.drive)
            .collect();

        let m_count = stim_phases.len();
        let obs_count = program.observation_channel_count;
        let meta_window = program.metastability_window;
        let seed = program.seed;
        let omega = program.omega_rad_s.clone();
        let sigma = program.sigma.clone();
        let prc_kinds = program.prc_kinds.clone();

        let mut engine = Self {
            program,
            n,
            dt,
            sqrt_dt,
            theta,
            omega,
            sigma,
            prc_kinds,
            edge_row_ptr,
            edges: csr_edges,
            history_len,
            hist_head: 0,
            hist_sin: vec![0.0; n * history_len],
            hist_cos: vec![1.0; n * history_len],
            stim_phases,
            stim_omegas,
            stim_drives,
            stim_row_ptr,
            stim_links,
            obs_slots: vec![ObsSlotState::default(); obs_count],
            obs_row_ptr,
            obs_links,
            meta_ring: vec![0.0; meta_window],
            meta_head: 0,
            meta_count: 0,
            cur_sin: vec![0.0; n],
            cur_cos: vec![1.0; n],
            pred_theta: vec![0.0; n],
            pred_sin: vec![0.0; n],
            pred_cos: vec![1.0; n],
            drift_pred: vec![0.0; n],
            drift_corr: vec![0.0; n],
            dw: vec![0.0; n],
            stim_sin: vec![0.0; m_count],
            stim_cos: vec![1.0; m_count],
            t_s: 0.0,
            step_count: 0,
            rng: DeterministicPcg64Mcg::new(seed),
        };
        engine.seed_history_ring();
        let initial_r_target = engine
            .subset_order_parameter(&engine.program.target_indices)
            .0;
        engine.push_metastability_sample(initial_r_target);
        Ok(engine)
    }

    /// Deserialise and validate a [`CompiledKuramotoProgramV1`] JSON payload.
    ///
    /// # Errors
    ///
    /// Returns a fixed caller-safe refusal sentence without exposing parser internals.
    pub fn from_json(program_json: &str) -> Result<Self, &'static str> {
        let parsed = crate::compact_json::parse_compiled_kuramoto_program_json(program_json)?;
        Self::from_program(parsed)
    }

    fn validate_program(p: &CompiledKuramotoProgramV1) -> Result<(), &'static str> {
        if p.schema != COMPILED_KURAMOTO_SCHEMA_V1 {
            return Err("schema must be fluctara.compiled-kuramoto-program.v1");
        }
        if p.model_name != COMPILED_KURAMOTO_MODEL_NAME {
            return Err("model_name must be fluctara.compiled-kuramoto-sakaguchi-prc");
        }
        if p.model_version != COMPILED_KURAMOTO_MODEL_VERSION {
            return Err("model_version must be 1.0.0");
        }
        if p.program_sha256.len() != 64
            || !p
                .program_sha256
                .bytes()
                .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
        {
            return Err("program_sha256 must be a 64-character lowercase hexadecimal digest");
        }
        if let Some(ref passport_digest) = p.passport_sha256
            && (passport_digest.len() != 64
                || !passport_digest
                    .bytes()
                    .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)))
        {
            return Err("passport_sha256 must be a 64-character lowercase hexadecimal digest");
        }
        if let Some(ref rec_id) = p.iaf_source_record_id
            && (rec_id.trim().is_empty() || rec_id.len() > 128)
        {
            return Err("iaf_source_record_id must be a non-empty identifier");
        }
        if let Some(ref rec_id) = p.breath_resonance_source_record_id
            && (rec_id.trim().is_empty() || rec_id.len() > 128)
        {
            return Err("breath_resonance_source_record_id must be a non-empty identifier");
        }
        if p.calibrated
            && (p.passport_sha256.is_none()
                || p.iaf_source_record_id.is_none()
                || p.breath_resonance_source_record_id.is_none())
        {
            return Err(
                "calibrated programs require passport_sha256 and measurement source record identifiers",
            );
        }
        if p.frequency_recipe.trim().is_empty() {
            return Err("frequency_recipe must be non-empty");
        }
        let n = p.node_names.len();
        if !(MIN_OSCILLATORS..=MAX_OSCILLATORS).contains(&n) {
            return Err("oscillator count must be between 2 and 64");
        }
        if p.node_names.iter().any(|name| name.trim().is_empty()) {
            return Err("node_names must contain non-empty labels");
        }
        if !p.node_roles.is_empty() {
            if p.node_roles.len() != n {
                return Err("node_roles length must match node_names length");
            }
            let mut seen_roles: u8 = 0;
            for role in p.node_roles.iter().flatten() {
                let mask = role.bit_mask();
                if (seen_roles & mask) != 0 {
                    return Err("node_roles must not assign the same role to multiple oscillators");
                }
                seen_roles |= mask;
            }
        }
        if p.omega_rad_s.len() != n
            || p.sigma.len() != n
            || p.prc_kinds.len() != n
            || p.initial_phases_rad.len() != n
        {
            return Err("per-oscillator arrays must all match node_names length");
        }
        if !p.dt_s.is_finite() || !(MIN_DT_S..=MAX_DT_S).contains(&p.dt_s) {
            return Err("dt_s must be finite and within [1e-5, 0.05] seconds");
        }
        for &w in &p.omega_rad_s {
            if !w.is_finite() || w.abs() > MAX_OMEGA_RAD_S {
                return Err("omega_rad_s entries must be finite and within [-2000, 2000] rad/s");
            }
        }
        for &s in &p.sigma {
            if !s.is_finite() || !(0.0..=MAX_NOISE_SIGMA).contains(&s) {
                return Err("sigma entries must be finite and within [0, 20]");
            }
        }
        for &ph in &p.initial_phases_rad {
            if !ph.is_finite() {
                return Err("initial_phases_rad entries must be finite radians");
            }
        }
        if p.edges.len() > n * n {
            return Err("edge count must not exceed n * n");
        }
        let mut seen_edges = vec![false; n * n];
        for e in &p.edges {
            if e.src >= n || e.dst >= n {
                return Err("edge oscillator index is out of range");
            }
            if e.src == e.dst {
                return Err("self-coupling edges are not permitted");
            }
            let flat = e.dst * n + e.src;
            if seen_edges[flat] {
                return Err("duplicate directed edges are not permitted");
            }
            seen_edges[flat] = true;
            if !e.coupling_rad_s.is_finite()
                || !(0.0..=MAX_COUPLING_RAD_S).contains(&e.coupling_rad_s)
            {
                return Err("edge coupling_rad_s must be finite and within [0, 50]");
            }
            if !e.delay_s.is_finite() || !(0.0..=MAX_DELAY_S).contains(&e.delay_s) {
                return Err("edge delay_s must be finite and within [0, 0.25] seconds");
            }
            if !e.phase_offset_rad.is_finite() || !(-PI..=PI).contains(&e.phase_offset_rad) {
                return Err("edge phase_offset_rad must be finite and within [-pi, pi]");
            }
        }
        if p.stimulus_channels.len() > MAX_STIMULUS_CHANNELS {
            return Err("stimulus_channels count must not exceed 16");
        }
        for ch in &p.stimulus_channels {
            if ch.channel_id.trim().is_empty() {
                return Err("stimulus channel_id must be non-empty");
            }
            if !ch.initial_phase_rad.is_finite() {
                return Err("stimulus initial_phase_rad must be finite");
            }
            if !ch.omega_rad_s.is_finite() || ch.omega_rad_s.abs() > MAX_OMEGA_RAD_S {
                return Err("stimulus omega_rad_s must be finite and within [-2000, 2000] rad/s");
            }
            if !ch.drive.is_finite() || !(0.0..=1.0).contains(&ch.drive) {
                return Err("stimulus drive must be finite and within [0, 1]");
            }
        }
        let m_count = p.stimulus_channels.len();
        for link in &p.stimulus_links {
            if link.osc_idx >= n || link.stim_idx >= m_count {
                return Err("stimulus link index is out of range");
            }
            if !link.gain_rad_s.is_finite()
                || !(0.0..=MAX_COUPLING_RAD_S).contains(&link.gain_rad_s)
            {
                return Err("stimulus gain_rad_s must be finite and within [0, 50]");
            }
            if !link.phase_offset_rad.is_finite() {
                return Err("stimulus phase_offset_rad must be finite");
            }
        }
        if p.observation_channel_count > MAX_OBSERVATION_CHANNELS {
            return Err("observation_channel_count must not exceed 64");
        }
        for link in &p.observation_links {
            if link.osc_idx >= n || link.obs_idx >= p.observation_channel_count {
                return Err("observation link index is out of range");
            }
            if !link.weight_rad_s.is_finite()
                || !(0.0..=MAX_COUPLING_RAD_S).contains(&link.weight_rad_s)
            {
                return Err("observation weight_rad_s must be finite and within [0, 50]");
            }
        }
        if p.target_indices.is_empty() || p.target_indices.len() > n {
            return Err("target_indices must be non-empty and at most oscillator count");
        }
        if p.target_indices.iter().any(|&idx| idx >= n) {
            return Err("target_indices entry is out of range");
        }
        if p.cluster_indices.len() > n || p.cluster_indices.iter().any(|&idx| idx >= n) {
            return Err("cluster_indices entry is out of range");
        }
        if !(2..=MAX_METASTABILITY_WINDOW).contains(&p.metastability_window) {
            return Err("metastability_window must be between 2 and 512");
        }
        if !p.plasticity_eta.is_finite() || !(0.0..=MAX_PLASTICITY_ETA).contains(&p.plasticity_eta)
        {
            return Err("plasticity_eta must be finite and within [0, 5]");
        }
        if !p.plasticity_decay.is_finite()
            || !(0.0..=MAX_PLASTICITY_DECAY).contains(&p.plasticity_decay)
        {
            return Err("plasticity_decay must be finite and within [0, 10]");
        }
        if !p.plasticity_beta_rad.is_finite() || !(-PI..=PI).contains(&p.plasticity_beta_rad) {
            return Err("plasticity_beta_rad must be finite and within [-pi, pi]");
        }
        Ok(())
    }

    fn seed_history_ring(&mut self) {
        let l = self.history_len;
        self.hist_head = 0;
        for j in 0..self.n {
            let theta0 = self.theta[j];
            let w = self.omega[j];
            for back in 0..l {
                let slot = (l - (back % l)) % l;
                let past_angle = wrap_tau(theta0 - (back as f64) * w * self.dt);
                let (s, c) = libm::sincos(past_angle);
                self.hist_sin[j * l + slot] = s;
                self.hist_cos[j * l + slot] = c;
            }
        }
    }

    fn push_metastability_sample(&mut self, r_target: f64) {
        let cap = self.meta_ring.len();
        self.meta_ring[self.meta_head] = r_target;
        self.meta_head = (self.meta_head + 1) % cap;
        if self.meta_count < cap {
            self.meta_count += 1;
        }
    }

    fn compute_metastability(&self) -> f64 {
        if self.meta_count < 2 {
            return 0.0;
        }
        // Same order as an index loop over 0..meta_count, so the sums are bit-identical.
        let window = &self.meta_ring[..self.meta_count];
        let mut sum = 0.0;
        for &value in window {
            sum += value;
        }
        let mean = sum / (self.meta_count as f64);
        let mut sq = 0.0;
        for &value in window {
            let d = value - mean;
            sq += d * d;
        }
        sq / (self.meta_count as f64)
    }

    fn subset_order_parameter(&self, indices: &[usize]) -> (f64, f64) {
        if indices.is_empty() {
            return (0.0, 0.0);
        }
        let mut sum_s = 0.0;
        let mut sum_c = 0.0;
        for &idx in indices {
            let (s, c) = libm::sincos(self.theta[idx]);
            sum_s += s;
            sum_c += c;
        }
        let inv = 1.0 / (indices.len() as f64);
        let ms = sum_s * inv;
        let mc = sum_c * inv;
        let r = libm::sqrt(ms * ms + mc * mc).clamp(0.0, 1.0);
        let psi = libm::atan2(ms, mc);
        (r, psi)
    }

    /// Attach or update hot-plugged runtime sensor phase observations ($K(t) \ge 0$).
    ///
    /// Setting `quality = 0.0` detaches a sensor channel without modifying oscillator state.
    ///
    /// # Errors
    ///
    /// Returns a caller-safe refusal sentence when an observation index, quality, or latency
    /// lies outside its declared bounds. Validation is atomic: invalid batches leave existing
    /// observation slots untouched.
    pub fn set_observations(
        &mut self,
        observations: &[RuntimeSensorObservation],
    ) -> Result<(), &'static str> {
        let obs_cap = self.obs_slots.len();
        for obs in observations {
            if obs.obs_idx >= obs_cap {
                return Err("observation obs_idx exceeds declared observation_channel_count");
            }
            if !obs.phase_rad.is_finite() {
                return Err("observation phase_rad must be finite radians");
            }
            if !obs.omega_rad_s.is_finite() || obs.omega_rad_s.abs() > MAX_OMEGA_RAD_S {
                return Err(
                    "observation omega_rad_s must be finite and within [-2000, 2000] rad/s",
                );
            }
            if !obs.quality.is_finite() || !(0.0..=1.0).contains(&obs.quality) {
                return Err("observation quality must be finite and within [0, 1]");
            }
            if !obs.latency_s.is_finite() || !(0.0..=MAX_DELAY_S).contains(&obs.latency_s) {
                return Err("observation latency_s must be finite and within [0, 0.25] seconds");
            }
        }
        for obs in observations {
            let projected = wrap_tau(obs.phase_rad + obs.omega_rad_s * obs.latency_s);
            let (s, c) = libm::sincos(projected);
            self.obs_slots[obs.obs_idx] = ObsSlotState {
                projected_sin: s,
                projected_cos: c,
                quality: obs.quality,
                omega_rad_s: obs.omega_rad_s,
                phase_rad: obs.phase_rad,
                latency_s: obs.latency_s,
            };
        }
        Ok(())
    }

    /// Clear all runtime sensor observations (`quality = 0.0` across all channels).
    pub fn clear_observations(&mut self) {
        for slot in &mut self.obs_slots {
            *slot = ObsSlotState::default();
        }
    }

    /// Update the normalised actuation drive envelopes $u_m \in [0, 1]$ for all $M$ channels.
    ///
    /// # Errors
    ///
    /// Refuses slices whose length differs from `stimulus_channels.len()` or that contain
    /// values outside `[0, 1]`.
    pub fn set_stimulus_drives(&mut self, drives: &[f64]) -> Result<(), &'static str> {
        if drives.len() != self.stim_drives.len() {
            return Err("drives length must match stimulus_channels count");
        }
        if !drives
            .iter()
            .all(|d| d.is_finite() && (0.0..=1.0).contains(d))
        {
            return Err("drives entries must be finite and within [0, 1]");
        }
        self.stim_drives.copy_from_slice(drives);
        Ok(())
    }

    /// Replace all $N$ oscillator phases atomically and re-seed the delay history ring.
    ///
    /// # Errors
    ///
    /// Refuses slices whose length differs from $N$ or that contain non-finite radians.
    pub fn set_phases(&mut self, phases: &[f64]) -> Result<(), &'static str> {
        if phases.len() != self.n {
            return Err("phases length must match oscillator count");
        }
        if !phases.iter().all(|v| v.is_finite()) {
            return Err("phases entries must be finite radians");
        }
        for (dst, &src) in self.theta.iter_mut().zip(phases.iter()) {
            *dst = wrap_tau(src);
        }
        self.seed_history_ring();
        Ok(())
    }

    /// Reset phases, stimulus channels, couplings, history ring, metastability, and RNG to $t = 0$
    /// strictly in place with zero heap allocations and zero panicking paths.
    pub fn reset(&mut self) {
        for (dst, &angle) in self
            .theta
            .iter_mut()
            .zip(self.program.initial_phases_rad.iter())
        {
            *dst = wrap_tau(angle);
        }
        for edge in &mut self.edges {
            edge.k = edge.initial_k;
            edge.a_weight = edge.initial_k * edge.cos_alpha0;
            edge.b_weight = edge.initial_k * edge.sin_alpha0;
        }
        for ((phase_dst, drive_dst), ch) in self
            .stim_phases
            .iter_mut()
            .zip(self.stim_drives.iter_mut())
            .zip(self.program.stimulus_channels.iter())
        {
            *phase_dst = wrap_tau(ch.initial_phase_rad);
            *drive_dst = ch.drive;
        }
        self.clear_observations();
        self.meta_ring.fill(0.0);
        self.meta_head = 0;
        self.meta_count = 0;
        self.cur_sin.fill(0.0);
        self.cur_cos.fill(0.0);
        self.pred_theta.fill(0.0);
        self.pred_sin.fill(0.0);
        self.pred_cos.fill(0.0);
        self.drift_pred.fill(0.0);
        self.drift_corr.fill(0.0);
        self.dw.fill(0.0);
        self.stim_sin.fill(0.0);
        self.stim_cos.fill(0.0);
        self.t_s = 0.0;
        self.step_count = 0;
        self.rng = DeterministicPcg64Mcg::new(self.program.seed);
        self.seed_history_ring();
        let initial_r_target = self.subset_order_parameter(&self.program.target_indices).0;
        self.push_metastability_sample(initial_r_target);
    }

    #[inline]
    fn delayed_sincos_predictor(&self, edge: &CsrEdge) -> (f64, f64) {
        if edge.is_zero_delay {
            return (self.cur_sin[edge.src], self.cur_cos[edge.src]);
        }
        let l = self.history_len;
        let k0 = edge.delay_steps_int;
        let frac = edge.delay_steps_frac;
        let slot0 = (self.hist_head + l - k0) % l;
        let base = edge.src * l;
        if frac == 0.0 {
            (self.hist_sin[base + slot0], self.hist_cos[base + slot0])
        } else {
            let slot1 = (self.hist_head + l - (k0 + 1)) % l;
            let w0 = 1.0 - frac;
            (
                w0 * self.hist_sin[base + slot0] + frac * self.hist_sin[base + slot1],
                w0 * self.hist_cos[base + slot0] + frac * self.hist_cos[base + slot1],
            )
        }
    }

    #[inline]
    fn delayed_sincos_corrector(&self, edge: &CsrEdge) -> (f64, f64) {
        if edge.is_zero_delay {
            return (self.pred_sin[edge.src], self.pred_cos[edge.src]);
        }
        let l = self.history_len;
        let k0 = edge.delay_steps_int;
        let frac = edge.delay_steps_frac;
        let base = edge.src * l;
        if k0 == 0 {
            let w0 = 1.0 - frac;
            let slot_cur = self.hist_head;
            (
                w0 * self.pred_sin[edge.src] + frac * self.hist_sin[base + slot_cur],
                w0 * self.pred_cos[edge.src] + frac * self.hist_cos[base + slot_cur],
            )
        } else {
            let back0 = k0 - 1;
            let slot0 = (self.hist_head + l - back0) % l;
            if frac == 0.0 {
                (self.hist_sin[base + slot0], self.hist_cos[base + slot0])
            } else {
                let slot1 = (self.hist_head + l - k0) % l;
                let w0 = 1.0 - frac;
                (
                    w0 * self.hist_sin[base + slot0] + frac * self.hist_sin[base + slot1],
                    w0 * self.hist_cos[base + slot0] + frac * self.hist_cos[base + slot1],
                )
            }
        }
    }

    fn evaluate_drift(&mut self, corrector_stage: bool) {
        let n = self.n;
        for i in 0..n {
            let (si, ci) = if corrector_stage {
                (self.pred_sin[i], self.pred_cos[i])
            } else {
                (self.cur_sin[i], self.cur_cos[i])
            };
            let mut acc = self.omega[i];

            // 1. Precompiled CSR Sakaguchi-Kuramoto delayed edge sum: O(|E_i|), zero sin/cos calls.
            let e_start = self.edge_row_ptr[i];
            let e_end = self.edge_row_ptr[i + 1];
            for e_idx in e_start..e_end {
                let edge = &self.edges[e_idx];
                let (sj, cj) = if corrector_stage {
                    self.delayed_sincos_corrector(edge)
                } else {
                    self.delayed_sincos_predictor(edge)
                };
                let sin_diff = sj * ci - cj * si;
                let cos_diff = cj * ci + sj * si;
                acc += edge.a_weight * sin_diff - edge.b_weight * cos_diff;
            }

            // 2. Winfree infinitesimal Phase Response Curve (iPRC) actuation links:
            //    2 * u_m * g_im * Z_i(theta_i) * cos(psi_m - phi_im).
            let s_start = self.stim_row_ptr[i];
            let s_end = self.stim_row_ptr[i + 1];
            if s_start < s_end {
                let prc = self.prc_kinds[i].evaluate(si, ci);
                for s_idx in s_start..s_end {
                    let link = &self.stim_links[s_idx];
                    let drive = self.stim_drives[link.stim_idx];
                    if drive > 0.0 {
                        let s_psi = self.stim_sin[link.stim_idx];
                        let c_psi = self.stim_cos[link.stim_idx];
                        // cos(psi_m - offset) = cos(psi_m)*cos(offset) + sin(psi_m)*sin(offset)
                        let cos_stim = c_psi * link.cos_offset + s_psi * link.sin_offset;
                        acc += 2.0 * drive * link.gain * prc * cos_stim;
                    }
                }
            }

            // 3. Hot-plugged runtime sensor observation projection H_ik.
            let o_start = self.obs_row_ptr[i];
            let o_end = self.obs_row_ptr[i + 1];
            for o_idx in o_start..o_end {
                let link = &self.obs_links[o_idx];
                let slot = &self.obs_slots[link.obs_idx];
                if slot.quality > 0.0 {
                    let sin_obs = slot.projected_sin * ci - slot.projected_cos * si;
                    acc += link.weight * slot.quality * sin_obs;
                }
            }

            if corrector_stage {
                self.drift_corr[i] = acc;
            } else {
                self.drift_pred[i] = acc;
            }
        }
    }

    /// Execute one stochastic Heun predictor-corrector step of duration `dt_s`.
    pub fn step_once(&mut self) {
        let n = self.n;
        let dt = self.dt;
        let m_count = self.stim_phases.len();

        // 1. Precompute current oscillator (sin, cos) — N calls to libm::sincos.
        for i in 0..n {
            let (s, c) = libm::sincos(self.theta[i]);
            self.cur_sin[i] = s;
            self.cur_cos[i] = c;
        }
        // Stimulus (sin, cos) at t_n.
        for m in 0..m_count {
            let (s, c) = libm::sincos(self.stim_phases[m]);
            self.stim_sin[m] = s;
            self.stim_cos[m] = c;
        }

        // 2. Predictor drift f(theta_n, t_n).
        self.evaluate_drift(false);

        // 3. Shared Wiener increments dW_i = sigma_i * sqrt(dt) * z_i and predictor state.
        for i in 0..n {
            let noise = if self.sigma[i] > 0.0 {
                self.sigma[i] * self.sqrt_dt * self.rng.next_normal()
            } else {
                0.0
            };
            self.dw[i] = noise;
            let pred = wrap_tau(self.theta[i] + self.drift_pred[i] * dt + noise);
            self.pred_theta[i] = pred;
            let (ps, pc) = libm::sincos(pred);
            self.pred_sin[i] = ps;
            self.pred_cos[i] = pc;
        }

        // Advance stimulus phases to t_{n+1} for corrector evaluation.
        for m in 0..m_count {
            let next_psi = wrap_tau(self.stim_phases[m] + self.stim_omegas[m] * dt);
            self.stim_phases[m] = next_psi;
            let (s, c) = libm::sincos(next_psi);
            self.stim_sin[m] = s;
            self.stim_cos[m] = c;
        }
        // Advance projected sensor phases across dt when observations are active.
        for slot in &mut self.obs_slots {
            if slot.quality > 0.0 && slot.omega_rad_s != 0.0 {
                slot.phase_rad = wrap_tau(slot.phase_rad + slot.omega_rad_s * dt);
                let projected = wrap_tau(slot.phase_rad + slot.omega_rad_s * slot.latency_s);
                let (s, c) = libm::sincos(projected);
                slot.projected_sin = s;
                slot.projected_cos = c;
            }
        }

        // 4. Corrector drift f(pred_theta, t_{n+1}).
        self.evaluate_drift(true);

        // 5. Commit trapezoidal Heun update and push committed (sin, cos) to delay ring.
        let next_head = (self.hist_head + 1) % self.history_len;
        let l = self.history_len;
        for i in 0..n {
            let next_angle = wrap_tau(
                self.theta[i] + 0.5 * (self.drift_pred[i] + self.drift_corr[i]) * dt + self.dw[i],
            );
            self.theta[i] = next_angle;
            let (s, c) = libm::sincos(next_angle);
            self.cur_sin[i] = s;
            self.cur_cos[i] = c;
            self.hist_sin[i * l + next_head] = s;
            self.hist_cos[i * l + next_head] = c;
        }
        self.hist_head = next_head;

        // 6. Optional bounded STDP synaptic plasticity on edges marked `plastic: true`.
        if self.program.plasticity_enabled && self.program.plasticity_eta > 0.0 {
            let eta = self.program.plasticity_eta;
            let decay = self.program.plasticity_decay;
            for i in 0..n {
                let si = self.cur_sin[i];
                let ci = self.cur_cos[i];
                let e_start = self.edge_row_ptr[i];
                let e_end = self.edge_row_ptr[i + 1];
                for e_idx in e_start..e_end {
                    if !self.edges[e_idx].plastic {
                        continue;
                    }
                    let (sj, cj) = {
                        let edge_ref = &self.edges[e_idx];
                        self.delayed_sincos_predictor(edge_ref)
                    };
                    let edge = &mut self.edges[e_idx];
                    let sin_diff = sj * ci - cj * si;
                    let cos_diff = cj * ci + sj * si;
                    let cos_plastic =
                        edge.cos_gamma_stdp * cos_diff + edge.sin_gamma_stdp * sin_diff;
                    let dk = eta * (cos_plastic - decay * edge.k) * dt;
                    let new_k = (edge.k + dk).clamp(0.0, MAX_COUPLING_RAD_S);
                    edge.k = new_k;
                    edge.a_weight = new_k * edge.cos_alpha0;
                    edge.b_weight = new_k * edge.sin_alpha0;
                }
            }
        }

        self.step_count += 1;
        self.t_s = (self.step_count as f64) * dt;
        let (r_target, _) = self.subset_order_parameter(&self.program.target_indices);
        self.push_metastability_sample(r_target);
    }

    /// Advance the network by `n_steps` steps and return the resulting [`CompiledKuramotoSnapshot`].
    ///
    /// # Errors
    ///
    /// Refuses `n_steps == 0` or `n_steps > 100_000`.
    pub fn step(&mut self, n_steps: usize) -> Result<CompiledKuramotoSnapshot, &'static str> {
        if n_steps == 0 || n_steps > 100_000 {
            return Err("n_steps must be between 1 and 100000");
        }
        for _ in 0..n_steps {
            self.step_once();
        }
        Ok(self.snapshot())
    }

    /// Compute the current [`CompiledKuramotoSnapshot`] without advancing time.
    pub fn snapshot(&self) -> CompiledKuramotoSnapshot {
        let mut sum_s = 0.0;
        let mut sum_c = 0.0;
        for &angle in &self.theta {
            let (s, c) = libm::sincos(angle);
            sum_s += s;
            sum_c += c;
        }
        let inv_n = 1.0 / (self.n as f64);
        let ms = sum_s * inv_n;
        let mc = sum_c * inv_n;
        let r_global = libm::sqrt(ms * ms + mc * mc).clamp(0.0, 1.0);
        let psi_global = libm::atan2(ms, mc);

        let (r_target, psi_target) = self.subset_order_parameter(&self.program.target_indices);
        let (r_cluster, _) = self.subset_order_parameter(&self.program.cluster_indices);
        let metastability = self.compute_metastability();

        let mean_coupling_k = if self.edges.is_empty() {
            0.0
        } else {
            let total_k: f64 = self.edges.iter().map(|e| e.k).sum();
            total_k / (self.edges.len() as f64)
        };

        let active_observations = self.obs_slots.iter().filter(|s| s.quality > 0.0).count();
        let recommended_carrier_omegas =
            self.recommend_carrier_omegas(r_target, psi_target, r_cluster);

        CompiledKuramotoSnapshot {
            model_name: self.program.model_name.clone(),
            model_version: self.program.model_version.clone(),
            program_sha256: self.program.program_sha256.clone(),
            calibrated: self.program.calibrated,
            illustrative: self.program.illustrative,
            theta: self.theta.clone(),
            stimulus_phases: self.stim_phases.clone(),
            t_s: self.t_s,
            step_count: self.step_count,
            r_global,
            psi_global,
            r_target,
            r_cluster,
            metastability,
            mean_coupling_k,
            active_observations,
            recommended_carrier_omegas,
        }
    }

    fn recommend_carrier_omegas(&self, r_target: f64, psi_target: f64, r_cluster: f64) -> Vec<f64> {
        let m_count = self.stim_omegas.len();
        let mut out = Vec::with_capacity(m_count);
        match self.program.objective {
            CompiledObjectiveKind::PhaseSynchronisation => {
                const LOCK_GAIN: f64 = 1.5;
                for m in 0..m_count {
                    let base = self.stim_omegas[m];
                    let err = psi_target + FRAC_PI_2 - self.stim_phases[m];
                    let trim = LOCK_GAIN * r_target * libm::sin(err);
                    let lo = 0.5 * base.abs();
                    let hi = 1.5 * base.abs();
                    let adjusted = if base >= 0.0 {
                        (base + trim).max(lo).min(hi)
                    } else {
                        (base + trim).max(-hi).min(-lo)
                    };
                    out.push(adjusted);
                }
            }
            CompiledObjectiveKind::ClusterDesynchronisation => {
                // Demand-controlled staggered carrier velocity: holds nominal rate while
                // cluster synchrony R_C exceeds 0.20, with smooth proportional phase spacing.
                let demand = (r_cluster / 0.20).clamp(0.0, 1.0);
                for m in 0..m_count {
                    let base = self.stim_omegas[m];
                    let target_psi = if m_count > 0 {
                        wrap_tau(self.stim_phases[0] + TAU * (m as f64) / (m_count as f64))
                    } else {
                        0.0
                    };
                    let spacing_trim = 0.5 * demand * libm::sin(target_psi - self.stim_phases[m]);
                    out.push(base + spacing_trim);
                }
            }
        }
        out
    }

    /// Borrow the current oscillator phase vector $\boldsymbol{\theta} \in [0, 2\pi)^N$.
    pub fn phases(&self) -> &[f64] {
        &self.theta
    }

    /// Compute the target-subnetwork order parameter $(R_{\mathcal{S}}, \Psi_{\mathcal{S}})$ without allocating.
    #[must_use]
    pub fn target_order_parameter(&self) -> (f64, f64) {
        self.subset_order_parameter(&self.program.target_indices)
    }

    /// Borrow the underlying validated [`CompiledKuramotoProgramV1`].
    pub fn program(&self) -> &CompiledKuramotoProgramV1 {
        &self.program
    }

    /// Return the unique oscillator index declaring `role`, or `None` when absent.
    #[must_use]
    pub fn node_index_for_role(&self, role: OscillatorRole) -> Option<usize> {
        self.program.node_index_for_role(role)
    }

    /// Evaluate the exact single-point deterministic drift at `theta` when all delays are zero.
    ///
    /// Provided for mathematical verification of CSR $(A_e, B_e)$ algebraic equivalence
    /// against naive $\sum K_{ij}\sin(\theta_j - \theta_i - \alpha_{ij}^0)$ sums.
    pub fn zero_delay_drift_at(&mut self, theta: &[f64]) -> Result<Vec<f64>, &'static str> {
        if theta.len() != self.n {
            return Err("theta length must match oscillator count");
        }
        if self.edges.iter().any(|e| !e.is_zero_delay) {
            return Err("zero_delay_drift_at requires zero conduction delay on all edges");
        }
        for (i, &angle) in theta.iter().enumerate().take(self.n) {
            let (s, c) = libm::sincos(angle);
            self.cur_sin[i] = s;
            self.cur_cos[i] = c;
        }
        for m in 0..self.stim_phases.len() {
            let (s, c) = libm::sincos(self.stim_phases[m]);
            self.stim_sin[m] = s;
            self.stim_cos[m] = c;
        }
        self.evaluate_drift(false);
        Ok(self.drift_pred.clone())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_program(n: usize, delay_s: f64, sigma: f64) -> CompiledKuramotoProgramV1 {
        let mut edges = Vec::new();
        for dst in 0..n {
            for src in 0..n {
                if src != dst {
                    edges.push(CompiledDirectedEdge {
                        src,
                        dst,
                        coupling_rad_s: 0.35 + 0.01 * ((src + dst) % 7) as f64,
                        delay_s,
                        phase_offset_rad: 0.15 * (((dst as isize) - (src as isize)) as f64)
                            / (n as f64),
                        plastic: false,
                    });
                }
            }
        }
        CompiledKuramotoProgramV1 {
            schema: COMPILED_KURAMOTO_SCHEMA_V1.to_string(),
            model_name: COMPILED_KURAMOTO_MODEL_NAME.to_string(),
            model_version: COMPILED_KURAMOTO_MODEL_VERSION.to_string(),
            program_sha256: "a".repeat(64),
            calibrated: false,
            passport_sha256: None,
            iaf_source_record_id: None,
            breath_resonance_source_record_id: None,
            illustrative: true,
            frequency_recipe: "klimesch-1999-genus-smr-hrv.v1".to_string(),
            seed: 20261119,
            dt_s: 0.001,
            objective: CompiledObjectiveKind::PhaseSynchronisation,
            node_names: (0..n).map(|idx| format!("node_{idx}")).collect(),
            node_roles: Vec::new(),
            omega_rad_s: (0..n).map(|idx| TAU * (8.0 + 0.4 * (idx as f64))).collect(),
            sigma: vec![sigma; n],
            prc_kinds: (0..n)
                .map(|idx| {
                    if idx % 2 == 0 {
                        PrcKind::TypeI
                    } else {
                        PrcKind::TypeIi
                    }
                })
                .collect(),
            initial_phases_rad: (0..n).map(|idx| wrap_tau(0.37 * (idx as f64))).collect(),
            edges,
            stimulus_channels: vec![StimulusChannelSpec {
                channel_id: "auditory_alpha".to_string(),
                initial_phase_rad: 0.25,
                omega_rad_s: TAU * 10.0,
                drive: 0.8,
            }],
            stimulus_links: vec![
                StimulusCouplingLink {
                    osc_idx: 0,
                    stim_idx: 0,
                    gain_rad_s: 1.5,
                    phase_offset_rad: 0.1,
                },
                StimulusCouplingLink {
                    osc_idx: 1,
                    stim_idx: 0,
                    gain_rad_s: 1.2,
                    phase_offset_rad: -0.2,
                },
            ],
            observation_channel_count: 2,
            observation_links: vec![ObservationProjectionLink {
                osc_idx: 0,
                obs_idx: 0,
                weight_rad_s: 1.1,
            }],
            target_indices: (0..(n / 2).max(1)).collect(),
            cluster_indices: vec![0, 1],
            metastability_window: 32,
            plasticity_enabled: false,
            plasticity_eta: 0.0,
            plasticity_decay: 0.25,
            plasticity_beta_rad: 0.0,
        }
    }

    #[test]
    fn csr_sakaguchi_drift_matches_naive_trigonometric_sum_within_relative_bound() {
        let mut prog = sample_program(64, 0.0, 0.0);
        // Stress near K_max = 50.0 across all 64 * 63 = 4,032 directed edges (C3).
        for (idx, edge) in prog.edges.iter_mut().enumerate() {
            edge.coupling_rad_s = 42.0 + (idx % 8) as f64;
        }
        let theta: Vec<f64> = (0..64)
            .map(|i| wrap_tau(1.137 * (i as f64) + 0.4))
            .collect();
        let mut engine = CompiledKuramotoV1::from_program(prog.clone()).unwrap();
        engine
            .set_observations(&[RuntimeSensorObservation {
                obs_idx: 0,
                phase_rad: 1.2,
                omega_rad_s: TAU * 10.0,
                quality: 0.9,
                latency_s: 0.012,
            }])
            .unwrap();

        let csr_drift = engine.zero_delay_drift_at(&theta).unwrap();
        let mut max_rel_err = 0.0f64;

        for i in 0..64 {
            let mut naive = prog.omega_rad_s[i];
            let mut scale = prog.omega_rad_s[i].abs();
            for edge in prog.edges.iter().filter(|e| e.dst == i) {
                naive += edge.coupling_rad_s
                    * libm::sin(theta[edge.src] - theta[i] - edge.phase_offset_rad);
                scale += edge.coupling_rad_s.abs();
            }
            let prc = match prog.prc_kinds[i] {
                PrcKind::TypeI => 1.0 - libm::cos(theta[i]),
                PrcKind::TypeIi => -libm::sin(theta[i]),
            };
            for link in prog.stimulus_links.iter().filter(|l| l.osc_idx == i) {
                let ch = &prog.stimulus_channels[link.stim_idx];
                naive += 2.0
                    * ch.drive
                    * link.gain_rad_s
                    * prc
                    * libm::cos(ch.initial_phase_rad - link.phase_offset_rad);
                scale += 2.0 * link.gain_rad_s.abs();
            }
            for link in prog.observation_links.iter().filter(|l| l.osc_idx == i) {
                if link.obs_idx == 0 {
                    let proj = wrap_tau(1.2 + TAU * 10.0 * 0.012);
                    naive += link.weight_rad_s * 0.9 * libm::sin(proj - theta[i]);
                    scale += link.weight_rad_s.abs();
                }
            }
            let rel_err = (csr_drift[i] - naive).abs() / scale.max(1.0);
            if rel_err > max_rel_err {
                max_rel_err = rel_err;
            }
            assert!(
                rel_err < 1.0e-12,
                "row {i} relative error {rel_err:e} exceeded 1e-12"
            );
        }
        assert!(max_rel_err < 1.0e-13);
    }

    #[test]
    fn conduction_delay_ring_tracks_entrained_gamma_frequency_not_natural_rate() {
        // C1 verification: node 0 has natural frequency 10 Hz, but strong external 40 Hz
        // drive locks node 0 to 40 Hz. Node 1 receives a 13 ms delayed edge (13 steps at dt=1ms).
        // Under phase-lag alpha = omega_0 * tau (0.817 rad), the coupling angle is wrong by ~2.45 rad;
        // the exact history ring matches explicit past-phase recording to < 1e-6 rad!
        let dt = 0.001;
        let delay_steps = 40usize;
        let delay_s = (delay_steps as f64) * dt;
        let prog = CompiledKuramotoProgramV1 {
            schema: COMPILED_KURAMOTO_SCHEMA_V1.to_string(),
            model_name: COMPILED_KURAMOTO_MODEL_NAME.to_string(),
            model_version: COMPILED_KURAMOTO_MODEL_VERSION.to_string(),
            program_sha256: "b".repeat(64),
            calibrated: true,
            passport_sha256: Some("e".repeat(64)),
            iaf_source_record_id: Some("iaf-eeg-rec-1".to_string()),
            breath_resonance_source_record_id: Some("hrv-sweep-rec-1".to_string()),
            illustrative: true,
            frequency_recipe: "klimesch-1999-genus-smr-hrv.v1".to_string(),
            seed: 7,
            dt_s: dt,
            objective: CompiledObjectiveKind::PhaseSynchronisation,
            node_names: vec!["source_a1".to_string(), "target_v1".to_string()],
            node_roles: Vec::new(),
            // Natural rate 34 Hz lies inside the g = 50 rad/s (~7.96 Hz) Adler tongue of 40 Hz.
            omega_rad_s: vec![TAU * 34.0, TAU * 40.0],
            sigma: vec![0.0, 0.0],
            prc_kinds: vec![PrcKind::TypeIi, PrcKind::TypeIi],
            initial_phases_rad: vec![0.0, 0.0],
            edges: vec![CompiledDirectedEdge {
                src: 0,
                dst: 1,
                coupling_rad_s: 0.0, // probe trajectory first, then compare coupling readback
                delay_s,
                phase_offset_rad: 0.0,
                plastic: false,
            }],
            stimulus_channels: vec![StimulusChannelSpec {
                channel_id: "gamma_40hz".to_string(),
                initial_phase_rad: 0.0,
                omega_rad_s: TAU * 40.0,
                drive: 1.0,
            }],
            stimulus_links: vec![StimulusCouplingLink {
                osc_idx: 0,
                stim_idx: 0,
                gain_rad_s: 50.0,
                phase_offset_rad: 0.0,
            }],
            observation_channel_count: 0,
            observation_links: vec![],
            target_indices: vec![0, 1],
            cluster_indices: vec![],
            metastability_window: 16,
            plasticity_enabled: false,
            plasticity_eta: 0.0,
            plasticity_decay: 0.0,
            plasticity_beta_rad: 0.0,
        };
        let mut engine = CompiledKuramotoV1::from_program(prog).unwrap();
        let mut recorded_node0 = Vec::with_capacity(201);
        recorded_node0.push(engine.phases()[0]);
        for _ in 0..200 {
            engine.step_once();
            recorded_node0.push(engine.phases()[0]);
        }
        // At t = 200 * dt, 13 steps in the past is index 200 - 13 = 187.
        let exact_delayed_phase = recorded_node0[200 - delay_steps];
        let (ring_sin, ring_cos) = engine.delayed_sincos_predictor(&engine.edges[0]);
        let (exp_sin, exp_cos) = libm::sincos(exact_delayed_phase);
        assert!((ring_sin - exp_sin).abs() < 1.0e-14);
        assert!((ring_cos - exp_cos).abs() < 1.0e-14);

        // Contrast with naive phase-lag approximation theta_0(t) - omega_0 * tau:
        // At 6 Hz entrainment shift over 40 ms delay, the lag error is ~1.51 rad (~pi/2),
        // giving unit-circle chord error 2*sin(0.755) ~= 1.37 >> 1.0.
        let naive_lag_phase = wrap_tau(recorded_node0[200] - (TAU * 34.0) * delay_s);
        let (naive_sin, naive_cos) = libm::sincos(naive_lag_phase);
        let chord_err = libm::sqrt(
            (ring_sin - naive_sin) * (ring_sin - naive_sin)
                + (ring_cos - naive_cos) * (ring_cos - naive_cos),
        );
        assert!(
            chord_err > 1.0,
            "expected chord error > 1.0, got {chord_err}"
        );
    }

    #[test]
    fn wiener_noise_variance_scales_linearly_with_dt() {
        // Verify Var(theta(T)) = sigma^2 * T across two timesteps (dt = 1e-3 vs dt = 5e-3)
        // for uncoupled zero-drift oscillators (omega = 0, K = 0).
        let sigma: f64 = 2.0;
        let horizon_s: f64 = 0.05;
        let expected_var: f64 = sigma * sigma * horizon_s; // 4.0 * 0.05 = 0.20 rad^2

        for &dt in &[0.001_f64, 0.005_f64] {
            let steps = (horizon_s / dt).round() as usize;
            let mut sq_sum = 0.0;
            let trials = 400usize;
            for trial in 0..trials {
                let prog = CompiledKuramotoProgramV1 {
                    schema: COMPILED_KURAMOTO_SCHEMA_V1.to_string(),
                    model_name: COMPILED_KURAMOTO_MODEL_NAME.to_string(),
                    model_version: COMPILED_KURAMOTO_MODEL_VERSION.to_string(),
                    program_sha256: "c".repeat(64),
                    calibrated: false,
                    passport_sha256: None,
                    iaf_source_record_id: None,
                    breath_resonance_source_record_id: None,
                    illustrative: true,
                    frequency_recipe: "zero-drift-wiener-check.v1".to_string(),
                    seed: 10_000 + (trial as u64),
                    dt_s: dt,
                    objective: CompiledObjectiveKind::PhaseSynchronisation,
                    node_names: vec!["w0".to_string(), "w1".to_string()],
                    node_roles: Vec::new(),
                    omega_rad_s: vec![0.0, 0.0],
                    sigma: vec![sigma, sigma],
                    prc_kinds: vec![PrcKind::TypeIi, PrcKind::TypeIi],
                    initial_phases_rad: vec![PI, PI],
                    edges: vec![],
                    stimulus_channels: vec![],
                    stimulus_links: vec![],
                    observation_channel_count: 0,
                    observation_links: vec![],
                    target_indices: vec![0, 1],
                    cluster_indices: vec![],
                    metastability_window: 8,
                    plasticity_enabled: false,
                    plasticity_eta: 0.0,
                    plasticity_decay: 0.0,
                    plasticity_beta_rad: 0.0,
                };
                let mut eng = CompiledKuramotoV1::from_program(prog).unwrap();
                let snap = eng.step(steps).unwrap();
                for &th in &snap.theta {
                    let disp = th - PI;
                    sq_sum += disp * disp;
                }
            }
            let empirical_var = sq_sum / ((trials * 2) as f64);
            assert!(
                (empirical_var - expected_var).abs() < 0.035,
                "dt={dt}: empirical_var={empirical_var} vs expected={expected_var}"
            );
        }
    }

    #[test]
    fn phase_staggered_cluster_desynchronisation_with_stdp_persists_after_washout() {
        // 4-node hypersynchronised plastic cluster (initial K_ij = 4.0, R_C = 1.0).
        // Phase-staggered 4-channel reset drives nodes to (0, pi/2, pi, 3pi/2), depressing
        // plastic K_ij via STDP; after turning drives to 0.0, R_C remains < 0.25.
        let n = 4;
        let mut edges = Vec::new();
        for dst in 0..n {
            for src in 0..n {
                if src != dst {
                    edges.push(CompiledDirectedEdge {
                        src,
                        dst,
                        coupling_rad_s: 4.0,
                        delay_s: 0.0,
                        phase_offset_rad: 0.0,
                        plastic: true,
                    });
                }
            }
        }
        let stim_channels: Vec<StimulusChannelSpec> = (0..4)
            .map(|m| StimulusChannelSpec {
                channel_id: format!("stagger_{m}"),
                initial_phase_rad: TAU * (m as f64) / 4.0,
                omega_rad_s: TAU * 12.0,
                drive: 1.0,
            })
            .collect();
        let stim_links: Vec<StimulusCouplingLink> = (0..4)
            .map(|m| StimulusCouplingLink {
                osc_idx: m,
                stim_idx: m,
                gain_rad_s: 28.0,
                phase_offset_rad: 0.0,
            })
            .collect();

        let prog = CompiledKuramotoProgramV1 {
            schema: COMPILED_KURAMOTO_SCHEMA_V1.to_string(),
            model_name: COMPILED_KURAMOTO_MODEL_NAME.to_string(),
            model_version: COMPILED_KURAMOTO_MODEL_VERSION.to_string(),
            program_sha256: "d".repeat(64),
            calibrated: false,
            passport_sha256: None,
            iaf_source_record_id: None,
            breath_resonance_source_record_id: None,
            illustrative: true,
            frequency_recipe: "cluster-desync-test.v1".to_string(),
            seed: 99,
            dt_s: 0.002,
            objective: CompiledObjectiveKind::ClusterDesynchronisation,
            node_names: (0..4).map(|i| format!("c_{i}")).collect(),
            node_roles: Vec::new(),
            omega_rad_s: vec![TAU * 11.1, TAU * 11.7, TAU * 12.4, TAU * 13.3],
            sigma: vec![0.15; 4],
            prc_kinds: vec![PrcKind::TypeIi; 4],
            initial_phases_rad: vec![0.2, 0.22, 0.19, 0.21],
            edges,
            stimulus_channels: stim_channels,
            stimulus_links: stim_links,
            observation_channel_count: 0,
            observation_links: vec![],
            target_indices: vec![0, 1, 2, 3],
            cluster_indices: vec![0, 1, 2, 3],
            metastability_window: 32,
            plasticity_enabled: true,
            plasticity_eta: 3.0,
            plasticity_decay: 0.6,
            plasticity_beta_rad: 0.0,
        };

        let mut eng = CompiledKuramotoV1::from_program(prog).unwrap();
        let before = eng.snapshot();
        assert!(before.r_cluster > 0.99);
        assert!((before.mean_coupling_k - 4.0).abs() < 1.0e-12);

        // Apply staggered stimulation for 2.0 s (1,000 steps at dt = 2 ms).
        let during = eng.step(1_000).unwrap();
        assert!(
            during.mean_coupling_k < 0.25,
            "K did not depress: {}",
            during.mean_coupling_k
        );
        assert!(
            during.r_cluster < 0.20,
            "cluster did not splay: {}",
            during.r_cluster
        );

        // Turn stimulation completely OFF (`drive = 0`) and run 1.5 s washout (750 steps).
        eng.set_stimulus_drives(&[0.0, 0.0, 0.0, 0.0]).unwrap();
        let mut washout_mean_r = 0.0;
        let samples = 50usize;
        for _ in 0..samples {
            let snap = eng.step(15).unwrap();
            washout_mean_r += snap.r_cluster;
        }
        washout_mean_r /= samples as f64;
        assert!(
            washout_mean_r < 0.48 && eng.snapshot().mean_coupling_k < 0.60,
            "desynchronised state did not persist post-washout: mean R_C={washout_mean_r}, K={}",
            eng.snapshot().mean_coupling_k
        );
    }

    #[test]
    fn bit_exact_reproducibility_and_validation_refusals() {
        let prog = sample_program(16, 0.0045, 0.35);
        let json_str = serde_json::to_string(&prog).unwrap();
        let compact_prog =
            crate::compact_json::parse_compiled_kuramoto_program_json(&json_str).unwrap();
        assert_eq!(compact_prog, prog);
        let mut a = CompiledKuramotoV1::from_json(&json_str).unwrap();
        let mut b = CompiledKuramotoV1::from_program(prog.clone()).unwrap();

        let snap_a = a.step(250).unwrap();
        let snap_b = b.step(250).unwrap();
        for (pa, pb) in snap_a.theta.iter().zip(snap_b.theta.iter()) {
            assert_eq!(pa.to_bits(), pb.to_bits());
        }
        assert_eq!(snap_a.r_global.to_bits(), snap_b.r_global.to_bits());
        assert_eq!(
            snap_a.metastability.to_bits(),
            snap_b.metastability.to_bits()
        );

        // Reset restores exact t=0 trajectory bit-for-bit.
        a.reset();
        let snap_reset = a.step(250).unwrap();
        for (pa, pb) in snap_reset.theta.iter().zip(snap_b.theta.iter()) {
            assert_eq!(pa.to_bits(), pb.to_bits());
        }

        // Validation refusals (C4).
        assert!(CompiledKuramotoV1::from_json("{bad").is_err());
        let mut bad = prog.clone();
        bad.node_names.push("extra".to_string());
        assert_eq!(
            CompiledKuramotoV1::from_program(bad).err(),
            Some("per-oscillator arrays must all match node_names length")
        );

        let mut bad_k = prog.clone();
        bad_k.edges[0].coupling_rad_s = 99.0;
        assert_eq!(
            CompiledKuramotoV1::from_program(bad_k).err(),
            Some("edge coupling_rad_s must be finite and within [0, 50]")
        );

        let mut bad_nan = prog.clone();
        bad_nan.omega_rad_s[0] = f64::NAN;
        assert_eq!(
            CompiledKuramotoV1::from_program(bad_nan).err(),
            Some("omega_rad_s entries must be finite and within [-2000, 2000] rad/s")
        );

        assert_eq!(
            a.step(0).err(),
            Some("n_steps must be between 1 and 100000")
        );
        assert_eq!(
            a.set_phases(&[0.1; 3]).err(),
            Some("phases length must match oscillator count")
        );
        assert_eq!(
            a.set_observations(&[RuntimeSensorObservation {
                obs_idx: 99,
                phase_rad: 0.0,
                omega_rad_s: 1.0,
                quality: 0.5,
                latency_s: 0.0,
            }])
            .err(),
            Some("observation obs_idx exceeds declared observation_channel_count")
        );
    }

    #[test]
    fn type_i_monophasic_and_type_ii_biphasic_prc_and_passport_refusals() {
        // Verify Ermentrout (1996) monophasic Type-I Z_I(theta) = 1 - cos(theta) >= 0
        // and Hansel, Mato & Meunier (1995) biphasic Type-II Z_II(theta) = -sin(theta).
        let mut prog = sample_program(2, 0.0, 0.0);
        prog.edges.clear();
        prog.observation_links.clear();
        prog.omega_rad_s = vec![0.0, 0.0];
        prog.prc_kinds = vec![PrcKind::TypeI, PrcKind::TypeIi];
        prog.stimulus_channels = vec![StimulusChannelSpec {
            channel_id: "unit_pulse".to_string(),
            initial_phase_rad: 0.0, // cos(0) = +1.0 peak excitatory perturbation
            omega_rad_s: 0.0,
            drive: 1.0,
        }];
        prog.stimulus_links = vec![
            StimulusCouplingLink {
                osc_idx: 0,
                stim_idx: 0,
                gain_rad_s: 1.0,
                phase_offset_rad: 0.0,
            },
            StimulusCouplingLink {
                osc_idx: 1,
                stim_idx: 0,
                gain_rad_s: 1.0,
                phase_offset_rad: 0.0,
            },
        ];

        let mut eng = CompiledKuramotoV1::from_program(prog.clone()).unwrap();
        // At theta = 0: both Type-I (1 - cos 0 = 0) and Type-II (-sin 0 = 0) vanish.
        let d0 = eng.zero_delay_drift_at(&[0.0, 0.0]).unwrap();
        assert!(d0[0].abs() < 1.0e-15 && d0[1].abs() < 1.0e-15);

        // At theta = pi/2: Type-I advances (+2.0), Type-II delays (-2.0).
        let d_half_pi = eng.zero_delay_drift_at(&[FRAC_PI_2, FRAC_PI_2]).unwrap();
        assert!((d_half_pi[0] - 2.0).abs() < 1.0e-14);
        assert!((d_half_pi[1] + 2.0).abs() < 1.0e-14);

        // At theta = pi: Type-I peaks (+4.0), Type-II crosses zero (0.0).
        let d_pi = eng.zero_delay_drift_at(&[PI, PI]).unwrap();
        assert!((d_pi[0] - 4.0).abs() < 1.0e-14);
        assert!(d_pi[1].abs() < 1.0e-14);

        // At theta = 3*pi/2: Type-I stays non-negative (+2.0), Type-II advances (+2.0).
        let d_three_half_pi = eng
            .zero_delay_drift_at(&[3.0 * FRAC_PI_2, 3.0 * FRAC_PI_2])
            .unwrap();
        assert!((d_three_half_pi[0] - 2.0).abs() < 1.0e-14);
        assert!((d_three_half_pi[1] - 2.0).abs() < 1.0e-14);

        // Calibrated=true without passport attestation is refused at the kernel boundary.
        let mut unverified_cal = prog.clone();
        unverified_cal.calibrated = true;
        assert_eq!(
            CompiledKuramotoV1::from_program(unverified_cal).err(),
            Some(
                "calibrated programs require passport_sha256 and measurement source record identifiers"
            )
        );

        let mut bad_passport = prog.clone();
        bad_passport.passport_sha256 = Some("NOT_HEX".to_string());
        assert_eq!(
            CompiledKuramotoV1::from_program(bad_passport).err(),
            Some("passport_sha256 must be a 64-character lowercase hexadecimal digest")
        );

        let mut empty_iaf_rec = prog;
        empty_iaf_rec.passport_sha256 = Some("a".repeat(64));
        empty_iaf_rec.iaf_source_record_id = Some("   ".to_string());
        assert_eq!(
            CompiledKuramotoV1::from_program(empty_iaf_rec).err(),
            Some("iaf_source_record_id must be a non-empty identifier")
        );
    }

    #[test]
    fn node_roles_validate_and_resolve_named_oscillator_indices() {
        let mut prog = sample_program(16, 0.005, 0.01);
        let mut roles = vec![None; 16];
        roles[2] = Some(OscillatorRole::Gamma);
        roles[6] = Some(OscillatorRole::Theta);
        roles[15] = Some(OscillatorRole::Respiratory);
        prog.node_roles = roles;

        let json = serde_json::to_string(&prog).expect("serialise");
        let eng = CompiledKuramotoV1::from_json(&json).expect("valid roles");
        assert_eq!(
            eng.node_index_for_role(OscillatorRole::SlowOscillation),
            None
        );
        assert_eq!(eng.node_index_for_role(OscillatorRole::Gamma), Some(2));
        assert_eq!(eng.node_index_for_role(OscillatorRole::Theta), Some(6));
        assert_eq!(
            eng.node_index_for_role(OscillatorRole::Respiratory),
            Some(15)
        );
        assert_eq!(OscillatorRole::SlowOscillation.as_str(), "slow_oscillation");
        assert_eq!(OscillatorRole::Theta.as_str(), "theta");
        assert_eq!(OscillatorRole::Gamma.as_str(), "gamma");
        assert_eq!(OscillatorRole::Respiratory.as_str(), "respiratory");
        assert_eq!(
            OscillatorRole::from_label("slow_oscillation"),
            Some(OscillatorRole::SlowOscillation)
        );
        assert_eq!(OscillatorRole::from_label("invalid_role"), None);

        // Unknown role label in JSON is refused at deserialisation time.
        let bad_json = json.replace("\"respiratory\"", "\"invalid_role\"");
        assert!(CompiledKuramotoV1::from_json(&bad_json).is_err());

        // Length mismatch refused.
        let mut bad_len = prog.clone();
        bad_len.node_roles = vec![Some(OscillatorRole::Theta)];
        assert_eq!(
            CompiledKuramotoV1::from_program(bad_len).err(),
            Some("node_roles length must match node_names length")
        );

        // Duplicate role assignment refused.
        let mut dup_role = prog;
        dup_role.node_roles[7] = Some(OscillatorRole::Theta);
        assert_eq!(
            CompiledKuramotoV1::from_program(dup_role).err(),
            Some("node_roles must not assign the same role to multiple oscillators")
        );
    }

    #[test]
    fn reset_is_zero_allocation_and_bit_identical_to_fresh_compilation() {
        let mut prog = sample_program(8, 0.005, 0.02);
        prog.plasticity_eta = 0.8;
        prog.plasticity_decay = 0.1;
        for edge in &mut prog.edges {
            edge.plastic = true;
        }

        let mut fresh = CompiledKuramotoV1::from_program(prog.clone()).expect("fresh");
        let mut eng = CompiledKuramotoV1::from_program(prog).expect("engine");

        let theta_ptr = eng.theta.as_ptr();
        let edges_ptr = eng.edges.as_ptr();
        let hist_sin_ptr = eng.hist_sin.as_ptr();
        let hist_cos_ptr = eng.hist_cos.as_ptr();
        let meta_ptr = eng.meta_ring.as_ptr();
        let obs_ptr = eng.obs_slots.as_ptr();

        // Mutate every runtime subsystem: observations, stimulus drives, phases, plastic edges, RNG.
        eng.set_observations(&[RuntimeSensorObservation {
            obs_idx: 0,
            phase_rad: 1.23,
            omega_rad_s: 60.0,
            quality: 0.9,
            latency_s: 0.01,
        }])
        .expect("obs");
        eng.set_stimulus_drives(&[0.95]).expect("drives");
        let _ = eng.step(200);
        eng.set_phases(&[0.5; 8]).expect("phases");
        let _ = eng.step(50);

        // Reset in place: every heap allocation pointer must remain identical.
        eng.reset();
        assert_eq!(eng.theta.as_ptr(), theta_ptr);
        assert_eq!(eng.edges.as_ptr(), edges_ptr);
        assert_eq!(eng.hist_sin.as_ptr(), hist_sin_ptr);
        assert_eq!(eng.hist_cos.as_ptr(), hist_cos_ptr);
        assert_eq!(eng.meta_ring.as_ptr(), meta_ptr);
        assert_eq!(eng.obs_slots.as_ptr(), obs_ptr);

        // Subsequent evolution must be 0-ULP bit-identical to a freshly compiled engine.
        let s_reset = eng.step(120).expect("reset step");
        let s_fresh = fresh.step(120).expect("fresh step");
        assert_eq!(s_reset.step_count, s_fresh.step_count);
        assert_eq!(s_reset.t_s.to_bits(), s_fresh.t_s.to_bits());
        assert_eq!(s_reset.r_global.to_bits(), s_fresh.r_global.to_bits());
        assert_eq!(s_reset.r_target.to_bits(), s_fresh.r_target.to_bits());
        assert_eq!(
            s_reset.metastability.to_bits(),
            s_fresh.metastability.to_bits()
        );
        for (a, b) in eng.theta.iter().zip(fresh.theta.iter()) {
            assert_eq!(a.to_bits(), b.to_bits());
        }
        for (ea, eb) in eng.edges.iter().zip(fresh.edges.iter()) {
            assert_eq!(ea.k.to_bits(), eb.k.to_bits());
            assert_eq!(ea.a_weight.to_bits(), eb.a_weight.to_bits());
            assert_eq!(ea.b_weight.to_bits(), eb.b_weight.to_bits());
        }
    }
}
