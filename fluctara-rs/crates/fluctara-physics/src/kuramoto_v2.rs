// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Compiled Stuart-Landau Multi-Organ Oscillator Engine (v2)

//! Complex Stuart-Landau multi-organ coupled oscillator network with dual-timescale delays.
//!
//! [`CompiledKuramotoV2`] extends the phase-only [`crate::CompiledKuramotoV1`] kernel to
//! full complex-amplitude Stuart-Landau oscillators $z_i(t) = x_i(t) + \mathrm{i} y_i(t)$
//! (Landau 1944; Stuart 1960; Kuramoto 1984) supporting four-organ neuro-cardio-respiratory-
//! visceral models (cortical slow oscillation, theta, gamma, cardiac, respiratory, gastric
//! `0.05 Hz`, and pupil/LC-NE rhythms):
//!
//! $$\dot{z}_i = \bigl(\mu_{\text{eff},i}(t) + \mathrm{i}\omega_{\text{eff},i}(t) - |z_i|^2\bigr) z_i
//!   + \sum_{e \in \mathcal{E}_{\text{phase}}(i)} K_e \, \mathrm{e}^{-\mathrm{i}\alpha_e}
//!     \frac{z_j(t - \tau_e)^{n_e}}{\max\bigl(|z_j(t - \tau_e)|, \sqrt{\mu_j}\bigr)^{n_e - 1}}
//!     \frac{\bar{z}_i^{m_e - 1}}{\max\bigl(|z_i|, \sqrt{\mu_i}\bigr)^{m_e - 1}}
//!   + \sigma_i \xi_i(t)$$
//!
//! where:
//!
//! - **Hopf limit-cycle radius:** An uncoupled supercritical Stuart-Landau oscillator with
//!   bifurcation parameter $\mu_i > 0$ (dimensionless; $\text{s}^{-1}$ in unit-normalised
//!   time) converges exponentially to the stable limit cycle $|z_i| = \sqrt{\mu_i}$
//!   (Kuramoto 1984, Ch. 2).
//! - **Amplitude-normalised $n:m$ harmonic phase coupling with frustration** ([`CouplingModeV2::PhaseHarmonic`]):
//!   Generalises 1:1 Sakaguchi-Kuramoto frustrated coupling (Sakaguchi & Kuramoto 1986,
//!   *Prog. Theor. Phys.* 76:576) to $n:m$ phase locking (Tass et al. 1998,
//!   *Phys. Rev. Lett.* 81:3291; Pikovsky, Rosenblum & Kurths 2001). For $n_e = m_e = 1$
//!   the denominators equal $1$ and the term reduces identically to linear diffusive coupling
//!   $K_e z_j(t - \tau_e) \mathrm{e}^{-\mathrm{i}\alpha_e}$; on the limit cycles
//!   $|z_k| = \sqrt{\mu_k}$ it drives
//!   $\dot{\theta}_i = \omega_{\text{eff},i} + \sum_e K_e \frac{\sqrt{\mu_j}}{\sqrt{\mu_i}} \sin(n_e \theta_j(t - \tau_e) - m_e \theta_i - \alpha_e)$,
//!   while remaining bounded by $|C_e| \le |K_e| |z_j|$ at large amplitudes for every
//!   $(n_e, m_e) \in \{1, \dots, 8\}^2$ so the cubic restoring term $-|z_i|^2 z_i$ always
//!   dominates and preserves a finite global invariant ball.
//! - **RSA phase-to-frequency coupling** ([`CouplingModeV2::RsaPhaseToFrequency`]):
//!   Modulates target instantaneous angular velocity
//!   $\omega_{\text{eff},i}(t) = \omega_i + \sum_e K_e \cos(\theta_j(t - \tau_e) - \alpha_e)$
//!   ($\text{rad}\,\text{s}^{-1}$), capturing respiratory sinus arrhythmia on cardiac
//!   pacemakers (Lehrer & Gevirtz 2014, *Front. Psychol.* 5:756).
//! - **PAC phase-to-amplitude coupling** ([`CouplingModeV2::PacPhaseToAmplitude`]):
//!   Modulates target Hopf parameter
//!   $\mu_{\text{eff},i}(t) = \mathrm{clamp}(\mu_i + \sum_e K_e \cos(\theta_j(t - \tau_e) - \alpha_e), \mu_{\min}, \mu_{\max})$,
//!   modulating fast oscillator envelopes by slow-rhythm phase.
//! - **Lawson integrating-factor RK2 (Heun) integration:** Exact analytical rotation
//!   $\mathrm{e}^{\mathrm{i}\omega_{\text{eff}}\Delta t}$ removes rotational stiffness for fast
//!   oscillators (Lawson 1967, *SIAM J. Numer. Anal.* 4:372), preserving $\mathcal{O}(\Delta t^2)$
//!   deterministic accuracy including under time-varying RSA $\omega_{\text{eff}}(t)$.
//! - **Dual-timescale circular delay rings:** Every oscillator maintains a fast cortical
//!   delay ring (`dt_s`, up to `1.0 s`) and a decimated slow autonomic/visceral delay ring
//!   (`slow_decimation * dt_s`, e.g. `50 ms`, up to `20.0 s`) with linear interpolation and
//!   zero per-step heap allocation. Slow-ring edges are statically bounded to
//!   $|\omega_{\text{src,max}}| \Delta t_{\text{slow}} \le 2\pi \cdot 0.05\;\text{rad}$
//!   ($\ge 20$ slow samples per cycle), where $|\omega_{\text{src,max}}|$ sums natural
//!   frequency $|\omega_s|$, incoming RSA headroom, and conservative incoming phase-harmonic
//!   frequency pull, bounding worst-case unit-radius linear-interpolation chord error to
//!   $1 - \cos(\pi/20) \approx 1.23\%$.
//! - **Cross-target IEEE-754 bit determinism:** All transcendentals route through [`libm`]
//!   paired with a self-contained 128-bit `Pcg64Mcg` generator (O'Neill 2014,
//!   HMC-CS-2014-0905) and Marsaglia polar normal sampler (Marsaglia & Bray 1964,
//!   *SIAM Rev.* 6:260), producing bit-identical `f64` trajectories across `x86_64`, PyO3,
//!   and `wasm32`.
//! - **Observable numerical guards:** Per-node counters `radius_clamp_counts` and
//!   `nonfinite_reset_counts` are emitted on every [`CompiledKuramotoV2Snapshot`] so
//!   transient radius-guard clamps or non-finite recoveries are never silent.
//!
//! ### References
//!
//! - Kuramoto, Y. (1984). *Chemical Oscillations, Waves, and Turbulence*. Springer.
//! - Sakaguchi, H., & Kuramoto, Y. (1986). *Prog. Theor. Phys.* 76(3):576–581.
//! - Lawson, J. D. (1967). *SIAM J. Numer. Anal.* 4(3):372–380.
//! - Tass, P., et al. (1998). *Phys. Rev. Lett.* 81(15):3291–3294.
//! - Marsaglia, G., & Bray, T. A. (1964). *SIAM Rev.* 6(3):260–264.
//! - O'Neill, M. E. (2014). *PCG: A Family of Simple Fast Space-Efficient Statistically Good
//!   Algorithms for Random Number Generation*. Harvey Mudd College TR HMC-CS-2014-0905.
//! - Rebollo, I., Devauchelle, A.-D., Béranger, B., & Tallon-Baudry, C. (2018).
//!   *eLife* 7:e33321.
//! - Steriade, M., Nuñez, A., & Amzica, F. (1993). *J. Neurosci.* 13(8):3252–3265.
//! - Lehrer, P. M., & Gevirtz, R. (2014). *Front. Psychol.* 5:756.
//!
//! ### Scientific Scope Boundary
//!
//! All complex trajectories, order parameters, and multi-organ couplings are mathematical
//! oscillator hypotheses over structural priors and illustrative autonomic defaults.
//! Execution does not measure biological tissue or establish clinical or therapeutic efficacy.
//!
//! ### Example
//!
//! ```
//! use fluctara_physics::kuramoto_v2::{
//!     CompiledEdgeV2, CompiledKuramotoProgramV2, CompiledKuramotoV2, CouplingModeV2,
//!     DelayRingKind,
//! };
//!
//! let mut program = CompiledKuramotoProgramV2::minimal_two_node(6.0, 12.0, 2, 1, 1.5);
//! program.validate().expect("valid Stuart-Landau program");
//! let mut engine = CompiledKuramotoV2::new(program).expect("construct v2 engine");
//! let snap = engine.step_n(200);
//! assert_eq!(snap.step_index, 200);
//! assert!(snap.amplitudes[0] > 0.5);
//! ```

use core::f64::consts::TAU;
use serde::{Deserialize, Serialize};

/// Canonical model identifier emitted on [`CompiledKuramotoV2Snapshot`].
pub const COMPILED_KURAMOTO_V2_MODEL_NAME: &str = "fluctara.compiled-kuramoto-stuart-landau";

/// Semantic model version of [`CompiledKuramotoV2`].
pub const COMPILED_KURAMOTO_V2_MODEL_VERSION: &str = "2.0.0";

/// JSON schema tag required on serialised [`CompiledKuramotoProgramV2`] artefacts.
pub const COMPILED_KURAMOTO_SCHEMA_V2: &str = "fluctara.compiled-kuramoto-program.v2";

/// Minimum number of coupled oscillators in a v2 program.
pub const MIN_OSCILLATORS_V2: usize = 2;

/// Maximum number of coupled oscillators in a v2 program.
pub const MAX_OSCILLATORS_V2: usize = 64;

/// Minimum admitted integration step $\Delta t$, in seconds.
pub const MIN_DT_S_V2: f64 = 1.0e-4;

/// Maximum admitted integration step $\Delta t$, in seconds.
pub const MAX_DT_S_V2: f64 = 0.050;

/// Default slow-ring decimation factor (`50` steps at `1 ms` = `50 ms` slow cadence).
pub const DEFAULT_SLOW_DECIMATION: usize = 50;

/// Maximum admitted slow-ring decimation factor.
pub const MAX_SLOW_DECIMATION: usize = 500;

/// Maximum fast-ring delay in seconds (`1.0 s`).
pub const MAX_FAST_DELAY_S: f64 = 1.0;

/// Maximum slow-ring autonomic/visceral delay in seconds (`20.0 s`).
pub const MAX_SLOW_DELAY_S: f64 = 20.0;

/// Maximum fast-ring capacity in samples per node.
pub const MAX_FAST_RING_STEPS: usize = 2048;

/// Maximum slow-ring capacity in decimated samples per node.
pub const MAX_SLOW_RING_STEPS: usize = 512;

/// Minimum Hopf bifurcation parameter $\mu_i > 0$.
pub const MIN_MU_V2: f64 = 0.01;

/// Maximum Hopf bifurcation parameter $\mu_i$.
pub const MAX_MU_V2: f64 = 4.0;

/// Maximum absolute edge coupling magnitude $|K_e|$.
pub const MAX_COUPLING_V2: f64 = 50.0;

/// Maximum harmonic ratio order $n_e, m_e$ for $n:m$ phase coupling.
pub const MAX_HARMONIC_ORDER: u8 = 8;

/// Maximum additive complex Wiener diffusion $\sigma_i$ ($\text{s}^{-1/2}$).
pub const MAX_NOISE_SIGMA_V2: f64 = 20.0;

/// Maximum absolute natural or effective angular velocity $|\omega|$, in $\text{rad}\,\text{s}^{-1}$.
pub const MAX_OMEGA_RAD_S_V2: f64 = 2_000.0;

/// Maximum admitted slow-ring source phase advance per decimated slow sample, in radians
/// ($2\pi \times 0.05 = \pi / 10 \approx 0.3142\;\text{rad}$, i.e. $\ge 20$ slow samples per cycle).
///
/// Guarantees a worst-case unit-radius linear-interpolation chord error of at most
/// $1 - \cos(\pi / 20) \approx 1.23\%$ (corresponding to $\le 1.0\;\text{Hz}$ worst-case source
/// frequency, including incoming RSA coupling headroom, at the default $50\;\text{ms}$ slow cadence).
pub const MAX_SLOW_RING_PHASE_STEP_RAD: f64 = TAU * 0.05;

/// Maximum aggregate per-target incoming harmonic gain
/// $G_i = \sum_{e \in \mathcal{E}_{\text{phase}}(i)} |K_e|$ ($\text{s}^{-1}$) admitted by
/// [`CompiledKuramotoProgramV2::validate`].
///
/// Because [`CouplingModeV2::PhaseHarmonic`] normalises higher-order terms by
/// $\max(|z_j|, \sqrt{\mu_j})^{n_e - 1} \max(|z_i|, \sqrt{\mu_i})^{m_e - 1}$, every edge
/// satisfies $|C_e(z_i, z_j)| \le |K_e|\,|z_j|$ for all $n_e, m_e \in \{1, \dots, 8\}$.
/// At the network maximum radius $R = \max_k |z_k|$, the radial balance obeys
/// $\dot{R} \le (\mu_{\max,\text{eff}} + G_{\max}) R - R^3$, proving a deterministic global
/// invariant ball $R_{\text{inv}} = \sqrt{\mu_{\max,\text{eff}} + G_{\max}} \le \sqrt{4 + 60} = 8.0 < 16.0$
/// (`MAX_STATE_RADIUS`) for every admitted $(n_e, m_e)$ pair.
pub const MAX_LIMIT_CYCLE_FORCING_V2: f64 = 60.0;

/// Safety radius cap guarding explicit Heun against unphysical transient blow-up.
const MAX_STATE_RADIUS: f64 = 16.0;

/// Minimum amplitude floor used when extracting phase $\theta = \mathrm{atan2}(y, x)$.
const PHASE_EPS: f64 = 1.0e-15;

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

/// Exact integer complex power $(x + \mathrm{i} y)^k$ for $k \in \{0, \dots, 8\}$ without trig.
#[inline]
fn complex_pow_u8(re: f64, im: f64, exp: u8) -> (f64, f64) {
    let mut acc_re = 1.0;
    let mut acc_im = 0.0;
    let mut base_re = re;
    let mut base_im = im;
    let mut e = exp;
    while e > 0 {
        if (e & 1) == 1 {
            let nr = acc_re * base_re - acc_im * base_im;
            let ni = acc_re * base_im + acc_im * base_re;
            acc_re = nr;
            acc_im = ni;
        }
        e >>= 1;
        if e > 0 {
            let nr = base_re * base_re - base_im * base_im;
            let ni = 2.0 * base_re * base_im;
            base_re = nr;
            base_im = ni;
        }
    }
    (acc_re, acc_im)
}

/// Coupling mechanism carried by a directed edge in [`CompiledKuramotoV2`].
///
/// Implements $n:m$ frustrated phase coupling (Sakaguchi & Kuramoto 1986; Tass et al. 1998),
/// phase-to-frequency respiratory sinus arrhythmia modulation (Lehrer & Gevirtz 2014), and
/// cross-frequency phase-to-amplitude Hopf envelope modulation (Kuramoto 1984).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CouplingModeV2 {
    /// Amplitude-normalised complex $n:m$ harmonic phase coupling
    /// $K_e e^{-i\alpha_e} \frac{z_j(t - \tau_e)^{n_e}}{\max(|z_j|, \sqrt{\mu_j})^{n_e - 1}} \frac{\bar{z}_i^{m_e - 1}}{\max(|z_i|, \sqrt{\mu_i})^{m_e - 1}}$
    /// ($K_e$ in $\text{rad}\,\text{s}^{-1}$ at unit radius; reduces identically to
    /// $K_e z_j e^{-i\alpha_e}$ for $n_e = m_e = 1$; Sakaguchi & Kuramoto 1986; Tass et al. 1998).
    PhaseHarmonic,
    /// Respiratory sinus arrhythmia phase-to-frequency modulation
    /// $\Delta\omega_i = K_e \cos(\theta_j(t - \tau_e) - \alpha_e)$
    /// ($\text{rad}\,\text{s}^{-1}$; Lehrer & Gevirtz 2014).
    RsaPhaseToFrequency,
    /// Cross-frequency phase-to-amplitude modulation
    /// $\Delta\mu_i = K_e \cos(\theta_j(t - \tau_e) - \alpha_e)$
    /// (dimensionless Hopf parameter modulation in $\text{s}^{-1}$ normalised units).
    PacPhaseToAmplitude,
}

/// Delay buffer timescale selected for a directed edge.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DelayRingKind {
    /// Fast cortical delay ring sampled every integration step (`dt_s` in s, up to `1.0 s`).
    Fast,
    /// Decimated slow autonomic/visceral delay ring (`slow_decimation * dt_s` in s, up to `20.0 s`).
    /// Source phase advance per slow step is bounded by [`MAX_SLOW_RING_PHASE_STEP_RAD`].
    Slow,
}

/// Semantic multi-organ rhythm role optionally declared on a v2 oscillator node.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OscillatorRoleV2 {
    /// Cortical slow oscillation (`0.5–2.0 Hz`; Steriade, Nuñez & Amzica 1993).
    SlowOscillation,
    /// Hippocampal or cortical theta rhythm (`4–8 Hz`).
    Theta,
    /// Auditory or cortical gamma carrier rhythm (`30–80 Hz`).
    Gamma,
    /// Respiratory pacemaker (`~0.10 Hz`; Lehrer & Gevirtz 2014).
    Respiratory,
    /// Cardiac sinoatrial pacemaker (`~1.0 Hz`).
    Cardiac,
    /// Gastric Interstitial Cells of Cajal slow wave (`~0.05 Hz`, 3 cpm; Rebollo et al. 2018).
    Gastric,
    /// Pupil / locus coeruleus-noradrenergic arousal oscillation (illustrative infraslow default `~0.15 Hz`).
    Pupil,
}

/// Validated directed coupling edge for [`CompiledKuramotoProgramV2`].
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CompiledEdgeV2 {
    /// Source oscillator index $j \in [0, N)$.
    pub source: usize,
    /// Target oscillator index $i \in [0, N)$.
    pub target: usize,
    /// Coupling gain $K_e$ (rad/s for phase/RSA, dimensionless for PAC $\Delta\mu$).
    pub coupling: f64,
    /// Conduction delay $\tau_e \ge 0$, in seconds (`<= 1.0 s` Fast, `<= 20.0 s` Slow).
    pub delay_s: f64,
    /// Intrinsic phase offset / frustration $\alpha_e$, in radians.
    pub frustration_rad: f64,
    /// Coupling mechanism ([`CouplingModeV2`]).
    pub mode: CouplingModeV2,
    /// Source harmonic order $n_e \in [1, 8]$ (used by [`CouplingModeV2::PhaseHarmonic`]).
    #[serde(default = "default_order_one")]
    pub n_order: u8,
    /// Target harmonic order $m_e \in [1, 8]$ (used by [`CouplingModeV2::PhaseHarmonic`]).
    #[serde(default = "default_order_one")]
    pub m_order: u8,
    /// Delay ring used to sample $z_j(t - \tau_e)$.
    #[serde(default = "default_delay_ring")]
    pub delay_ring: DelayRingKind,
}

fn default_order_one() -> u8 {
    1
}

fn default_delay_ring() -> DelayRingKind {
    DelayRingKind::Fast
}

/// JSON-serialisable compiled specification for [`CompiledKuramotoV2`].
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CompiledKuramotoProgramV2 {
    /// Schema identifier; must equal [`COMPILED_KURAMOTO_SCHEMA_V2`].
    pub schema: String,
    /// Semantic model version; must equal [`COMPILED_KURAMOTO_V2_MODEL_VERSION`].
    pub model_version: String,
    /// Fast integration time step $\Delta t$, in seconds.
    pub dt_s: f64,
    /// Slow-ring decimation stride in fast integration steps (e.g. `50` for `50 ms` at `1 ms` `dt_s`).
    pub slow_decimation: usize,
    /// Deterministic 64-bit PRNG seed.
    pub seed: u64,
    /// Unique human-readable node identifiers.
    pub node_ids: Vec<String>,
    /// Optional unique per-node multi-organ semantic roles (`None` or length `N`).
    #[serde(default)]
    pub node_roles: Vec<Option<OscillatorRoleV2>>,
    /// Intrinsic natural angular velocities $\omega_i = 2\pi f_i$, in rad/s.
    pub omega_rad_s: Vec<f64>,
    /// Intrinsic Hopf bifurcation parameters $\mu_i \in [0.01, 4.0]$ (limit-cycle radius $\sqrt{\mu_i}$).
    pub mu: Vec<f64>,
    /// Additive isotropic complex Wiener noise amplitudes $\sigma_i \ge 0$.
    pub noise_sigma: Vec<f64>,
    /// Initial real coordinates $x_i(0)$.
    pub initial_re: Vec<f64>,
    /// Initial imaginary coordinates $y_i(0)$.
    pub initial_im: Vec<f64>,
    /// Directed coupling edges.
    pub edges: Vec<CompiledEdgeV2>,
    /// Subset of oscillator indices included in `target_order_parameter_r`.
    #[serde(default)]
    pub target_indices: Vec<usize>,
    /// Optional SHA-256 hex digest of the structural prior used to compile this program.
    #[serde(default)]
    pub prior_sha256: Option<String>,
    /// Optional SHA-256 hex digest of this compiled program payload.
    #[serde(default)]
    pub program_sha256: Option<String>,
}

impl CompiledKuramotoProgramV2 {
    /// Build a minimal valid two-node $n:m$ phase-coupled Stuart-Landau program for testing or examples.
    pub fn minimal_two_node(
        source_hz: f64,
        target_hz: f64,
        n_order: u8,
        m_order: u8,
        coupling: f64,
    ) -> Self {
        Self {
            schema: COMPILED_KURAMOTO_SCHEMA_V2.to_string(),
            model_version: COMPILED_KURAMOTO_V2_MODEL_VERSION.to_string(),
            dt_s: 0.001,
            slow_decimation: DEFAULT_SLOW_DECIMATION,
            seed: 42,
            node_ids: vec!["source".to_string(), "target".to_string()],
            node_roles: vec![None, None],
            omega_rad_s: vec![TAU * source_hz, TAU * target_hz],
            mu: vec![1.0, 1.0],
            noise_sigma: vec![0.0, 0.0],
            initial_re: vec![1.0, 0.8],
            initial_im: vec![0.0, 0.6],
            edges: vec![CompiledEdgeV2 {
                source: 0,
                target: 1,
                coupling,
                delay_s: 0.0,
                frustration_rad: 0.0,
                mode: CouplingModeV2::PhaseHarmonic,
                n_order,
                m_order,
                delay_ring: DelayRingKind::Fast,
            }],
            target_indices: vec![0, 1],
            prior_sha256: None,
            program_sha256: None,
        }
    }

    /// Validate all structural, physical, and delay-ring bounds before constructing a runtime engine.
    pub fn validate(&self) -> Result<(), String> {
        if self.schema != COMPILED_KURAMOTO_SCHEMA_V2 {
            return Err(format!(
                "unsupported schema '{}'; expected '{}'",
                self.schema, COMPILED_KURAMOTO_SCHEMA_V2
            ));
        }
        if self.model_version != COMPILED_KURAMOTO_V2_MODEL_VERSION {
            return Err(format!(
                "unsupported model_version '{}'; expected '{}'",
                self.model_version, COMPILED_KURAMOTO_V2_MODEL_VERSION
            ));
        }
        if !self.dt_s.is_finite() || !(MIN_DT_S_V2..=MAX_DT_S_V2).contains(&self.dt_s) {
            return Err(format!(
                "dt_s must be finite in [{MIN_DT_S_V2}, {MAX_DT_S_V2}]"
            ));
        }
        if self.slow_decimation == 0 || self.slow_decimation > MAX_SLOW_DECIMATION {
            return Err(format!(
                "slow_decimation must be in [1, {MAX_SLOW_DECIMATION}]"
            ));
        }
        let n = self.node_ids.len();
        if !(MIN_OSCILLATORS_V2..=MAX_OSCILLATORS_V2).contains(&n) {
            return Err(format!(
                "oscillator count must be in [{MIN_OSCILLATORS_V2}, {MAX_OSCILLATORS_V2}]"
            ));
        }
        if self.omega_rad_s.len() != n
            || self.mu.len() != n
            || self.noise_sigma.len() != n
            || self.initial_re.len() != n
            || self.initial_im.len() != n
        {
            return Err("per-node parameter vectors must all match node_ids length".to_string());
        }
        if !self.node_roles.is_empty() && self.node_roles.len() != n {
            return Err("node_roles must be empty or match node_ids length".to_string());
        }
        let mut seen_ids = std::collections::BTreeSet::new();
        for id in &self.node_ids {
            if id.trim().is_empty() || !seen_ids.insert(id.as_str()) {
                return Err("node_ids must be non-empty and unique".to_string());
            }
        }
        let mut seen_roles = std::collections::HashSet::new();
        for role in self.node_roles.iter().flatten() {
            if !seen_roles.insert(*role) {
                return Err("node_roles must not repeat the same semantic role".to_string());
            }
        }
        for i in 0..n {
            let w = self.omega_rad_s[i];
            if !w.is_finite() || w.abs() > MAX_OMEGA_RAD_S_V2 {
                return Err(format!(
                    "omega_rad_s[{i}] must be finite with |omega| <= {MAX_OMEGA_RAD_S_V2}"
                ));
            }
            let mu = self.mu[i];
            if !mu.is_finite() || !(MIN_MU_V2..=MAX_MU_V2).contains(&mu) {
                return Err(format!(
                    "mu[{i}] must be finite in [{MIN_MU_V2}, {MAX_MU_V2}]"
                ));
            }
            let sig = self.noise_sigma[i];
            if !sig.is_finite() || !(0.0..=MAX_NOISE_SIGMA_V2).contains(&sig) {
                return Err(format!(
                    "noise_sigma[{i}] must be finite in [0.0, {MAX_NOISE_SIGMA_V2}]"
                ));
            }
            let re = self.initial_re[i];
            let im = self.initial_im[i];
            if !re.is_finite() || !im.is_finite() || libm::hypot(re, im) > MAX_STATE_RADIUS {
                return Err(format!(
                    "initial state[{i}] must be finite with |z| <= {MAX_STATE_RADIUS}"
                ));
            }
        }
        for &idx in &self.target_indices {
            if idx >= n {
                return Err(format!("target_indices entry {idx} out of range 0..{n}"));
            }
        }
        let fast_dt = self.dt_s;
        let slow_dt = self.dt_s * (self.slow_decimation as f64);

        // Precompute per-node incoming RSA/PAC headroom and aggregate harmonic gain
        // G_i = sum |K_e| to enforce both the global invariant ball (R_inv <= 8.0 < 16.0)
        // and worst-case slow-ring phase advance including incoming harmonic frequency pull.
        let mut rsa_headroom = vec![0.0_f64; n];
        let mut pac_headroom = vec![0.0_f64; n];
        let mut harmonic_gain = vec![0.0_f64; n];
        for (e_idx, edge) in self.edges.iter().enumerate() {
            if edge.source >= n || edge.target >= n {
                return Err(format!("edge[{e_idx}] node index out of range 0..{n}"));
            }
            if !edge.coupling.is_finite() || edge.coupling.abs() > MAX_COUPLING_V2 {
                return Err(format!(
                    "edge[{e_idx}].coupling must be finite with |K| <= {MAX_COUPLING_V2}"
                ));
            }
            if !edge.frustration_rad.is_finite() {
                return Err(format!("edge[{e_idx}].frustration_rad must be finite"));
            }
            if !edge.delay_s.is_finite() || edge.delay_s < 0.0 {
                return Err(format!(
                    "edge[{e_idx}].delay_s must be finite and non-negative"
                ));
            }
            if edge.n_order == 0
                || edge.n_order > MAX_HARMONIC_ORDER
                || edge.m_order == 0
                || edge.m_order > MAX_HARMONIC_ORDER
            {
                return Err(format!(
                    "edge[{e_idx}] harmonic orders (n={}, m={}) must be in 1..={MAX_HARMONIC_ORDER}",
                    edge.n_order, edge.m_order
                ));
            }
            match edge.mode {
                CouplingModeV2::RsaPhaseToFrequency => {
                    rsa_headroom[edge.target] += edge.coupling.abs();
                }
                CouplingModeV2::PhaseHarmonic => {
                    harmonic_gain[edge.target] += edge.coupling.abs();
                }
                CouplingModeV2::PacPhaseToAmplitude => {
                    pac_headroom[edge.target] += edge.coupling.abs();
                }
            }
        }
        let mut max_inv_sq = 0.0_f64;
        let mut mu_eff_max = vec![0.0_f64; n];
        let mut mu_eff_min = vec![0.0_f64; n];
        for target_idx in 0..n {
            let gain = harmonic_gain[target_idx];
            if !gain.is_finite() || gain > MAX_LIMIT_CYCLE_FORCING_V2 {
                return Err(format!(
                    "target[{target_idx}] aggregate harmonic gain {gain:.3} exceeds {MAX_LIMIT_CYCLE_FORCING_V2}"
                ));
            }
            mu_eff_max[target_idx] =
                (self.mu[target_idx] + pac_headroom[target_idx]).clamp(MIN_MU_V2, MAX_MU_V2);
            mu_eff_min[target_idx] =
                (self.mu[target_idx] - pac_headroom[target_idx]).clamp(MIN_MU_V2, MAX_MU_V2);
            let inv_sq = mu_eff_max[target_idx] + gain;
            if inv_sq > max_inv_sq {
                max_inv_sq = inv_sq;
            }
        }
        let global_r_inv = libm::sqrt(max_inv_sq);
        let r_bound: Vec<f64> = (0..n)
            .map(|idx| {
                if harmonic_gain[idx] == 0.0 {
                    libm::sqrt(mu_eff_max[idx])
                } else {
                    global_r_inv
                }
            })
            .collect();
        // Conservative worst-case incoming harmonic angular pull on each node i (rad/s):
        // |C_e(z_i, z_j)| / |z_i| <= |K_e| * r_bound[j] / sqrt(mu_eff_min[i]) on the limit cycle.
        let mut harmonic_pull = vec![0.0_f64; n];
        for edge in &self.edges {
            if edge.mode == CouplingModeV2::PhaseHarmonic {
                let r_min_dst = libm::sqrt(mu_eff_min[edge.target]);
                harmonic_pull[edge.target] +=
                    edge.coupling.abs() * (r_bound[edge.source] / r_min_dst);
            }
        }
        for (e_idx, edge) in self.edges.iter().enumerate() {
            match edge.delay_ring {
                DelayRingKind::Fast => {
                    if edge.delay_s > MAX_FAST_DELAY_S {
                        return Err(format!(
                            "edge[{e_idx}] fast delay {} s exceeds {MAX_FAST_DELAY_S} s; use DelayRingKind::Slow",
                            edge.delay_s
                        ));
                    }
                    let needed = libm::ceil(edge.delay_s / fast_dt) as usize + 2;
                    if needed > MAX_FAST_RING_STEPS {
                        return Err(format!(
                            "edge[{e_idx}] fast delay requires {needed} steps (> {MAX_FAST_RING_STEPS})"
                        ));
                    }
                }
                DelayRingKind::Slow => {
                    if edge.delay_s > MAX_SLOW_DELAY_S {
                        return Err(format!(
                            "edge[{e_idx}] slow delay {} s exceeds {MAX_SLOW_DELAY_S} s",
                            edge.delay_s
                        ));
                    }
                    let needed = libm::ceil(edge.delay_s / slow_dt) as usize + 2;
                    if needed > MAX_SLOW_RING_STEPS {
                        return Err(format!(
                            "edge[{e_idx}] slow delay requires {needed} slow steps (> {MAX_SLOW_RING_STEPS})"
                        ));
                    }
                    let max_src_omega = (self.omega_rad_s[edge.source].abs()
                        + rsa_headroom[edge.source]
                        + harmonic_pull[edge.source])
                        .min(MAX_OMEGA_RAD_S_V2);
                    let phase_step = max_src_omega * slow_dt;
                    if phase_step > MAX_SLOW_RING_PHASE_STEP_RAD + 1.0e-12 {
                        return Err(format!(
                            "edge[{e_idx}] slow-ring source {} worst-case phase advance {phase_step:.4} rad/slow_step exceeds fidelity bound {MAX_SLOW_RING_PHASE_STEP_RAD:.4} rad (max_freq={:.3} Hz incl. RSA and harmonic pull at slow_dt={slow_dt:.4} s; linear chord error > 1.23%)",
                            edge.source,
                            max_src_omega / TAU
                        ));
                    }
                }
            }
        }
        Ok(())
    }
}

/// Self-contained 128-bit PCG64-MCG generator guaranteeing cross-target IEEE-754 bit identity.
#[derive(Debug, Clone)]
struct Pcg64Mcg {
    state: u128,
}

impl Pcg64Mcg {
    const MULTIPLIER: u128 = 0x2360_ED05_1FC6_5DA4_4385_DF64_9FCC_F645;

    fn from_seed(seed: u64) -> Self {
        let mut x = (seed as u128) | 1;
        x = x.wrapping_mul(Self::MULTIPLIER);
        x ^= x >> 64;
        Self { state: x | 1 }
    }

    #[inline]
    fn next_u64(&mut self) -> u64 {
        self.state = self.state.wrapping_mul(Self::MULTIPLIER);
        let xorshifted = ((self.state >> 64) ^ self.state) as u64;
        let rot = (self.state >> 122) as u32;
        xorshifted.rotate_right(rot)
    }

    #[inline]
    fn next_unit_f64(&mut self) -> f64 {
        let bits = self.next_u64() >> 11;
        (bits as f64) * (1.0 / ((1_u64 << 53) as f64))
    }

    /// Marsaglia polar normal draw using pure-Rust [`libm::log`] and [`libm::sqrt`].
    #[inline]
    fn next_normal_pair(&mut self) -> (f64, f64) {
        loop {
            let u1 = 2.0 * self.next_unit_f64() - 1.0;
            let u2 = 2.0 * self.next_unit_f64() - 1.0;
            let s = u1 * u1 + u2 * u2;
            if s > 1.0e-30 && s < 1.0 {
                let scale = libm::sqrt(-2.0 * libm::log(s) / s);
                return (u1 * scale, u2 * scale);
            }
        }
    }
}

/// Internal CSR-packed edge with precomputed frustration rotation and delay stride.
#[derive(Debug, Clone, Copy)]
struct PackedEdge {
    source: usize,
    coupling: f64,
    cos_alpha: f64,
    sin_alpha: f64,
    frustration_rad: f64,
    mode: CouplingModeV2,
    n_order: u8,
    m_order: u8,
    delay_ring: DelayRingKind,
    delay_steps_f64: f64,
}

/// Immutable diagnostic snapshot emitted by [`CompiledKuramotoV2`].
///
/// Includes complex coordinates $(x_i, y_i)$, limit-cycle amplitudes $|z_i|$, wrapped phases
/// $\theta_i \in [0, 2\pi)$ ($\text{rad}$), Kuramoto order parameters $R \in [0, 1]$
/// (Kuramoto 1984), effective RSA/PAC parameters, and cumulative per-node numerical guard
/// counters (`radius_clamp_counts`, `nonfinite_reset_counts`).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CompiledKuramotoV2Snapshot {
    /// Model identifier (`fluctara.compiled-kuramoto-stuart-landau`).
    pub model_name: String,
    /// Semantic model version (`2.0.0`).
    pub model_version: String,
    /// Completed integration step count.
    pub step_index: u64,
    /// Elapsed simulation time `step_index * dt_s`, in seconds ($\text{s}$).
    pub time_s: f64,
    /// Current real coordinates $x_i(t)$ (dimensionless).
    pub re: Vec<f64>,
    /// Current imaginary coordinates $y_i(t)$ (dimensionless).
    pub im: Vec<f64>,
    /// Instantaneous limit-cycle amplitudes $|z_i(t)|$ (dimensionless).
    pub amplitudes: Vec<f64>,
    /// Instantaneous oscillator phases $\theta_i(t) \in [0, 2\pi)$ ($\text{rad}$).
    pub phases: Vec<f64>,
    /// Global phase order parameter $R = \left|\frac{1}{N} \sum_i e^{i\theta_i}\right| \in [0, 1]$.
    pub order_parameter_r: f64,
    /// Global mean phase $\Psi \in [0, 2\pi)$ ($\text{rad}$).
    pub mean_phase_psi: f64,
    /// Order parameter over `target_indices` (equals global $R$ when `target_indices` is empty).
    pub target_order_parameter_r: f64,
    /// Last-step effective Hopf parameters $\mu_{\text{eff},i}$ (reflecting PAC modulation).
    pub effective_mu: Vec<f64>,
    /// Last-step effective angular velocities $\omega_{\text{eff},i}$ ($\text{rad}\,\text{s}^{-1}$, reflecting RSA modulation).
    pub effective_omega_rad_s: Vec<f64>,
    /// Cumulative per-node count of predictor or corrector steps clamped to `MAX_STATE_RADIUS`.
    pub radius_clamp_counts: Vec<u64>,
    /// Cumulative per-node count of non-finite predictor or corrector states reset to $(\sqrt{\mu_i}, 0)$.
    pub nonfinite_reset_counts: Vec<u64>,
}

/// Mutable scratch output slices populated by [`CompiledKuramotoV2::evaluate_drift`].
struct DriftOut<'a> {
    re: &'a mut [f64],
    im: &'a mut [f64],
    mu: &'a mut [f64],
    omega: &'a mut [f64],
}

/// Stateful complex Stuart-Landau multi-organ oscillator runtime with dual-timescale delay rings.
///
/// Integrates coupled Stuart-Landau oscillators (Landau 1944; Stuart 1960; Kuramoto 1984)
/// with frustrated $n:m$ harmonic coupling (Sakaguchi & Kuramoto 1986; Tass et al. 1998)
/// via a Lawson integrating-factor stochastic Heun scheme (Lawson 1967), using pure-Rust
/// [`libm`] transcendentals, 128-bit `Pcg64Mcg` (O'Neill 2014), and Marsaglia polar normal
/// draws (Marsaglia & Bray 1964) for cross-target IEEE-754 bit identity.
#[derive(Debug, Clone)]
pub struct CompiledKuramotoV2 {
    program: CompiledKuramotoProgramV2,
    n: usize,
    dt_s: f64,
    sqrt_dt: f64,
    slow_decimation: usize,
    step_index: u64,
    re: Vec<f64>,
    im: Vec<f64>,
    sqrt_mu: Vec<f64>,
    // Dual-timescale circular delay buffers (flat [node * cap + slot]).
    fast_cap: usize,
    fast_head: usize,
    fast_re: Vec<f64>,
    fast_im: Vec<f64>,
    slow_cap: usize,
    slow_head: usize,
    slow_re: Vec<f64>,
    slow_im: Vec<f64>,
    // CSR-grouped incoming edges per target oscillator.
    row_offsets: Vec<usize>,
    edges: Vec<PackedEdge>,
    // Preallocated scratch buffers (zero heap allocation in step()).
    k1_re: Vec<f64>,
    k1_im: Vec<f64>,
    k2_re: Vec<f64>,
    k2_im: Vec<f64>,
    pred_re: Vec<f64>,
    pred_im: Vec<f64>,
    noise_re: Vec<f64>,
    noise_im: Vec<f64>,
    effective_mu: Vec<f64>,
    effective_omega: Vec<f64>,
    omega1: Vec<f64>,
    radius_clamp_counts: Vec<u64>,
    nonfinite_reset_counts: Vec<u64>,
    rng: Pcg64Mcg,
}

impl CompiledKuramotoV2 {
    /// Construct and validate a deterministic [`CompiledKuramotoV2`] runtime.
    pub fn new(program: CompiledKuramotoProgramV2) -> Result<Self, String> {
        program.validate()?;
        let n = program.node_ids.len();
        let dt_s = program.dt_s;
        let slow_decimation = program.slow_decimation;
        let slow_dt = dt_s * (slow_decimation as f64);

        // Size fast & slow delay rings tightly to the maximum declared edge delay (minimum 4).
        let mut fast_cap: usize = 4;
        let mut slow_cap: usize = 4;
        for edge in &program.edges {
            match edge.delay_ring {
                DelayRingKind::Fast => {
                    let req = libm::ceil(edge.delay_s / dt_s) as usize + 3;
                    if req > fast_cap {
                        fast_cap = req;
                    }
                }
                DelayRingKind::Slow => {
                    let req = libm::ceil(edge.delay_s / slow_dt) as usize + 3;
                    if req > slow_cap {
                        slow_cap = req;
                    }
                }
            }
        }
        fast_cap = fast_cap.min(MAX_FAST_RING_STEPS);
        slow_cap = slow_cap.min(MAX_SLOW_RING_STEPS);

        // Group incoming edges by target oscillator (CSR layout).
        let mut per_target: Vec<Vec<PackedEdge>> = vec![Vec::new(); n];
        for edge in &program.edges {
            let (sin_a, cos_a) = libm::sincos(edge.frustration_rad);
            let delay_steps_f64 = match edge.delay_ring {
                DelayRingKind::Fast => edge.delay_s / dt_s,
                DelayRingKind::Slow => edge.delay_s / slow_dt,
            };
            per_target[edge.target].push(PackedEdge {
                source: edge.source,
                coupling: edge.coupling,
                cos_alpha: cos_a,
                sin_alpha: sin_a,
                frustration_rad: edge.frustration_rad,
                mode: edge.mode,
                n_order: edge.n_order,
                m_order: edge.m_order,
                delay_ring: edge.delay_ring,
                delay_steps_f64,
            });
        }
        let mut row_offsets = Vec::with_capacity(n + 1);
        let mut edges = Vec::with_capacity(program.edges.len());
        row_offsets.push(0);
        for mut row in per_target {
            edges.append(&mut row);
            row_offsets.push(edges.len());
        }

        let mut fast_re = vec![0.0; n * fast_cap];
        let mut fast_im = vec![0.0; n * fast_cap];
        let mut slow_re = vec![0.0; n * slow_cap];
        let mut slow_im = vec![0.0; n * slow_cap];
        for i in 0..n {
            let r0 = program.initial_re[i];
            let i0 = program.initial_im[i];
            let f_base = i * fast_cap;
            let s_base = i * slow_cap;
            fast_re[f_base..f_base + fast_cap].fill(r0);
            fast_im[f_base..f_base + fast_cap].fill(i0);
            slow_re[s_base..s_base + slow_cap].fill(r0);
            slow_im[s_base..s_base + slow_cap].fill(i0);
        }

        let re = program.initial_re.clone();
        let im = program.initial_im.clone();
        let sqrt_mu: Vec<f64> = program.mu.iter().map(|&m| libm::sqrt(m)).collect();
        let effective_mu = program.mu.clone();
        let effective_omega = program.omega_rad_s.clone();
        let rng = Pcg64Mcg::from_seed(program.seed);

        Ok(Self {
            program,
            n,
            dt_s,
            sqrt_dt: libm::sqrt(dt_s),
            slow_decimation,
            step_index: 0,
            re,
            im,
            sqrt_mu,
            fast_cap,
            fast_head: 0,
            fast_re,
            fast_im,
            slow_cap,
            slow_head: 0,
            slow_re,
            slow_im,
            row_offsets,
            edges,
            k1_re: vec![0.0; n],
            k1_im: vec![0.0; n],
            k2_re: vec![0.0; n],
            k2_im: vec![0.0; n],
            pred_re: vec![0.0; n],
            pred_im: vec![0.0; n],
            noise_re: vec![0.0; n],
            noise_im: vec![0.0; n],
            effective_mu,
            effective_omega,
            omega1: vec![0.0; n],
            radius_clamp_counts: vec![0; n],
            nonfinite_reset_counts: vec![0; n],
            rng,
        })
    }

    /// Deserialise a JSON [`CompiledKuramotoProgramV2`] string and construct the runtime.
    pub fn from_json(json_str: &str) -> Result<Self, String> {
        let program: CompiledKuramotoProgramV2 =
            serde_json::from_str(json_str).map_err(|e| format!("invalid v2 program JSON: {e}"))?;
        Self::new(program)
    }

    /// Borrow the validated [`CompiledKuramotoProgramV2`].
    pub fn program(&self) -> &CompiledKuramotoProgramV2 {
        &self.program
    }

    /// Number of coupled oscillators $N$.
    pub fn node_count(&self) -> usize {
        self.n
    }

    /// Fast delay ring sample capacity per node.
    pub fn fast_ring_capacity(&self) -> usize {
        self.fast_cap
    }

    /// Slow decimated delay ring sample capacity per node.
    pub fn slow_ring_capacity(&self) -> usize {
        self.slow_cap
    }

    /// Reset state, delay rings, and deterministic PRNG back to `step_index = 0`.
    pub fn reset(&mut self) {
        self.step_index = 0;
        self.fast_head = 0;
        self.slow_head = 0;
        self.re.copy_from_slice(&self.program.initial_re);
        self.im.copy_from_slice(&self.program.initial_im);
        self.effective_mu.copy_from_slice(&self.program.mu);
        self.effective_omega
            .copy_from_slice(&self.program.omega_rad_s);
        self.radius_clamp_counts.fill(0);
        self.nonfinite_reset_counts.fill(0);
        for i in 0..self.n {
            let r0 = self.program.initial_re[i];
            let i0 = self.program.initial_im[i];
            let fb = i * self.fast_cap;
            let sb = i * self.slow_cap;
            self.fast_re[fb..fb + self.fast_cap].fill(r0);
            self.fast_im[fb..fb + self.fast_cap].fill(i0);
            self.slow_re[sb..sb + self.slow_cap].fill(r0);
            self.slow_im[sb..sb + self.slow_cap].fill(i0);
        }
        self.rng = Pcg64Mcg::from_seed(self.program.seed);
    }

    /// Look up the linearly interpolated complex state $z_{\text{node}}(t - \tau)$ from either ring.
    pub fn delayed_state(
        &self,
        node: usize,
        delay_s: f64,
        ring: DelayRingKind,
    ) -> Result<(f64, f64), String> {
        if node >= self.n {
            return Err(format!("node index {node} out of range 0..{}", self.n));
        }
        if !delay_s.is_finite() || delay_s < 0.0 {
            return Err("delay_s must be finite and non-negative".to_string());
        }
        match ring {
            DelayRingKind::Fast => {
                let steps = delay_s / self.dt_s;
                if steps + 1.0 >= (self.fast_cap as f64) {
                    return Err(format!(
                        "fast delay {delay_s} s exceeds allocated fast ring capacity"
                    ));
                }
                Ok(self.sample_fast(node, steps))
            }
            DelayRingKind::Slow => {
                let slow_dt = self.dt_s * (self.slow_decimation as f64);
                let sub_phase = (self.step_index % (self.slow_decimation as u64)) as f64
                    / (self.slow_decimation as f64);
                let steps_behind_head = delay_s / slow_dt - sub_phase;
                if steps_behind_head + 1.0 >= (self.slow_cap as f64) {
                    return Err(format!(
                        "slow delay {delay_s} s exceeds allocated slow ring capacity"
                    ));
                }
                Ok(self.sample_slow_with_current(
                    node,
                    steps_behind_head,
                    sub_phase,
                    &self.re,
                    &self.im,
                ))
            }
        }
    }

    #[inline]
    fn sample_fast(&self, node: usize, delay_steps: f64) -> (f64, f64) {
        let cap = self.fast_cap;
        let base = node * cap;
        let max_d = (cap - 2) as f64;
        let d = delay_steps.clamp(0.0, max_d);
        let d0 = libm::floor(d) as usize;
        let frac = d - (d0 as f64);
        let idx0 = (self.fast_head + cap - (d0 % cap)) % cap;
        if frac <= 1.0e-15 {
            return (self.fast_re[base + idx0], self.fast_im[base + idx0]);
        }
        let idx1 = (idx0 + cap - 1) % cap;
        let r0 = self.fast_re[base + idx0];
        let i0 = self.fast_im[base + idx0];
        let r1 = self.fast_re[base + idx1];
        let i1 = self.fast_im[base + idx1];
        (r0 + frac * (r1 - r0), i0 + frac * (i1 - i0))
    }

    #[inline]
    fn sample_slow_with_current(
        &self,
        node: usize,
        steps_behind_head: f64,
        sub_phase: f64,
        cur_re: &[f64],
        cur_im: &[f64],
    ) -> (f64, f64) {
        let cap = self.slow_cap;
        let base = node * cap;
        if steps_behind_head <= 0.0 {
            // Between the latest decimated slow tick (slow_head, at 0) and cur (at sub_phase > 0):
            // target time relative to slow_head is (-steps_behind_head) = sub_phase - delay_ticks.
            if sub_phase <= 1.0e-15 {
                return (cur_re[node], cur_im[node]);
            }
            let alpha = (-steps_behind_head / sub_phase).clamp(0.0, 1.0);
            let h_re = self.slow_re[base + self.slow_head];
            let h_im = self.slow_im[base + self.slow_head];
            return (
                h_re + alpha * (cur_re[node] - h_re),
                h_im + alpha * (cur_im[node] - h_im),
            );
        }
        let max_d = (cap - 2) as f64;
        let d = steps_behind_head.clamp(0.0, max_d);
        let d0 = libm::floor(d) as usize;
        let frac = d - (d0 as f64);
        let idx0 = (self.slow_head + cap - (d0 % cap)) % cap;
        if frac <= 1.0e-15 {
            return (self.slow_re[base + idx0], self.slow_im[base + idx0]);
        }
        let idx1 = (idx0 + cap - 1) % cap;
        let r0 = self.slow_re[base + idx0];
        let i0 = self.slow_im[base + idx0];
        let r1 = self.slow_re[base + idx1];
        let i1 = self.slow_im[base + idx1];
        (r0 + frac * (r1 - r0), i0 + frac * (i1 - i0))
    }

    #[inline]
    fn sample_edge_source(
        &self,
        edge: &PackedEdge,
        cur_re: &[f64],
        cur_im: &[f64],
        step_offset: f64,
    ) -> (f64, f64) {
        match edge.delay_ring {
            DelayRingKind::Fast => {
                let d = edge.delay_steps_f64 - step_offset;
                if d <= 0.0 {
                    (cur_re[edge.source], cur_im[edge.source])
                } else {
                    self.sample_fast(edge.source, d)
                }
            }
            DelayRingKind::Slow => {
                let dec = self.slow_decimation as f64;
                let sub_phase =
                    ((self.step_index % (self.slow_decimation as u64)) as f64 + step_offset) / dec;
                let steps_behind_head = edge.delay_steps_f64 - sub_phase;
                self.sample_slow_with_current(
                    edge.source,
                    steps_behind_head,
                    sub_phase,
                    cur_re,
                    cur_im,
                )
            }
        }
    }

    /// Evaluate Stuart-Landau non-rotational drift $(\dot{x}_i, \dot{y}_i)$ for all nodes
    /// with zero heap allocations.
    fn evaluate_drift(
        &self,
        cur_re: &[f64],
        cur_im: &[f64],
        step_offset: f64,
        out: &mut DriftOut<'_>,
    ) {
        for i in 0..self.n {
            let zi_re = cur_re[i];
            let zi_im = cur_im[i];
            let mut mu_eff = self.program.mu[i];
            let mut omega_eff = self.program.omega_rad_s[i];
            let mut cpl_re = 0.0;
            let mut cpl_im = 0.0;

            let start = self.row_offsets[i];
            let end = self.row_offsets[i + 1];
            for edge in &self.edges[start..end] {
                let (zj_re, zj_im) = self.sample_edge_source(edge, cur_re, cur_im, step_offset);
                match edge.mode {
                    CouplingModeV2::PhaseHarmonic => {
                        let (p_re, p_im) = if edge.n_order == 1 {
                            (zj_re, zj_im)
                        } else {
                            let rj_scale = libm::hypot(zj_re, zj_im).max(self.sqrt_mu[edge.source]);
                            let (ur, ui) =
                                complex_pow_u8(zj_re / rj_scale, zj_im / rj_scale, edge.n_order);
                            (ur * rj_scale, ui * rj_scale)
                        };
                        let (q_re, q_im) = if edge.m_order == 1 {
                            (1.0, 0.0)
                        } else {
                            let ri_scale = libm::hypot(zi_re, zi_im).max(self.sqrt_mu[i]);
                            complex_pow_u8(zi_re / ri_scale, -zi_im / ri_scale, edge.m_order - 1)
                        };
                        let prod_re = p_re * q_re - p_im * q_im;
                        let prod_im = p_re * q_im + p_im * q_re;
                        // Multiply by K_e * exp(-i * alpha_e) = K_e * (cos a - i sin a).
                        let rot_re = prod_re * edge.cos_alpha + prod_im * edge.sin_alpha;
                        let rot_im = prod_im * edge.cos_alpha - prod_re * edge.sin_alpha;
                        cpl_re += edge.coupling * rot_re;
                        cpl_im += edge.coupling * rot_im;
                    }
                    CouplingModeV2::RsaPhaseToFrequency => {
                        let rj = libm::hypot(zj_re, zj_im);
                        if rj > PHASE_EPS {
                            let theta_j = libm::atan2(zj_im, zj_re);
                            omega_eff += edge.coupling * libm::cos(theta_j - edge.frustration_rad);
                        }
                    }
                    CouplingModeV2::PacPhaseToAmplitude => {
                        let rj = libm::hypot(zj_re, zj_im);
                        if rj > PHASE_EPS {
                            let theta_j = libm::atan2(zj_im, zj_re);
                            mu_eff += edge.coupling * libm::cos(theta_j - edge.frustration_rad);
                        }
                    }
                }
            }

            mu_eff = mu_eff.clamp(MIN_MU_V2, MAX_MU_V2);
            omega_eff = omega_eff.clamp(-MAX_OMEGA_RAD_S_V2, MAX_OMEGA_RAD_S_V2);
            out.mu[i] = mu_eff;
            out.omega[i] = omega_eff;

            let r_sq = zi_re * zi_re + zi_im * zi_im;
            let radial = mu_eff - r_sq;
            // Non-rotational drift g(z) = (mu_eff - |z|^2) z + C(z); exact rotation
            // exp(i * omega_eff * dt) is applied by Lawson integrating-factor RK2 in step().
            out.re[i] = radial * zi_re + cpl_re;
            out.im[i] = radial * zi_im + cpl_im;
        }
    }

    /// Advance the complex Stuart-Landau system by one Lawson integrating-factor stochastic Heun
    /// step (Lawson 1967; zero heap allocations).
    pub fn step(&mut self) {
        let dt = self.dt_s;
        let sqrt_dt = self.sqrt_dt;

        for i in 0..self.n {
            let sig = self.program.noise_sigma[i];
            if sig > 0.0 {
                let (g1, g2) = self.rng.next_normal_pair();
                self.noise_re[i] = sig * sqrt_dt * g1;
                self.noise_im[i] = sig * sqrt_dt * g2;
            } else {
                self.noise_re[i] = 0.0;
                self.noise_im[i] = 0.0;
            }
        }

        // Predictor drift g1 and effective omega1 at t.
        let mut k1_re = core::mem::take(&mut self.k1_re);
        let mut k1_im = core::mem::take(&mut self.k1_im);
        let mut eff_mu = core::mem::take(&mut self.effective_mu);
        let mut omega1 = core::mem::take(&mut self.omega1);
        {
            let mut out1 = DriftOut {
                re: &mut k1_re,
                im: &mut k1_im,
                mu: &mut eff_mu,
                omega: &mut omega1,
            };
            self.evaluate_drift(&self.re, &self.im, 0.0, &mut out1);
        }

        let mut pred_re = core::mem::take(&mut self.pred_re);
        let mut pred_im = core::mem::take(&mut self.pred_im);
        for i in 0..self.n {
            let (s1, c1) = libm::sincos(omega1[i] * dt);
            let u_re = self.re[i] + dt * k1_re[i];
            let u_im = self.im[i] + dt * k1_im[i];
            let pr = c1 * u_re - s1 * u_im + self.noise_re[i];
            let pi = s1 * u_re + c1 * u_im + self.noise_im[i];
            let r = libm::hypot(pr, pi);
            if !r.is_finite() {
                pred_re[i] = libm::sqrt(self.program.mu[i]);
                pred_im[i] = 0.0;
                self.nonfinite_reset_counts[i] = self.nonfinite_reset_counts[i].saturating_add(1);
            } else if r > MAX_STATE_RADIUS {
                let scale = MAX_STATE_RADIUS / r;
                pred_re[i] = pr * scale;
                pred_im[i] = pi * scale;
                self.radius_clamp_counts[i] = self.radius_clamp_counts[i].saturating_add(1);
            } else {
                pred_re[i] = pr;
                pred_im[i] = pi;
            }
        }

        // Corrector drift g2 and effective omega2 at t + dt.
        let mut k2_re = core::mem::take(&mut self.k2_re);
        let mut k2_im = core::mem::take(&mut self.k2_im);
        let mut eff_omega = core::mem::take(&mut self.effective_omega);
        {
            let mut out2 = DriftOut {
                re: &mut k2_re,
                im: &mut k2_im,
                mu: &mut eff_mu,
                omega: &mut eff_omega,
            };
            self.evaluate_drift(&pred_re, &pred_im, 1.0, &mut out2);
        }

        let half_dt = 0.5 * dt;
        for i in 0..self.n {
            let (s, c) = libm::sincos(half_dt * (omega1[i] + eff_omega[i]));
            let base_re = self.re[i] + half_dt * k1_re[i];
            let base_im = self.im[i] + half_dt * k1_im[i];
            let nr = c * base_re - s * base_im + half_dt * k2_re[i] + self.noise_re[i];
            let ni = s * base_re + c * base_im + half_dt * k2_im[i] + self.noise_im[i];
            let r = libm::hypot(nr, ni);
            if !r.is_finite() {
                let fallback_r = libm::sqrt(self.program.mu[i]);
                self.re[i] = fallback_r;
                self.im[i] = 0.0;
                self.nonfinite_reset_counts[i] = self.nonfinite_reset_counts[i].saturating_add(1);
            } else if r > MAX_STATE_RADIUS {
                let scale = MAX_STATE_RADIUS / r;
                self.re[i] = nr * scale;
                self.im[i] = ni * scale;
                self.radius_clamp_counts[i] = self.radius_clamp_counts[i].saturating_add(1);
            } else {
                self.re[i] = nr;
                self.im[i] = ni;
            }
        }

        self.k1_re = k1_re;
        self.k1_im = k1_im;
        self.k2_re = k2_re;
        self.k2_im = k2_im;
        self.pred_re = pred_re;
        self.pred_im = pred_im;
        self.effective_mu = eff_mu;
        self.effective_omega = eff_omega;
        self.omega1 = omega1;

        self.step_index += 1;
        self.fast_head = (self.fast_head + 1) % self.fast_cap;
        for i in 0..self.n {
            let idx = i * self.fast_cap + self.fast_head;
            self.fast_re[idx] = self.re[i];
            self.fast_im[idx] = self.im[i];
        }
        if self.step_index.is_multiple_of(self.slow_decimation as u64) {
            self.slow_head = (self.slow_head + 1) % self.slow_cap;
            for i in 0..self.n {
                let idx = i * self.slow_cap + self.slow_head;
                self.slow_re[idx] = self.re[i];
                self.slow_im[idx] = self.im[i];
            }
        }
    }

    /// Advance by `steps` integration steps and return the resulting [`CompiledKuramotoV2Snapshot`].
    pub fn step_n(&mut self, steps: usize) -> CompiledKuramotoV2Snapshot {
        for _ in 0..steps {
            self.step();
        }
        self.snapshot()
    }

    /// Capture the current state and global/target phase coherence statistics.
    pub fn snapshot(&self) -> CompiledKuramotoV2Snapshot {
        let mut amplitudes = Vec::with_capacity(self.n);
        let mut phases = Vec::with_capacity(self.n);
        let mut sum_c = 0.0;
        let mut sum_s = 0.0;
        for i in 0..self.n {
            let r = libm::hypot(self.re[i], self.im[i]);
            let phi = if r > PHASE_EPS {
                wrap_tau(libm::atan2(self.im[i], self.re[i]))
            } else {
                0.0
            };
            amplitudes.push(r);
            phases.push(phi);
            let (s, c) = libm::sincos(phi);
            sum_c += c;
            sum_s += s;
        }
        let inv_n = 1.0 / (self.n as f64);
        let order_parameter_r = libm::hypot(sum_c * inv_n, sum_s * inv_n).clamp(0.0, 1.0);
        let mean_phase_psi = if order_parameter_r > PHASE_EPS {
            wrap_tau(libm::atan2(sum_s, sum_c))
        } else {
            0.0
        };
        let target_order_parameter_r = if self.program.target_indices.is_empty() {
            order_parameter_r
        } else {
            let mut tc = 0.0;
            let mut ts = 0.0;
            for &idx in &self.program.target_indices {
                let (s, c) = libm::sincos(phases[idx]);
                tc += c;
                ts += s;
            }
            let inv_t = 1.0 / (self.program.target_indices.len() as f64);
            libm::hypot(tc * inv_t, ts * inv_t).clamp(0.0, 1.0)
        };
        CompiledKuramotoV2Snapshot {
            model_name: COMPILED_KURAMOTO_V2_MODEL_NAME.to_string(),
            model_version: COMPILED_KURAMOTO_V2_MODEL_VERSION.to_string(),
            step_index: self.step_index,
            time_s: (self.step_index as f64) * self.dt_s,
            re: self.re.clone(),
            im: self.im.clone(),
            amplitudes,
            phases,
            order_parameter_r,
            mean_phase_psi,
            target_order_parameter_r,
            effective_mu: self.effective_mu.clone(),
            effective_omega_rad_s: self.effective_omega.clone(),
            radius_clamp_counts: self.radius_clamp_counts.clone(),
            nonfinite_reset_counts: self.nonfinite_reset_counts.clone(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn circular_diff(a: f64, b: f64) -> f64 {
        let mut d = (a - b) % TAU;
        if d > core::f64::consts::PI {
            d -= TAU;
        } else if d < -core::f64::consts::PI {
            d += TAU;
        }
        d
    }

    #[test]
    fn stuart_landau_converges_to_exact_limit_cycle_radius_sqrt_mu() {
        let program = CompiledKuramotoProgramV2 {
            schema: COMPILED_KURAMOTO_SCHEMA_V2.to_string(),
            model_version: COMPILED_KURAMOTO_V2_MODEL_VERSION.to_string(),
            dt_s: 0.001,
            slow_decimation: DEFAULT_SLOW_DECIMATION,
            seed: 7,
            node_ids: vec!["n0".into(), "n1".into(), "n2".into()],
            node_roles: vec![None, None, None],
            omega_rad_s: vec![TAU * 1.0, TAU * 6.0, TAU * 10.0],
            mu: vec![0.25, 1.0, 2.25],
            noise_sigma: vec![0.0, 0.0, 0.0],
            initial_re: vec![0.1, 0.2, 3.0],
            initial_im: vec![0.0, 0.1, 0.0],
            edges: vec![],
            target_indices: vec![0, 1, 2],
            prior_sha256: None,
            program_sha256: None,
        };
        program.validate().unwrap();
        let mut engine = CompiledKuramotoV2::new(program).unwrap();
        let snap20 = engine.step_n(20_000);
        // Verify exact analytical Bernoulli transient r(t) = sqrt(mu / (1 + (mu/r0^2 - 1) e^{-2 mu t})) at t = 20 s.
        let r0s = [0.1_f64, libm::hypot(0.2, 0.1), 3.0];
        let mus = [0.25_f64, 1.0, 2.25];
        for i in 0..3 {
            let mu = mus[i];
            let r0 = r0s[i];
            let exact_20 =
                libm::sqrt(mu / (1.0 + (mu / (r0 * r0) - 1.0) * libm::exp(-2.0 * mu * 20.0)));
            assert!(
                (snap20.amplitudes[i] - exact_20).abs() < 2.0e-5,
                "node {i} at 20 s: amp={} exact_20={exact_20}",
                snap20.amplitudes[i]
            );
        }
        // Advance another 15 s (total t = 35 s): all three converge within 1e-5 of sqrt(mu).
        let snap35 = engine.step_n(15_000);
        for (i, &mu) in mus.iter().enumerate() {
            let expected = libm::sqrt(mu);
            assert!(
                (snap35.amplitudes[i] - expected).abs() < 1.0e-4,
                "node {i} at 35 s: amp={} expected={expected}",
                snap35.amplitudes[i]
            );
        }
    }

    #[test]
    fn two_to_one_arnold_tongue_harmonic_phase_lock() {
        // Source at 6.0 Hz drives detuned target at 12.15 Hz with 2:1 harmonic coupling.
        let mut program = CompiledKuramotoProgramV2::minimal_two_node(6.0, 12.15, 2, 1, 2.5);
        program.initial_re = vec![1.0, -1.0];
        program.initial_im = vec![0.0, 0.0];
        let mut engine = CompiledKuramotoV2::new(program).unwrap();
        engine.step_n(4_000);

        let mut c_sum = 0.0;
        let mut s_sum = 0.0;
        let sample_n = 1_000;
        for _ in 0..sample_n {
            engine.step();
            let snap = engine.snapshot();
            let rel = circular_diff(2.0 * snap.phases[0], snap.phases[1]);
            let (s, c) = libm::sincos(rel);
            c_sum += c;
            s_sum += s;
        }
        let plv_2_1 = libm::hypot(c_sum / sample_n as f64, s_sum / sample_n as f64);
        assert!(
            plv_2_1 > 0.99,
            "expected tight 2:1 Arnold-tongue phase lock, got PLV={plv_2_1}"
        );
    }

    #[test]
    fn rsa_phase_to_frequency_modulates_cardiac_rate_at_respiratory_rhythm() {
        let program = CompiledKuramotoProgramV2 {
            schema: COMPILED_KURAMOTO_SCHEMA_V2.to_string(),
            model_version: COMPILED_KURAMOTO_V2_MODEL_VERSION.to_string(),
            dt_s: 0.005,
            slow_decimation: 10,
            seed: 11,
            node_ids: vec!["respiratory_pacer".into(), "cardiac_sa_pacemaker".into()],
            node_roles: vec![
                Some(OscillatorRoleV2::Respiratory),
                Some(OscillatorRoleV2::Cardiac),
            ],
            omega_rad_s: vec![TAU * 0.1, TAU * 1.0],
            mu: vec![1.0, 1.0],
            noise_sigma: vec![0.0, 0.0],
            initial_re: vec![1.0, 1.0],
            initial_im: vec![0.0, 0.0],
            edges: vec![CompiledEdgeV2 {
                source: 0,
                target: 1,
                coupling: TAU * 0.12, // +/- 0.12 Hz RSA swing
                delay_s: 0.0,
                frustration_rad: 0.0,
                mode: CouplingModeV2::RsaPhaseToFrequency,
                n_order: 1,
                m_order: 1,
                delay_ring: DelayRingKind::Slow,
            }],
            target_indices: vec![0, 1],
            prior_sha256: None,
            program_sha256: None,
        };
        let mut engine = CompiledKuramotoV2::new(program).unwrap();
        let mut min_w = f64::INFINITY;
        let mut max_w = f64::NEG_INFINITY;
        // Run one full 10-second respiratory cycle (2000 steps at 5 ms).
        for _ in 0..2_000 {
            engine.step();
            let w = engine.snapshot().effective_omega_rad_s[1];
            min_w = min_w.min(w);
            max_w = max_w.max(w);
        }
        let expected_span = 2.0 * TAU * 0.12;
        assert!(
            ((max_w - min_w) - expected_span).abs() < 1.0e-2,
            "RSA omega span={} expected={expected_span}",
            max_w - min_w
        );
    }

    #[test]
    fn pac_phase_to_amplitude_modulates_fast_oscillator_envelope() {
        let program = CompiledKuramotoProgramV2 {
            schema: COMPILED_KURAMOTO_SCHEMA_V2.to_string(),
            model_version: COMPILED_KURAMOTO_V2_MODEL_VERSION.to_string(),
            dt_s: 0.001,
            slow_decimation: DEFAULT_SLOW_DECIMATION,
            seed: 13,
            node_ids: vec!["hippocampal_theta".into(), "auditory_belt_assoc".into()],
            node_roles: vec![Some(OscillatorRoleV2::Theta), Some(OscillatorRoleV2::Gamma)],
            omega_rad_s: vec![TAU * 6.0, TAU * 40.0],
            mu: vec![1.0, 1.0],
            noise_sigma: vec![0.0, 0.0],
            initial_re: vec![1.0, 1.0],
            initial_im: vec![0.0, 0.0],
            edges: vec![CompiledEdgeV2 {
                source: 0,
                target: 1,
                coupling: 0.6, // mu_eff oscillates in [0.4, 1.6]
                delay_s: 0.0,
                frustration_rad: 0.0,
                mode: CouplingModeV2::PacPhaseToAmplitude,
                n_order: 1,
                m_order: 1,
                delay_ring: DelayRingKind::Fast,
            }],
            target_indices: vec![0, 1],
            prior_sha256: None,
            program_sha256: None,
        };
        let mut engine = CompiledKuramotoV2::new(program).unwrap();
        engine.step_n(500);
        let mut amp_min = f64::INFINITY;
        let mut amp_max = f64::NEG_INFINITY;
        for _ in 0..500 {
            engine.step();
            let a = engine.snapshot().amplitudes[1];
            amp_min = amp_min.min(a);
            amp_max = amp_max.max(a);
        }
        assert!(
            amp_max - amp_min > 0.02,
            "expected PAC amplitude modulation, got [{amp_min}, {amp_max}]"
        );
    }

    #[test]
    fn gastric_0_05hz_and_20s_slow_delay_ring_fidelity() {
        // 0.05 Hz gastric slow wave has exact period 20.0 s.
        // Using dt = 0.01 s and slow_decimation = 5 (50 ms slow ring), a 20.0 s delay
        // requires 400 slow slots (< 512) and replays z(t - 20.0 s) accurately.
        let program = CompiledKuramotoProgramV2 {
            schema: COMPILED_KURAMOTO_SCHEMA_V2.to_string(),
            model_version: COMPILED_KURAMOTO_V2_MODEL_VERSION.to_string(),
            dt_s: 0.01,
            slow_decimation: 5, // 50 ms slow ring cadence
            seed: 19,
            node_ids: vec!["gastric_icc".into(), "insula_salience".into()],
            node_roles: vec![Some(OscillatorRoleV2::Gastric), None],
            omega_rad_s: vec![TAU * 0.05, TAU * 0.05],
            mu: vec![1.0, 1.0],
            noise_sigma: vec![0.0, 0.0],
            initial_re: vec![1.0, 0.0],
            initial_im: vec![0.0, 1.0],
            edges: vec![CompiledEdgeV2 {
                source: 0,
                target: 1,
                coupling: 0.3,
                delay_s: 20.0,
                frustration_rad: 0.0,
                mode: CouplingModeV2::PhaseHarmonic,
                n_order: 1,
                m_order: 1,
                delay_ring: DelayRingKind::Slow,
            }],
            target_indices: vec![0, 1],
            prior_sha256: None,
            program_sha256: None,
        };
        let mut engine = CompiledKuramotoV2::new(program).unwrap();
        assert!(engine.slow_ring_capacity() >= 402);

        // Record true trajectory of uncoupled node 0 over 25 seconds (2500 steps).
        let mut history: Vec<(f64, f64)> = Vec::with_capacity(2_501);
        history.push((engine.re[0], engine.im[0]));
        for _ in 0..2_500 {
            engine.step();
            history.push((engine.re[0], engine.im[0]));
        }
        // At t = 25.0 s (step 2500), delayed_state(0, 20.0, Slow) must match t = 5.0 s (step 500)
        // AND equal ~t = 25.0 s since 20.0 s is one full period of 0.05 Hz.
        let (dr, di) = engine.delayed_state(0, 20.0, DelayRingKind::Slow).unwrap();
        let (tr, ti) = history[500];
        let err = libm::hypot(dr - tr, di - ti);
        assert!(
            err < 1.0e-3,
            "20 s slow-ring delay error={err} (got=({dr},{di}), expected=({tr},{ti}))"
        );
        // Check a fractional half-period delay of 10.0 s matches t = 15.0 s (step 1500, opposite phase).
        let (dr10, di10) = engine.delayed_state(0, 10.0, DelayRingKind::Slow).unwrap();
        let (tr10, ti10) = history[1500];
        let err10 = libm::hypot(dr10 - tr10, di10 - ti10);
        assert!(err10 < 1.0e-3, "10 s slow-ring delay error={err10}");
        assert!(
            dr * dr10 + di * di10 < -0.99,
            "20 s and 10 s delays on 0.05 Hz must be opposite in phase"
        );
    }

    #[test]
    fn validation_refuses_invalid_delays_orders_and_duplicate_roles() {
        let mut p = CompiledKuramotoProgramV2::minimal_two_node(6.0, 12.0, 2, 1, 1.0);
        // Fast ring cannot accept > 1.0 s delay.
        p.edges[0].delay_s = 2.5;
        p.edges[0].delay_ring = DelayRingKind::Fast;
        assert!(p.validate().is_err());

        // Slow ring cannot accept > 20.0 s delay.
        p.edges[0].delay_ring = DelayRingKind::Slow;
        p.edges[0].delay_s = 25.0;
        assert!(p.validate().is_err());

        // Order 0 or > 8 refused.
        p.edges[0].delay_s = 0.0;
        p.edges[0].n_order = 0;
        assert!(p.validate().is_err());
        p.edges[0].n_order = 9;
        assert!(p.validate().is_err());

        // Duplicate semantic role refused.
        p.edges[0].n_order = 1;
        p.node_roles = vec![
            Some(OscillatorRoleV2::Gastric),
            Some(OscillatorRoleV2::Gastric),
        ];
        assert!(p.validate().is_err());
    }

    #[test]
    fn stochastic_seed_determinism_and_reset_bit_identity() {
        let mut p = CompiledKuramotoProgramV2::minimal_two_node(6.0, 10.0, 1, 1, 1.2);
        p.noise_sigma = vec![0.4, 0.4];
        p.edges[0].delay_s = 0.015;
        let mut a = CompiledKuramotoV2::new(p.clone()).unwrap();
        let mut b = CompiledKuramotoV2::new(p).unwrap();
        let sa = a.step_n(300);
        let sb = b.step_n(300);
        assert_eq!(sa.re[0].to_bits(), sb.re[0].to_bits());
        assert_eq!(sa.im[1].to_bits(), sb.im[1].to_bits());
        a.reset();
        let sa2 = a.step_n(300);
        assert_eq!(sa.re[0].to_bits(), sa2.re[0].to_bits());
        assert_eq!(sa.im[1].to_bits(), sa2.im[1].to_bits());
    }

    #[test]
    fn lawson_heun_is_second_order_with_active_rsa_modulation() {
        // Exact analytical solution on the unit circle (|z_0| = |z_1| = 1, no harmonic coupling):
        // theta_0(t) = w0 * t, d(theta_1)/dt = w1 + K * cos(w0 * t)
        // => theta_1(T) = w1 * T + (K / w0) * sin(w0 * T).
        // Under trapezoidal Lawson rotation exp(i * 0.5 * dt * (w1_t + w1_{t+dt})), error scales
        // as O(dt^2) (~4x per halving). Replacing the corrector with dt * omega1 degrades to O(dt).
        let f0 = 0.25_f64;
        let f1 = 1.0_f64;
        let w0 = TAU * f0;
        let w1 = TAU * f1;
        let k_rsa = TAU * 0.4;
        let total_t = 1.0_f64;
        let exact_theta1 = w1 * total_t + (k_rsa / w0) * libm::sin(w0 * total_t);
        let (exact_s, exact_c) = libm::sincos(exact_theta1);

        let mut errs = Vec::new();
        for &(dt_s, steps) in &[(0.02_f64, 50_usize), (0.01, 100), (0.005, 200)] {
            let program = CompiledKuramotoProgramV2 {
                schema: COMPILED_KURAMOTO_SCHEMA_V2.to_string(),
                model_version: COMPILED_KURAMOTO_V2_MODEL_VERSION.to_string(),
                dt_s,
                slow_decimation: 1,
                seed: 31,
                node_ids: vec!["resp".into(), "card".into()],
                node_roles: vec![
                    Some(OscillatorRoleV2::Respiratory),
                    Some(OscillatorRoleV2::Cardiac),
                ],
                omega_rad_s: vec![w0, w1],
                mu: vec![1.0, 1.0],
                noise_sigma: vec![0.0, 0.0],
                initial_re: vec![1.0, 1.0],
                initial_im: vec![0.0, 0.0],
                edges: vec![CompiledEdgeV2 {
                    source: 0,
                    target: 1,
                    coupling: k_rsa,
                    delay_s: 0.0,
                    frustration_rad: 0.0,
                    mode: CouplingModeV2::RsaPhaseToFrequency,
                    n_order: 1,
                    m_order: 1,
                    delay_ring: DelayRingKind::Fast,
                }],
                target_indices: vec![0, 1],
                prior_sha256: None,
                program_sha256: None,
            };
            let mut engine = CompiledKuramotoV2::new(program).unwrap();
            let snap = engine.step_n(steps);
            let err = libm::hypot(snap.re[1] - exact_c, snap.im[1] - exact_s);
            errs.push(err);
        }
        let ratio_a = errs[0] / errs[1];
        let ratio_b = errs[1] / errs[2];
        assert!(
            ratio_a > 3.8 && ratio_b > 3.8,
            "expected O(dt^2) convergence (~4x per halving) under active RSA, got errs={errs:?} ratios=({ratio_a}, {ratio_b})"
        );
        assert!(
            errs[2] < 1.0e-4,
            "expected tight 2nd-order error at dt=5 ms, got {}",
            errs[2]
        );
    }

    #[test]
    fn slow_ring_delayed_coupling_tracks_substep_phase_offset() {
        // 0.5 Hz uncoupled source with 50 ms slow ring (phase step = pi/20 <= MAX_SLOW_RING_PHASE_STEP_RAD;
        // max chord error ~3.1e-3). Delay = 0.525 s (10.5 slow ticks) exercises sub-step interpolation
        // on every fast step between slow ticks.
        let w0 = TAU * 0.5;
        let w1 = TAU * 1.0;
        let k_rsa = 2.0_f64;
        let delay_s = 0.525_f64;
        let program = CompiledKuramotoProgramV2 {
            schema: COMPILED_KURAMOTO_SCHEMA_V2.to_string(),
            model_version: COMPILED_KURAMOTO_V2_MODEL_VERSION.to_string(),
            dt_s: 0.001,
            slow_decimation: 50,
            seed: 37,
            node_ids: vec!["slow_src".into(), "dst".into()],
            node_roles: vec![None, None],
            omega_rad_s: vec![w0, w1],
            mu: vec![1.0, 1.0],
            noise_sigma: vec![0.0, 0.0],
            initial_re: vec![1.0, 1.0],
            initial_im: vec![0.0, 0.0],
            edges: vec![CompiledEdgeV2 {
                source: 0,
                target: 1,
                coupling: k_rsa,
                delay_s,
                frustration_rad: 0.0,
                mode: CouplingModeV2::RsaPhaseToFrequency,
                n_order: 1,
                m_order: 1,
                delay_ring: DelayRingKind::Slow,
            }],
            target_indices: vec![0, 1],
            prior_sha256: None,
            program_sha256: None,
        };
        let mut engine = CompiledKuramotoV2::new(program).unwrap();
        let mut max_substep_err = 0.0_f64;
        let mut checked = 0_usize;
        for step_idx in 1..=1_000_usize {
            engine.step();
            // After the 0.525 s delay buffer has filled, evaluate at non-zero sub-step offsets.
            let t_now = (step_idx as f64) * 0.001;
            if t_now >= 0.60 && (step_idx % 50) != 0 {
                // Corrector evaluates drift at t_now (= (step_idx) * dt), sampling source at t_now - delay_s.
                let expected_w1 = w1 + k_rsa * libm::cos(w0 * (t_now - delay_s));
                let got_w1 = engine.snapshot().effective_omega_rad_s[1];
                max_substep_err = max_substep_err.max((got_w1 - expected_w1).abs());
                checked += 1;
            }
        }
        assert!(checked > 300);
        assert!(
            max_substep_err < 1.5e-2,
            "slow-ring sub-step coupling error {max_substep_err} exceeds fidelity tolerance"
        );
    }

    #[test]
    fn one_to_two_harmonic_lock_with_m_ge_2_pins_phase_relation_with_frustration() {
        // n = 1, m = 2: coupling K z_0^1 conj(z_1)^1 exp(-i alpha) yields phase dynamics
        // d(theta_1)/dt = w1 + K r_0 sin(theta_0 - 2*theta_1 - alpha), locking
        // 2*theta_1 - theta_0 -> -alpha (i.e. theta_0 - 2*theta_1 -> alpha) at exact 2:1 ratio.
        let alpha = 0.5_f64;
        let mut program = CompiledKuramotoProgramV2::minimal_two_node(12.0, 6.0, 1, 2, 3.0);
        program.edges[0].frustration_rad = alpha;
        // Start well away from the fixed point so genuine locking must occur.
        program.initial_re = vec![1.0, 0.0];
        program.initial_im = vec![0.0, 1.0];
        let mut engine = CompiledKuramotoV2::new(program).unwrap();
        engine.step_n(4_000);

        let mut c_sum = 0.0;
        let mut s_sum = 0.0;
        let mut max_rel_err = 0.0_f64;
        let sample_n = 500_usize;
        for _ in 0..sample_n {
            engine.step();
            let snap = engine.snapshot();
            // Pin m*theta_target - n*theta_source -> -alpha.
            let rel = circular_diff(2.0 * snap.phases[1] - snap.phases[0], -alpha);
            max_rel_err = max_rel_err.max(rel.abs());
            let (s, c) = libm::sincos(rel);
            c_sum += c;
            s_sum += s;
        }
        let plv = libm::hypot(c_sum / sample_n as f64, s_sum / sample_n as f64);
        assert!(plv > 0.999, "expected tight 1:2 (m=2) lock, got PLV={plv}");
        assert!(
            max_rel_err < 0.02,
            "expected 2*theta_1 - theta_0 -> -alpha ({}), max residual={max_rel_err}",
            -alpha
        );
    }

    #[test]
    fn pac_effective_mu_is_clamped_at_both_bounds() {
        // Node 1 has baseline mu = 2.0 and PAC coupling K = 5.0 so unconstrained
        // mu + K cos(theta_0) sweeps [-3.0, +7.0], strictly crossing both MIN_MU_V2 and MAX_MU_V2.
        let program = CompiledKuramotoProgramV2 {
            schema: COMPILED_KURAMOTO_SCHEMA_V2.to_string(),
            model_version: COMPILED_KURAMOTO_V2_MODEL_VERSION.to_string(),
            dt_s: 0.001,
            slow_decimation: DEFAULT_SLOW_DECIMATION,
            seed: 41,
            node_ids: vec!["slow".into(), "fast".into()],
            node_roles: vec![None, None],
            omega_rad_s: vec![TAU * 1.0, TAU * 10.0],
            mu: vec![1.0, 2.0],
            noise_sigma: vec![0.0, 0.0],
            initial_re: vec![1.0, 1.0],
            initial_im: vec![0.0, 0.0],
            edges: vec![CompiledEdgeV2 {
                source: 0,
                target: 1,
                coupling: 5.0,
                delay_s: 0.0,
                frustration_rad: 0.0,
                mode: CouplingModeV2::PacPhaseToAmplitude,
                n_order: 1,
                m_order: 1,
                delay_ring: DelayRingKind::Fast,
            }],
            target_indices: vec![0, 1],
            prior_sha256: None,
            program_sha256: None,
        };
        let mut engine = CompiledKuramotoV2::new(program).unwrap();
        let mut min_mu = f64::INFINITY;
        let mut max_mu = f64::NEG_INFINITY;
        for _ in 0..1_000 {
            engine.step();
            let mu_val = engine.snapshot().effective_mu[1];
            assert!(
                (MIN_MU_V2..=MAX_MU_V2).contains(&mu_val),
                "effective_mu {mu_val} escaped [{MIN_MU_V2}, {MAX_MU_V2}]"
            );
            min_mu = min_mu.min(mu_val);
            max_mu = max_mu.max(mu_val);
        }
        assert_eq!(min_mu, MIN_MU_V2, "expected lower PAC clamp to engage");
        assert_eq!(max_mu, MAX_MU_V2, "expected upper PAC clamp to engage");
    }

    #[test]
    fn validation_refuses_aliased_slow_ring_sources_and_guard_riding_harmonic_forcing() {
        // 1. Direct fast source (2 Hz at 50 ms slow cadence -> 0.10 cycles/step > 0.05) refused.
        let mut p = CompiledKuramotoProgramV2::minimal_two_node(2.0, 1.0, 1, 1, 0.5);
        p.edges[0].delay_ring = DelayRingKind::Slow;
        p.edges[0].delay_s = 1.0;
        let err = p.validate().unwrap_err();
        assert!(
            err.contains("slow-ring source"),
            "expected slow-ring fidelity refusal, got: {err}"
        );

        // 2. Source at 0.9 Hz + incoming 0.25 Hz RSA headroom = 1.15 Hz (> 1.0 Hz at 50 ms) refused.
        let mut p_rsa = CompiledKuramotoProgramV2 {
            schema: COMPILED_KURAMOTO_SCHEMA_V2.to_string(),
            model_version: COMPILED_KURAMOTO_V2_MODEL_VERSION.to_string(),
            dt_s: 0.001,
            slow_decimation: 50,
            seed: 43,
            node_ids: vec!["mod".into(), "src".into(), "dst".into()],
            node_roles: vec![None, None, None],
            omega_rad_s: vec![TAU * 0.1, TAU * 0.9, TAU * 0.5],
            mu: vec![1.0, 1.0, 1.0],
            noise_sigma: vec![0.0, 0.0, 0.0],
            initial_re: vec![1.0, 1.0, 1.0],
            initial_im: vec![0.0, 0.0, 0.0],
            edges: vec![
                CompiledEdgeV2 {
                    source: 0,
                    target: 1,
                    coupling: TAU * 0.25,
                    delay_s: 0.0,
                    frustration_rad: 0.0,
                    mode: CouplingModeV2::RsaPhaseToFrequency,
                    n_order: 1,
                    m_order: 1,
                    delay_ring: DelayRingKind::Fast,
                },
                CompiledEdgeV2 {
                    source: 1,
                    target: 2,
                    coupling: 0.4,
                    delay_s: 2.0,
                    frustration_rad: 0.0,
                    mode: CouplingModeV2::PhaseHarmonic,
                    n_order: 1,
                    m_order: 1,
                    delay_ring: DelayRingKind::Slow,
                },
            ],
            target_indices: vec![0, 1, 2],
            prior_sha256: None,
            program_sha256: None,
        };
        assert!(p_rsa.validate().is_err());
        // Lowering slow_decimation to 25 (25 ms cadence -> 2.0 Hz bound) makes it admissible.
        p_rsa.slow_decimation = 25;
        assert!(p_rsa.validate().is_ok());

        // 3. Aggregate incoming harmonic gain above MAX_LIMIT_CYCLE_FORCING_V2 (2 * 40 = 80 > 60) refused.
        let mut p_force = CompiledKuramotoProgramV2::minimal_two_node(1.0, 1.0, 8, 1, 40.0);
        p_force.edges.push(CompiledEdgeV2 {
            source: 0,
            target: 1,
            coupling: 40.0,
            delay_s: 0.0,
            frustration_rad: 0.0,
            mode: CouplingModeV2::PhaseHarmonic,
            n_order: 1,
            m_order: 4,
            delay_ring: DelayRingKind::Fast,
        });
        let err_force = p_force.validate().unwrap_err();
        assert!(
            err_force.contains("aggregate harmonic gain"),
            "expected harmonic gain refusal, got: {err_force}"
        );

        // 4. Slow-ring source pulled by an incoming phase-harmonic edge (40 Hz -> 1:8 K=50 -> 0.5 Hz
        //    -> 3 s slow-ring -> target) must be refused even though natural freq 0.5 Hz < 1.0 Hz.
        let p_pulled = CompiledKuramotoProgramV2 {
            schema: COMPILED_KURAMOTO_SCHEMA_V2.to_string(),
            model_version: COMPILED_KURAMOTO_V2_MODEL_VERSION.to_string(),
            dt_s: 0.001,
            slow_decimation: 50,
            seed: 44,
            node_ids: vec!["fast40".into(), "slow_src".into(), "dst".into()],
            node_roles: vec![None, None, None],
            omega_rad_s: vec![TAU * 40.0, TAU * 0.5, TAU * 0.5],
            mu: vec![1.0, 1.0, 1.0],
            noise_sigma: vec![0.0, 0.0, 0.0],
            initial_re: vec![1.0, 1.0, 1.0],
            initial_im: vec![0.0, 0.0, 0.0],
            edges: vec![
                CompiledEdgeV2 {
                    source: 0,
                    target: 1,
                    coupling: 50.0,
                    delay_s: 0.0,
                    frustration_rad: 0.0,
                    mode: CouplingModeV2::PhaseHarmonic,
                    n_order: 1,
                    m_order: 8,
                    delay_ring: DelayRingKind::Fast,
                },
                CompiledEdgeV2 {
                    source: 1,
                    target: 2,
                    coupling: 0.5,
                    delay_s: 3.0,
                    frustration_rad: 0.0,
                    mode: CouplingModeV2::PhaseHarmonic,
                    n_order: 1,
                    m_order: 1,
                    delay_ring: DelayRingKind::Slow,
                },
            ],
            target_indices: vec![0, 1, 2],
            prior_sha256: None,
            program_sha256: None,
        };
        let err_pulled = p_pulled.validate().unwrap_err();
        assert!(
            err_pulled.contains("harmonic pull"),
            "expected slow-ring harmonic-pull refusal, got: {err_pulled}"
        );
    }

    #[test]
    fn admitted_high_order_m_and_n_harmonic_couplings_stay_inside_invariant_ball_with_zero_clamps()
    {
        // Witness for every admitted harmonic order (m = 1, 2, 4, 8 and n = 8, mu = 4) at K = 50:
        // amplitude-normalised coupling preserves the deterministic global invariant ball
        // R_inv = sqrt(mu_max + G_max) <= 8.0 < 16.0 with zero radius clamps over 10,000 steps.
        for (n_ord, m_ord, mu_val) in [
            (1_u8, 1_u8, 1.0_f64),
            (1, 2, 1.0),
            (1, 4, 1.0),
            (1, 8, 1.0),
            (8, 1, 4.0),
            (4, 8, 4.0),
        ] {
            let mut program =
                CompiledKuramotoProgramV2::minimal_two_node(1.0, 1.0, n_ord, m_ord, 50.0);
            program.mu = vec![mu_val, mu_val];
            let r0 = libm::sqrt(mu_val);
            program.initial_re = vec![r0, 0.8 * r0];
            program.initial_im = vec![0.0, 0.6 * r0];
            program.validate().expect("admitted harmonic extreme");
            let mut engine = CompiledKuramotoV2::new(program).unwrap();
            let mut max_r = 0.0_f64;
            for _ in 0..10_000 {
                engine.step();
                let r1 = libm::hypot(engine.re[1], engine.im[1]);
                if r1 > max_r {
                    max_r = r1;
                }
            }
            let snap = engine.snapshot();
            let r_inv = libm::sqrt(mu_val + 50.0);
            assert_eq!(
                snap.radius_clamp_counts,
                vec![0, 0],
                "n={n_ord} m={m_ord} mu={mu_val} must not hit radius clamp guard, max_r={max_r}"
            );
            assert_eq!(snap.nonfinite_reset_counts, vec![0, 0]);
            assert!(
                max_r <= r_inv + 1.0e-3,
                "n={n_ord} m={m_ord} mu={mu_val}: max_r={max_r:.4} exceeded invariant ball {r_inv:.4}"
            );
        }
    }

    #[test]
    fn guard_counters_report_radius_clamps_and_nonfinite_resets_and_clear_on_reset() {
        // Large admissible initial radius with coarse step triggers cubic overshoot past
        // MAX_STATE_RADIUS on step 1, making radius_clamp_counts observable.
        let mut p = CompiledKuramotoProgramV2::minimal_two_node(1.0, 1.0, 1, 1, 0.0);
        p.dt_s = 0.05;
        p.mu = vec![4.0, 1.0];
        p.initial_re = vec![15.5, 1.0];
        p.initial_im = vec![0.0, 0.0];
        let mut engine = CompiledKuramotoV2::new(p).unwrap();
        let snap_clamp = engine.step_n(1);
        assert!(
            snap_clamp.radius_clamp_counts[0] >= 1,
            "expected radius clamp counter to record overshoot, got {:?}",
            snap_clamp.radius_clamp_counts
        );
        assert_eq!(snap_clamp.radius_clamp_counts[1], 0);
        assert_eq!(snap_clamp.nonfinite_reset_counts, vec![0, 0]);

        // Inject a non-finite coordinate to verify explicit nonfinite_reset_counts telemetry
        // and deterministic recovery to (sqrt(mu), 0).
        engine.re[1] = f64::NAN;
        let snap_nf = engine.step_n(1);
        assert!(
            snap_nf.nonfinite_reset_counts[1] >= 1,
            "expected nonfinite_reset_counts[1] >= 1, got {:?}",
            snap_nf.nonfinite_reset_counts
        );
        assert!(snap_nf.re[1].is_finite() && snap_nf.im[1].is_finite());

        // reset() clears both guard counters back to zero.
        engine.reset();
        let snap_reset = engine.snapshot();
        assert_eq!(snap_reset.radius_clamp_counts, vec![0, 0]);
        assert_eq!(snap_reset.nonfinite_reset_counts, vec![0, 0]);
    }

    #[test]
    fn slow_ring_sub_decimation_interpolation_and_heun_corrector_boundary_are_exact() {
        // 0.5 Hz uncoupled source with dt = 2 ms, slow_decimation = 25 (slow_dt = 50 ms).
        // Edge delay = 1 ms (0.5 fast steps = 0.02 slow ticks), strictly smaller than one slow tick
        // so both mid-decimation lookup and Heun corrector at decimation boundaries (step_index % 25 == 0,
        // step_offset = 1.0) exercise the steps_behind_head <= 0.0 interpolation branch.
        let mut p = CompiledKuramotoProgramV2::minimal_two_node(0.5, 0.5, 1, 1, 0.0);
        p.dt_s = 0.002;
        p.slow_decimation = 25;
        p.edges[0].delay_ring = DelayRingKind::Slow;
        p.edges[0].delay_s = 0.001;
        let mut engine = CompiledKuramotoV2::new(p).expect("valid program");

        // 1. Mid-decimation (step 12, t = 24 ms, sub_phase = 12/25 = 0.48):
        //    delay=0 returns cur; delay=24 ms returns slow_head (1, 0); delay=12 ms returns exact midpoint.
        let snap12 = engine.step_n(12);
        let cur12 = (snap12.re[0], snap12.im[0]);
        let d_zero = engine.delayed_state(0, 0.0, DelayRingKind::Slow).unwrap();
        let d_head = engine.delayed_state(0, 0.024, DelayRingKind::Slow).unwrap();
        let d_mid = engine.delayed_state(0, 0.012, DelayRingKind::Slow).unwrap();
        assert!(
            libm::hypot(d_zero.0 - cur12.0, d_zero.1 - cur12.1) < 1.0e-12,
            "zero-delay slow lookup must equal current state: {d_zero:?} vs {cur12:?}"
        );
        assert!(
            libm::hypot(d_head.0 - 1.0, d_head.1 - 0.0) < 1.0e-12,
            "delay=sub_phase*slow_dt must equal slow_head (1,0): {d_head:?}"
        );
        let expected_mid = (0.5 * (1.0 + cur12.0), 0.5 * (0.0 + cur12.1));
        assert!(
            libm::hypot(d_mid.0 - expected_mid.0, d_mid.1 - expected_mid.1) < 1.0e-12,
            "half-subphase slow lookup must equal linear midpoint: {d_mid:?} vs {expected_mid:?}"
        );

        // 2. Decimation boundary (step 25, step_index % 25 == 0) with Heun corrector step_offset = 1.0:
        //    slow_head is at t = 50 ms; pred is at t = 52 ms (sub_phase = 1/25 = 0.04 slow ticks).
        //    For delay = 1 ms (0.02 slow ticks), target time is 51 ms -> exact midpoint 0.5*(slow_head + pred).
        let snap25 = engine.step_n(13);
        assert_eq!(snap25.step_index, 25);
        let head25 = (snap25.re[0], snap25.im[0]);
        let pred26_re = [head25.0 + 0.12, 1.0];
        let pred26_im = [head25.1 - 0.24, 0.0];
        let edge = engine.edges[0];
        let sampled = engine.sample_edge_source(&edge, &pred26_re, &pred26_im, 1.0);
        let expected_boundary = (
            0.5 * (head25.0 + pred26_re[0]),
            0.5 * (head25.1 + pred26_im[0]),
        );
        assert!(
            libm::hypot(
                sampled.0 - expected_boundary.0,
                sampled.1 - expected_boundary.1
            ) < 1.0e-12,
            "Heun corrector on decimation boundary must interpolate with step_offset=1.0: got {sampled:?}, expected {expected_boundary:?}"
        );

        // 3. Continuity across steps_behind_head = 0 (delay = 24 ms - eps vs 24 ms + eps at step 37):
        let _ = engine.step_n(12); // step 37, sub_phase = 12/25 = 24 ms ahead of slow_head (step 25)
        let just_below = engine
            .delayed_state(0, 0.024 - 1.0e-9, DelayRingKind::Slow)
            .unwrap();
        let just_above = engine
            .delayed_state(0, 0.024 + 1.0e-9, DelayRingKind::Slow)
            .unwrap();
        assert!(
            libm::hypot(just_below.0 - just_above.0, just_below.1 - just_above.1) < 1.0e-6,
            "slow-ring lookup must be continuous across slow_head boundary: {just_below:?} vs {just_above:?}"
        );
    }
}
